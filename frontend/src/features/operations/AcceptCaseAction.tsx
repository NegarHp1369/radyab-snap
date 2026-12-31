import {
  type QueryFilters,
  useMutation,
  useMutationState,
  useQueryClient,
} from "@tanstack/react-query";
import { useRef } from "react";
import { ApiError, apiJson } from "../../api/client";
import { apiPaths } from "../../api/paths";

type Props = {
  accountId: number;
  caseId: number;
  token: string;
  sessionSignal: AbortSignal;
  onReauthenticate: () => void;
  panel?: { trackingCode: string; refreshing: boolean };
};

type Acceptance = {
  case_id: number;
  operator_id: number;
  status: "in_progress";
};

function keyConflict(error: Error | null | undefined) {
  return (
    error instanceof ApiError &&
    error.status === 409 &&
    error.detail === "Idempotency key conflict"
  );
}

function failureMessage(error: Error) {
  if (error instanceof ApiError) {
    switch (error.status) {
      case 401:
        return "نشست شما پایان یافته است. دوباره وارد شوید.";
      case 403:
        return "اجازهٔ پذیرش این پرونده را ندارید.";
      case 404:
        return "پرونده پیدا نشد.";
      case 409:
        return keyConflict(error)
          ? "این درخواست قبلاً برای پرونده یا اطلاعات دیگری ثبت شده است."
          : "این پرونده دیگر قابل پذیرش نیست. ممکن است کارشناس دیگری آن را پذیرفته باشد.";
      case 422:
        return Array.isArray(error.detail)
          ? error.message
          : "اطلاعات درخواست پذیرش معتبر نیست.";
      case 429:
        return "تعداد درخواست‌ها بیش از حد مجاز است. کمی صبر کنید و دوباره تلاش کنید.";
    }
  }
  return "نتیجهٔ پذیرش مشخص نیست. دوباره تلاش کنید.";
}

export function AcceptCaseAction(props: Props) {
  return <AcceptButton key={`${props.accountId}:${props.caseId}`} {...props} />;
}

function useLatestAcceptance(accountId: number, caseId: number) {
  const mutationKey = [accountId, apiPaths.accept(caseId)];
  const attempts = useMutationState({ filters: { mutationKey, exact: true } });
  return { mutationKey, last: attempts.at(-1) };
}

// The panel mounts this outside the row, so a queue refresh cannot drop the result.
export function AcceptanceFeedback({
  accountId,
  caseId,
  trackingCode,
}: Pick<Props, "accountId" | "caseId"> & { trackingCode?: string }) {
  const { last } = useLatestAcceptance(accountId, caseId);
  if (!last || (last.status !== "success" && !last.error)) return null;
  return (
    <p
      dir="rtl"
      role={last.error ? "alert" : "status"}
      className={
        last.error
          ? "rounded-xl bg-red-50 p-4 text-red-900"
          : "rounded-xl bg-emerald-50 p-4 text-emerald-900"
      }
    >
      {last.error ? failureMessage(last.error) : "پرونده را پذیرفتید."}
      {trackingCode && (
        <bdi dir="ltr" className="ms-2 break-all font-bold">
          ({trackingCode})
        </bdi>
      )}
    </p>
  );
}

function affectedQueries(accountId: number, caseId: number): QueryFilters {
  return {
    queryKey: [accountId],
    predicate: ({ queryKey: [, path, filters] }) => {
      if (path !== apiPaths.cases) {
        return (
          path === apiPaths.caseDetail(caseId) ||
          path === apiPaths.events(caseId)
        );
      }
      const status = new URLSearchParams(
        typeof filters === "string" ? filters : "",
      ).get("status");
      return (
        status === null || status === "waiting" || status === "in_progress"
      );
    },
  };
}

function AcceptButton({
  accountId,
  caseId,
  token,
  sessionSignal,
  onReauthenticate,
  panel,
}: Props) {
  const client = useQueryClient();
  // Reselecting a row must resume its pending request or retry the same intent.
  const { mutationKey, last } = useLatestAcceptance(accountId, caseId);
  const submitting = useRef(false);
  const acceptance = useMutation({
    mutationKey,
    gcTime: Infinity, // The session clears the client on logout or expiry.
    mutationFn: (idempotencyKey: string) =>
      apiJson<Acceptance>(apiPaths.accept(caseId), {
        method: "POST",
        token,
        signal: sessionSignal,
        idempotencyKey,
      }),
    onSettled: async (_, error) => {
      if (sessionSignal.aborted) return;
      const status = error instanceof ApiError ? error.status : null;
      if (status === 401) onReauthenticate();
      if (!error || status === 409 || status === 404) {
        const affected = affectedQueries(accountId, caseId);
        // Invalidation alone can reuse a first read started before the claim.
        void client.cancelQueries({ ...affected, fetchStatus: "fetching" });
        const refresh = client.invalidateQueries(affected);
        // A new intent requires a fresh eligible row after a definitive key rejection.
        if (keyConflict(error)) await refresh;
      }
      submitting.current = false;
    },
  });

  if (sessionSignal.aborted) return null;
  const error = last?.error;
  const isPending = last?.status === "pending";
  const retryable =
    !!error &&
    (!(error instanceof ApiError) ||
      error.status === 408 ||
      error.status === 429 ||
      error.status >= 500);
  const restart = panel && !panel.refreshing && keyConflict(error);
  const label = isPending
    ? "در حال پذیرش…"
    : restart
      ? "شروع پذیرش جدید"
      : retryable
        ? "تلاش دوباره"
        : "پذیرش پرونده";
  return (
    <div dir="rtl" className="space-y-2">
      {!panel && <AcceptanceFeedback accountId={accountId} caseId={caseId} />}
      {(!last || isPending || retryable || restart) && (
        <button
          type="button"
          aria-label={panel ? label + " " + panel.trackingCode : undefined}
          className="rounded-xl bg-emerald-800 px-5 py-3 font-bold text-white hover:bg-emerald-900 disabled:cursor-wait disabled:opacity-60"
          disabled={isPending}
          onClick={() => {
            if (isPending || submitting.current) return;
            submitting.current = true;
            acceptance.mutate(
              retryable && typeof last?.variables === "string"
                ? last.variables
                : crypto.randomUUID(),
            );
          }}
        >
          {label}
        </button>
      )}
    </div>
  );
}
