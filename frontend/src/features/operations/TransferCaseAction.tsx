import {
  useMutation,
  useMutationState,
  useQuery,
  useQueryClient,
  type QueryFilters,
  type MutationState,
} from "@tanstack/react-query";
import { useId, useRef, useState } from "react";
import { ApiError, apiJson } from "../../api/client";
import { apiPaths } from "../../api/paths";
import type { ItemDetail } from "../items/useItems";
import type { CaseFreshness } from "./caseFreshness";

type Access = {
  accountId: number;
  token: string;
  sessionSignal: AbortSignal;
  onReauthenticate: () => void;
};
type Target = { id: number; display_name: string };
type Intent = {
  caseId: number;
  trackingCode: string;
  idempotencyKey: string;
  body: { operator_id: number; version: number };
};
type Receipt = { case_id: number; operator_id: number; status: "in_progress" };

function status(error: Error | null) {
  return error instanceof ApiError ? error.status : undefined;
}

function retryable(error: Error | null) {
  const code = status(error);
  return (
    !!error &&
    (code === undefined || code === 408 || code === 429 || code >= 500)
  );
}

function transferError(error: Error) {
  switch (status(error)) {
    case 401:
      return "نشست شما معتبر نیست. دوباره وارد شوید.";
    case 403:
    case 404:
      return "دیگر اجازهٔ انتقال این پرونده را ندارید.";
    case 409:
      return "انتقال با اطلاعات فعلی انجام نشد. مسئول و وضعیت پرونده را دوباره بررسی کنید.";
    case 422:
      return "کارشناس مقصد یا اطلاعات انتقال معتبر نیست. مقصد را دوباره بررسی کنید.";
    default:
      return "نتیجهٔ انتقال مشخص نیست. برای بررسی همان درخواست دوباره تلاش کنید.";
  }
}

function affectedQueries(accountId: number, caseId: number): QueryFilters {
  return {
    queryKey: [accountId],
    predicate: ({ queryKey: [, path, scope, reviewCase], state }) => {
      if (path === apiPaths.cases) {
        const filter = new URLSearchParams(
          typeof scope === "string" ? scope : "",
        ).get("status");
        return filter === null || filter === "in_progress";
      }
      if (
        path === apiPaths.caseDetail(caseId) ||
        path === apiPaths.events(caseId) ||
        path === apiPaths.messages(caseId) ||
        (scope === "review" && reviewCase === caseId)
      )
        return true;
      if (typeof path !== "string" || !path.startsWith(apiPaths.items + "/"))
        return false;
      const item = state.data as ItemDetail | undefined;
      return item?.active_reservation?.case_id === caseId;
    },
  };
}

export function useCaseTransfer(
  { accountId, token, sessionSignal, onReauthenticate }: Access,
  revoke: (caseId: number) => void,
  freshness: CaseFreshness,
) {
  const client = useQueryClient();
  const submitting = useRef(false);
  const mutationKey = [accountId, "case-transfer"];
  const filter = { mutationKey, exact: true };
  const attempts = useMutationState({
    filters: filter,
    select: (entry) => entry.state as MutationState<Receipt, Error, Intent>,
  });
  const latest = attempts.at(-1);
  const pending = latest?.status === "pending";
  const transferred = new Map<number, number>();
  for (const { status, variables } of attempts) {
    if (status === "success" && variables) {
      const { caseId, body } = variables;
      transferred.set(
        caseId,
        Math.max(transferred.get(caseId) ?? -1, body.version + 1),
      );
    }
  }

  async function refresh(caseId: number) {
    const affected = affectedQueries(accountId, caseId);
    await client.cancelQueries({ ...affected, fetchStatus: "fetching" });
    if (!sessionSignal.aborted) await client.invalidateQueries(affected);
  }

  const mutation = useMutation({
    mutationKey,
    // Keep pending results and receipts across panel navigation for the session.
    // Account logout clears the client. Unobserved entries also expire.
    gcTime: 30 * 60_000,
    mutationFn: async (intent: Intent) => {
      sessionSignal.throwIfAborted();
      const result = await apiJson<Receipt>(apiPaths.transfer(intent.caseId), {
        method: "POST",
        token,
        signal: sessionSignal,
        idempotencyKey: intent.idempotencyKey,
        body: intent.body,
      });
      sessionSignal.throwIfAborted();
      if (
        result.case_id !== intent.caseId ||
        result.operator_id !== intent.body.operator_id ||
        result.status !== "in_progress"
      )
        throw new Error("Unexpected transfer receipt");
      return result;
    },
    onSuccess: (_, { caseId, body }) => {
      if (sessionSignal.aborted) return;
      const detail = client.getQueryData<{ version: number }>([
        accountId,
        apiPaths.caseDetail(caseId),
      ]);
      const known = Math.max(
        detail?.version ?? -1,
        freshness.current(caseId)?.version ?? -1,
      );
      // A lost reply can be recovered after the case has been assigned back.
      // Its receipt confirms the old operation, not the current assignment.
      if (known <= body.version + 1) revoke(caseId);
      void refresh(caseId);
    },
    onError: async (error, { caseId }) => {
      if (sessionSignal.aborted) return;
      const code = status(error);
      if (code === 401) onReauthenticate();
      if (code === 403 || code === 404) {
        revoke(caseId);
        void refresh(caseId);
      }
      if (code === 409) await refresh(caseId);
      if (code === 422) {
        await client.invalidateQueries({
          queryKey: [accountId, apiPaths.operators],
        });
      }
    },
    onSettled: () => {
      submitting.current = false;
    },
  });

  const canRetry = retryable(latest?.error ?? null);
  function submit(intent: Intent) {
    if (
      sessionSignal.aborted ||
      submitting.current ||
      client.isMutating(filter)
    )
      return;
    submitting.current = true;
    mutation.mutate(intent);
  }
  return {
    pending,
    blocked: pending || canRetry,
    transferredVersion: (caseId: number) => transferred.get(caseId) ?? -1,
    start: (intent: Omit<Intent, "idempotencyKey">) => {
      if (!canRetry) submit({ ...intent, idempotencyKey: crypto.randomUUID() });
    },
    feedback:
      sessionSignal.aborted || !latest?.variables ? null : (
        <div className="rounded-xl bg-slate-50 p-3" dir="rtl">
          {pending ? (
            <p role="status">در حال انتقال پرونده…</p>
          ) : latest.status === "success" ? (
            <p role="status">پرونده منتقل شد. مسئولیت رسیدگی واگذار شد.</p>
          ) : latest.error ? (
            <p role="alert" className="text-red-800">
              {transferError(latest.error)}
            </p>
          ) : null}
          <bdi dir="ltr" className="text-sm">
            {latest.variables.trackingCode}
          </bdi>
          {canRetry && (
            <button
              type="button"
              className="ms-3 underline"
              onClick={() => {
                if (latest.variables) submit(latest.variables);
              }}
            >
              بررسی دوبارهٔ انتقال
            </button>
          )}
        </div>
      ),
  };
}

