import {
  type QueryFilters,
  useMutation,
  useMutationState,
  useQuery,
  useQueryClient,
} from "@tanstack/react-query";
import { useContext, useRef, useState, useSyncExternalStore } from "react";
import { ApiError, apiJson } from "../../api/client";
import { apiPaths } from "../../api/paths";
import { createDraftStore, DraftContext } from "../accounts/drafts";
import { uncertain, type Access } from "./useReservation";

export type CaseAccess = Omit<Access, "itemId"> & { caseId: number };
type Receipt = {
  case_id: number;
  status: "closed";
  cancelled_reservation_id: number | null;
};
type CaseState = {
  case_id: number;
  status: string;
  operator: { id: number } | null;
};

export function useCloseCase(
  { accountId, caseId, token, sessionSignal, onReauthenticate }: CaseAccess,
  inQueue: boolean,
) {
  const client = useQueryClient();
  const scope = useContext(DraftContext);
  const [localStore] = useState(createDraftStore);
  const store = scope?.store ?? localStore;
  const draftKey = [accountId, "close", caseId].join(":");
  const draft = useSyncExternalStore(store.subscribe, () =>
    store.read(draftKey),
  );
  const path = apiPaths.closeCase(caseId);
  const mutationKey = [accountId, path];
  const latest = useMutationState({ filters: { mutationKey, exact: true } }).at(
    -1,
  );
  // A case may be assigned back to us. Only an unresolved attempt keeps its draft.
  const [dismissed] = useState(
    inQueue && latest?.status === "error" && !draft ? latest.submittedAt : null,
  );
  const last = latest?.submittedAt === dismissed ? undefined : latest;
  const pending = last?.status === "pending";
  const checking = last?.status === "error" && uncertain(last.error);
  const submitting = useRef(false);

  function refresh() {
    // A closure receipt identifies the reservation, not the item. Refresh item reads for this account.
    const affected: QueryFilters = {
      queryKey: [accountId],
      predicate: ({ queryKey: [, resource, purpose, target] }) =>
        resource === apiPaths.cases ||
        resource === apiPaths.caseDetail(caseId) ||
        resource === apiPaths.events(caseId) ||
        resource === apiPaths.messages(caseId) ||
        resource === apiPaths.items ||
        (typeof resource === "string" &&
          resource.startsWith(apiPaths.items + "/") &&
          (purpose !== "review" || target === caseId)),
    };
    void client.cancelQueries({ ...affected, fetchStatus: "fetching" });
    void client.invalidateQueries(affected);
  }

  function clearSentDraft(key: unknown) {
    const sent = store.read(draftKey);
    if (sent && sent.clientId === key) store.confirm(draftKey, sent);
  }

  const close = useMutation({
    mutationKey,
    gcTime: Infinity,
    // Keep only the request key in the mutation history. The private reason lives in the draft.
    mutationFn: async (idempotencyKey: string) => {
      const sent = store.read(draftKey);
      if (!sent || sent.clientId !== idempotencyKey)
        throw new ApiError(422, "Draft changed");
      const result = await apiJson<Receipt>(path, {
        method: "POST",
        token,
        idempotencyKey,
        body: { reason: sent.text.trim() },
        signal: AbortSignal.any([sessionSignal, AbortSignal.timeout(12000)]),
      });
      if (
        result.case_id !== caseId ||
        result.status !== "closed" ||
        (result.cancelled_reservation_id !== null &&
          (!Number.isSafeInteger(result.cancelled_reservation_id) ||
            result.cancelled_reservation_id <= 0))
      )
        throw new Error("Unexpected case closure receipt");
      return result;
    },
    onSettled: (_, error, key) => {
      submitting.current = false;
      if (sessionSignal.aborted) return;
      if (error instanceof ApiError && error.status === 401)
        return onReauthenticate();
      if (
        error &&
        (uncertain(error) ||
          (error instanceof ApiError && error.status === 422))
      )
        return;
      clearSentDraft(key);
      refresh();
    },
  });

  // Each lost response requires a read started after that attempt, never a pre-write snapshot.
  const recovery = useQuery({
    queryKey: [accountId, path, "recovery", last?.submittedAt],
    enabled: checking && !sessionSignal.aborted,
    networkMode: "always",
    refetchOnReconnect: true,
    retry: false,
    staleTime: (query) => (query.state.data === "open" ? 0 : Infinity),
    queryFn: async ({ signal }) => {
      const combined = AbortSignal.any([
        sessionSignal,
        signal,
        AbortSignal.timeout(12000),
      ]);
      try {
        const detail = await apiJson<CaseState>(apiPaths.caseDetail(caseId), {
          token,
          signal: combined,
        });
        combined.throwIfAborted();
        if (detail.case_id !== caseId) throw new Error("Unexpected case");
        if (
          detail.status === "in_progress" &&
          detail.operator?.id === accountId
        )
          return "open";
        clearSentDraft(last?.variables);
        refresh();
        return detail.status === "closed" ? "closed" : "unavailable";
      } catch (error) {
        combined.throwIfAborted();
        if (error instanceof ApiError) {
          if (error.status === 401) onReauthenticate();
          if (error.status === 403 || error.status === 404) {
            clearSentDraft(last?.variables);
            refresh();
            return "unavailable";
          }
        }
        throw error;
      }
    },
  });
  function send() {
    if (
      !draft?.text.trim() ||
      pending ||
      sessionSignal.aborted ||
      submitting.current
    )
      return;
    if (
      checking &&
      (draft.clientId !== last.variables ||
        recovery.data !== "open" ||
        recovery.isFetching ||
        recovery.isError)
    )
      return;
    submitting.current = true;
    close.mutate(draft.clientId);
  }
  return {
    draft,
    edit: (value: string) => store.edit(draftKey, value),
    pending,
    send,
    receipt: last?.data as Receipt | undefined,
    error:
      last?.error instanceof ApiError &&
      (last.error.status !== 422 || last.variables === draft?.clientId)
        ? last.error.status
        : null,
    recovery: checking ? recovery : null,
  };
}
