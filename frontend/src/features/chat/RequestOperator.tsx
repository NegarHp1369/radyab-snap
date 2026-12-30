import { useState } from "react";
import { useMutation } from "@tanstack/react-query";
import { ApiError, apiJson } from "../../api/client";
import { apiPaths } from "../../api/paths";

type Props = {
  caseId: number;
  token: string;
  signal: AbortSignal;
  onReauthenticate: () => void;
  refresh: () => void;
};
export function RequestOperator({
  caseId,
  token,
  signal,
  onReauthenticate,
  refresh,
}: Props) {
  const [key] = useState(() => crypto.randomUUID());
  const request = useMutation({
    gcTime: 0,
    mutationFn: () =>
      apiJson<{ case_id: number; status: "waiting" }>(
        apiPaths.requestOperator(caseId),
        { method: "POST", token, signal, idempotencyKey: key },
      ),
    onSuccess: refresh,
    onError: (error) => {
      if (signal.aborted) return;
      if (error instanceof ApiError && error.status === 401) onReauthenticate();
      else refresh();
    },
  });
  return (
    <div>
      <button
        className="w-full rounded-xl border border-emerald-800 p-3 font-bold text-emerald-900 disabled:opacity-60"
        type="button"
        disabled={request.isPending || request.isSuccess}
        onClick={() => request.mutate()}
      >
        {request.isPending ? "در حال ارسال درخواست…" : "درخواست کارشناس"}
      </button>
      {request.isError && (
        <p role="alert">
          درخواست تأیید نشد. وضعیت پرونده را بررسی کنید و دوباره تلاش کنید.
        </p>
      )}
    </div>
  );
}
