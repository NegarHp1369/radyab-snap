import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useRef, useState } from "react";
import { ApiError, apiJson } from "../../api/client";
import { apiPaths } from "../../api/paths";

type Props = {
  accountId: number;
  caseId: number;
  token: string;
  sessionSignal: AbortSignal;
  onReauthenticate: () => void;
};

type Acceptance = {
  case_id: number;
  operator_id: number;
  status: "in_progress";
};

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
        return error.detail === "Idempotency key conflict"
          ? "این درخواست قبلاً برای پرونده یا اطلاعات دیگری ثبت شده است."
          : "پذیرش ممکن نیست. شاید کارشناس دیگری این پرونده را پذیرفته باشد.";
      case 422:
        return Array.isArray(error.detail)
          ? error.message
          : "اطلاعات درخواست پذیرش معتبر نیست.";
    }
  }
  return "نتیجهٔ پذیرش مشخص نیست. دوباره تلاش کنید.";
}

export function AcceptCaseAction(props: Props) {
  return <AcceptButton key={`${props.accountId}:${props.caseId}`} {...props} />;
}

function AcceptButton({
  accountId,
  caseId,
  token,
  sessionSignal,
  onReauthenticate,
}: Props) {
  const client = useQueryClient();
  const [idempotencyKey] = useState(() => crypto.randomUUID());
  const submitting = useRef(false);
  const acceptance = useMutation({
    mutationFn: () =>
      apiJson<Acceptance>(apiPaths.accept(caseId), {
        method: "POST",
        token,
        signal: sessionSignal,
        idempotencyKey,
      }),
    onSettled: (_, error) => {
      submitting.current = false;
      if (sessionSignal.aborted) return;
      const status = error instanceof ApiError ? error.status : null;
      if (status === 401) onReauthenticate();
      if (!error || status === 409) {
        for (const path of [
          apiPaths.cases,
          apiPaths.caseDetail(caseId),
          apiPaths.events(caseId),
        ]) {
          void client.invalidateQueries({ queryKey: [accountId, path] });
        }
      }
    },
  });

  if (sessionSignal.aborted) return null;
  if (acceptance.isSuccess) {
    return (
      <p dir="rtl" role="status" className="text-emerald-900">
        پرونده را پذیرفتید.
      </p>
    );
  }
  const { error, isPending } = acceptance;
  const retryable = !(error instanceof ApiError) || error.status >= 500;
  return (
    <div dir="rtl" className="space-y-2">
      {error && (
        <p role="alert" className="text-sm text-red-800">
          {failureMessage(error)}
        </p>
      )}
      {retryable && (
        <button
          type="button"
          className="rounded-xl bg-emerald-800 px-5 py-3 font-bold text-white hover:bg-emerald-900 disabled:cursor-wait disabled:opacity-60"
          disabled={isPending}
          onClick={() => {
            if (submitting.current) return;
            submitting.current = true;
            acceptance.mutate();
          }}
        >
          {isPending ? "در حال پذیرش…" : error ? "تلاش دوباره" : "پذیرش پرونده"}
        </button>
      )}
    </div>
  );
}
