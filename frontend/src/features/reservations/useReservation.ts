import {
  useMutation,
  useMutationState,
  useQuery,
  useQueryClient,
} from "@tanstack/react-query";
import { useRef } from "react";
import { apiJson, ApiError } from "../../api/client";
import { apiPaths } from "../../api/paths";
import type { ItemKind } from "../items/useDriverReports";
import type { ActiveReservation } from "../items/useItems";
import type { Draft, DraftStore } from "../accounts/drafts";

export type Access = {
  accountId: number;
  token: string;
  sessionSignal: AbortSignal;
  itemId: number;
  onReauthenticate: () => void;
};

type MyCase = { id: number; tracking_code: string; kind: ItemKind };
type Detail = {
  case_id: number;
  status: string;
  operator: { id: number } | null;
  chat_version: number;
};
type Message = {
  body: string;
  sender: "passenger" | "operator" | "system" | "assistant";
};
const mine = new URLSearchParams({
  status: "in_progress",
  mine: "true",
}).toString();

export function useMyCases(
  { accountId, token, sessionSignal }: Access,
  enabled: boolean,
) {
  return useQuery({
    queryKey: [accountId, apiPaths.cases, mine],
    enabled,
    queryFn: ({ signal }) =>
      apiJson<MyCase[]>(apiPaths.cases + "?" + mine, {
        token,
        signal: AbortSignal.any([signal, sessionSignal]),
      }),
    gcTime: 0,
    networkMode: "always",
  });
}

export function useReservationReview(
  { accountId, token, sessionSignal, itemId }: Access,
  caseId: number | null,
) {
  return useQuery({
    queryKey: [accountId, apiPaths.reserveItem(itemId), "review", caseId],
    enabled: caseId !== null,
    queryFn: async ({ signal }) => {
      const options = {
        token,
        signal: AbortSignal.any([signal, sessionSignal]),
      };
      // Read the version first. A message arriving during this read must cause a conflict.
      const detail = await apiJson<Detail>(
        apiPaths.caseDetail(caseId!),
        options,
      );
      if (
        detail.case_id !== caseId ||
        detail.operator?.id !== accountId ||
        detail.status !== "in_progress"
      )
        throw new ApiError(403, "Forbidden");
      const messages = await apiJson<Message[]>(
        apiPaths.messages(caseId) + "?after=0",
        options,
      );
      return { version: detail.chat_version, last: messages.at(-1) };
    },
    // Only an explicit review may advance the version shown to the operator.
    staleTime: Infinity,
    gcTime: 0,
    networkMode: "always",
  });
}

type Submission = {
  key: string;
  body: { reason: string };
  draftKey: string;
  draft: Draft;
};

type Attempt = Submission & {
  body: { case_id: number; chat_version: number };
  code: string;
};

export function uncertain(error: unknown) {
  return (
    !(error instanceof ApiError) ||
    error.status === 408 ||
    error.status === 429 ||
    error.status >= 500
  );
}

export function useReserveItem(access: Access, store: DraftStore) {
  return useReservationWrite<Attempt>(
    access,
    apiPaths.reserveItem(access.itemId),
    (sent) => sent.body.case_id,
    { onSuccess: (sent) => store.confirm(sent.draftKey, sent.draft) },
  );
}

export function useCancelReservation(
  access: Access,
  store: DraftStore,
  active: ActiveReservation,
  onResult: (error: Error | null) => void,
) {
  return useReservationWrite<Submission>(
    access,
    apiPaths.cancelReservation(active.reservation_id),
    () => active.case_id,
    {
      onSuccess: (sent) => store.confirm(sent.draftKey, sent.draft),
      onResult,
    },
  );
}

export function useDelivery(
  access: Access,
  active: ActiveReservation,
  onResult: (error: Error | null) => void,
  onUncertain: () => void,
) {
  return useReservationWrite<
    { key: string },
    { reservation_id: number; status: "delivered" }
  >(access, apiPaths.deliver(active.reservation_id), () => active.case_id, {
    onResult,
    onUncertain,
  });
}

function useReservationWrite<
  T extends { key: string; body?: unknown },
  Receipt = { reservation_id: number },
>(
  { accountId, token, sessionSignal, itemId, onReauthenticate }: Access,
  path: string,
  caseId: (sent: T) => number,
  {
    onSuccess,
    onResult,
    onUncertain,
  }: {
    onSuccess?: (sent: T) => void;
    onResult?: (error: Error | null) => void;
    onUncertain?: () => void;
  },
) {
  const client = useQueryClient();
  const submitting = useRef(false);
  const mutationKey = [accountId, path];
  // Navigating back to this item must not turn an unanswered POST into a new intent.
  const last = useMutationState({ filters: { mutationKey, exact: true } }).at(
    -1,
  );
  const retry =
    last?.status === "error" && uncertain(last.error)
      ? (last.variables as T)
      : undefined;
  const pending = last?.status === "pending";
  const mutation = useMutation({
    mutationKey,
    // Keep an unanswered delivery's key until the account session is cleared.
    gcTime: onUncertain ? Infinity : undefined,
    mutationFn: ({ key, body }: T) =>
      apiJson<Receipt>(path, {
        method: "POST",
        token,
        body,
        idempotencyKey: key,
        signal: onUncertain
          ? AbortSignal.any([sessionSignal, AbortSignal.timeout(12000)])
          : sessionSignal,
      }),
    onSuccess: (_, sent) => onSuccess?.(sent),
    onSettled: async (_, error, sent) => {
      if (sessionSignal.aborted) return;
      if (error instanceof ApiError && error.status === 401)
        return onReauthenticate();
      if (error instanceof ApiError && error.detail === "Chat version conflict")
        return;
      const unknown = error && uncertain(error);
      if (unknown) {
        if (!onUncertain) return;
        onUncertain();
      } else {
        onResult?.(error);
      }
      const id = caseId(sent);
      for (const resource of [
        apiPaths.items,
        apiPaths.matches(itemId),
        apiPaths.cases,
        apiPaths.caseDetail(id),
        apiPaths.messages(id),
        apiPaths.events(id),
      ]) {
        const queryKey = [accountId, resource];
        void client.cancelQueries({ queryKey, fetchStatus: "fetching" });
        void client.invalidateQueries({ queryKey });
      }
      // A poll started before the write cannot tell us whether delivery committed.
      const queryKey = [accountId, apiPaths.item(itemId)];
      void client.cancelQueries({ queryKey, fetchStatus: "fetching" });
      const refresh = client.invalidateQueries({ queryKey });
      if (unknown) await refresh;
    },
  });
  function send(attempt: T) {
    if (submitting.current || pending || sessionSignal.aborted) return;
    submitting.current = true;
    mutation.mutate(attempt, {
      onSettled: () => {
        submitting.current = false;
      },
    });
  }
  return { mutation, pending, retry, send };
}