export function TransferCaseAction({
  accountId,
  token,
  sessionSignal,
  onReauthenticate,
  caseId,
  trackingCode,
  version,
  transfer,
}: Access & {
  caseId: number;
  trackingCode: string;
  version: number;
  transfer: ReturnType<typeof useCaseTransfer>;
}) {
  const [open, setOpen] = useState(false);
  const [recipient, setRecipient] = useState("");
  const controlsId = useId();
  const button = useRef<HTMLButtonElement>(null);
  const client = useQueryClient();
  const targets = useQuery({
    queryKey: [accountId, apiPaths.operators],
    enabled: open,
    gcTime: 0,
    networkMode: "always",
    queryFn: ({ signal }) =>
      apiJson<Target[]>(apiPaths.operators, {
        token,
        signal: AbortSignal.any([sessionSignal, signal]),
      }),
  });
  const selected = targets.data?.find(
    (target) => String(target.id) === recipient,
  );
  const disabled = transfer.blocked || sessionSignal.aborted;
  return (
    <div className="mt-3 space-y-3" dir="rtl">
      <button
        type="button"
        ref={button}
        aria-expanded={open}
        aria-controls={open ? controlsId : undefined}
        className="rounded-xl border border-emerald-800 px-4 py-2 text-emerald-900 disabled:opacity-60"
        disabled={disabled}
        onClick={() => {
          setOpen(!open);
          setRecipient("");
        }}
      >
        انتقال پرونده
      </button>
      {open && (
        <div id={controlsId} className="space-y-3 rounded-xl bg-emerald-50 p-3">
          {targets.isFetching ? (
            <p role="status">در حال دریافت کارشناسان…</p>
          ) : targets.isError ? (
            <div role="alert">
              <p>
                {status(targets.error) === 401
                  ? "نشست شما معتبر نیست."
                  : "دریافت فهرست کارشناسان انجام نشد."}
              </p>
              <button
                type="button"
                className="mt-2 underline"
                onClick={
                  status(targets.error) === 401
                    ? onReauthenticate
                    : () => void targets.refetch()
                }
              >
                {status(targets.error) === 401 ? "ورود دوباره" : "تلاش دوباره"}
              </button>
            </div>
          ) : targets.data?.length === 0 ? (
            <p role="status">کارشناس دیگری برای انتقال در دسترس نیست.</p>
          ) : targets.isSuccess ? (
            <form
              className="space-y-3"
              onSubmit={(event) => {
                event.preventDefault();
                if (disabled || !selected || targets.isFetching) return;
                const current = client.getQueryState<{
                  case_id: number;
                  status: string;
                  version: number;
                  operator: { id: number } | null;
                }>([accountId, apiPaths.caseDetail(caseId)]);
                if (
                  current?.status !== "success" ||
                  current.data?.case_id !== caseId ||
                  current.data.status !== "in_progress" ||
                  current.data.operator?.id !== accountId ||
                  current.data.version !== version ||
                  !Number.isSafeInteger(version)
                )
                  return;
                transfer.start({
                  caseId,
                  trackingCode,
                  body: { operator_id: selected.id, version },
                });
              }}
            >
              <label className="block text-sm">
                کارشناس مقصد
                <select
                  className="mt-1 block w-full rounded-lg border border-slate-300 bg-white p-2"
                  value={selected ? recipient : ""}
                  onChange={(event) => setRecipient(event.target.value)}
                  disabled={disabled}
                >
                  <option value="">یک کارشناس انتخاب کنید</option>
                  {targets.data.map((target) => (
                    <option key={target.id} value={target.id} dir="auto">
                      {target.display_name}
                    </option>
                  ))}
                </select>
              </label>
              <p className="text-sm">
                پس از انتقال، کارشناس مقصد مسئول رسیدگی است. رزرو و سابقهٔ پرونده
                حفظ می‌شود.
              </p>
              <button
                type="submit"
                className="rounded-xl bg-emerald-800 px-4 py-2 font-bold text-white disabled:opacity-60"
                disabled={disabled || !selected}
              >
                تأیید انتقال
              </button>
            </form>
          ) : null}
          <button
            type="button"
            className="underline"
            disabled={transfer.pending}
            onClick={() => {
              setOpen(false);
              setRecipient("");
              button.current?.focus();
            }}
          >
            بستن فرم انتقال
          </button>
        </div>
      )}
    </div>
  );
}
