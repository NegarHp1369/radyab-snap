import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useRef, useState } from "react";
import { ApiError, apiJson } from "../../api/client";
import { apiPaths } from "../../api/paths";

type Summary = {
  id: number;
  case_id: number;
  source_chat_version: number;
  model_text: string;
  stale: boolean;
};

type Props = {
  caseId: number;
  accountId: number;
  token: string;
  sessionSignal: AbortSignal;
  onReauthenticate: () => void;
};

export function ChatSummary(props: Props) {
  return <SummaryPanel key={`${props.accountId}:${props.caseId}`} {...props} />;
}

function SummaryPanel({
  caseId,
  accountId,
  token,
  sessionSignal,
  onReauthenticate,
}: Props) {
  const [open, setOpen] = useState(false);
  const controller = useRef<AbortController | null>(null);
  const client = useQueryClient();
  const path = apiPaths.summaries(caseId);
  const key = [accountId, path];
  useEffect(() => () => controller.current?.abort(), []);
  const query = useQuery({
    queryKey: key,
    enabled: open,
    gcTime: 0,
    retry: false,
    queryFn: async ({ signal }) => {
      const combined = AbortSignal.any([signal, sessionSignal]);
      const rows = await apiJson<Summary[]>(path, { token, signal: combined });
      combined.throwIfAborted();
      if (rows.some((row) => row.case_id !== caseId))
        throw new Error("Unexpected case");
      return rows;
    },
  });
  const create = useMutation({
    mutationFn: async () => {
      controller.current = new AbortController();
      const signal = AbortSignal.any([
        controller.current.signal,
        sessionSignal,
      ]);
      const result = await apiJson<Summary>(path, {
        method: "POST",
        token,
        signal,
      });
      signal.throwIfAborted();
      if (result.case_id !== caseId) throw new Error("Unexpected case");
      return result;
    },
    onSuccess: () =>
      void client.invalidateQueries({ queryKey: key, exact: true }),
    onError: (error) => {
      if (error instanceof ApiError && error.status === 401) onReauthenticate();
      if (
        error instanceof ApiError &&
        (error.status === 403 || error.status === 404)
      ) {
        client.removeQueries({ queryKey: key, exact: true });
      }
    },
  });
  const unauthorized =
    create.error instanceof ApiError &&
    [401, 403, 404].includes(create.error.status);
  const data = !query.isError && !unauthorized ? query.data?.[0] : undefined;
  return (
    <section aria-label="خلاصهٔ گفت‌وگو" className="mt-6 rounded-2xl border p-4">
      <button
        type="button"
        className="font-bold text-emerald-900"
        onClick={() => setOpen(!open)}
      >
        خلاصهٔ گفت‌وگو
      </button>
      {open && (
        <div className="mt-3 space-y-3">
          <button
            type="button"
            disabled={create.isPending}
            onClick={() => create.mutate()}
            className="rounded-xl bg-emerald-800 px-4 py-2 text-white disabled:opacity-50"
          >
            {create.isPending ? "در حال ساخت خلاصه…" : "ساخت خلاصه"}
          </button>
          {query.isLoading && <p role="status">در حال دریافت خلاصه…</p>}
          {(query.isError || create.isError) && (
            <p role="alert">
              دریافت یا ساخت خلاصه انجام نشد. می‌توانید پرونده را به‌صورت دستی
              پیگیری کنید.
            </p>
          )}
          {data && (
            <div>
              <p className="text-sm">
                {data.stale
                  ? "خلاصه قدیمی است؛ گفت‌وگو تغییر کرده است."
                  : "خلاصهٔ نسخهٔ فعلی گفت‌وگو"}
              </p>
              <p className="mt-2 whitespace-pre-wrap" dir="auto">
                {data.model_text}
              </p>
            </div>
          )}
          {!data && query.isSuccess && !unauthorized && (
            <p>هنوز خلاصه‌ای ثبت نشده است.</p>
          )}
        </div>
      )}
    </section>
  );
}
