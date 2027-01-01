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
  edited_text: string | null;
  status: "draft" | "edited" | "approved" | "rejected";
  revision: number;
  reviewed_by: number | null;
  reviewed_at: string | null;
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
    refetchInterval: 2000,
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
  const data = !query.isError && !unauthorized ? query.data : undefined;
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
          {data?.map((summary) => (
            <SummaryReview
              key={summary.id}
              summary={summary}
              accountId={accountId}
              token={token}
              sessionSignal={sessionSignal}
              onReauthenticate={onReauthenticate}
            />
          ))}
          {data?.length === 0 && query.isSuccess && !unauthorized && (
            <p>هنوز خلاصه‌ای ثبت نشده است.</p>
          )}
        </div>
      )}
    </section>
  );
}

function SummaryReview({
  summary,
  accountId,
  token,
  sessionSignal,
  onReauthenticate,
}: {
  summary: Summary;
  accountId: number;
  token: string;
  sessionSignal: AbortSignal;
  onReauthenticate: () => void;
}) {
  const client = useQueryClient();
  const key = [accountId, apiPaths.summaries(summary.case_id)];
  const [text, setText] = useState(summary.edited_text ?? summary.model_text);
  const [revision, setRevision] = useState(summary.revision);
  const controller = useRef<AbortController | null>(null);
  useEffect(() => () => controller.current?.abort(), []);
  const review = useMutation({
    mutationFn: async (action: "edited" | "approved" | "rejected") => {
      await client.cancelQueries({ queryKey: key, exact: true });
      controller.current = new AbortController();
      const signal = AbortSignal.any([
        controller.current.signal,
        sessionSignal,
      ]);
      const result = await apiJson<Summary>(apiPaths.summary(summary.id), {
        method: "PATCH",
        token,
        signal,
        body:
          action === "edited"
            ? { action, revision, edited_text: text }
            : { action, revision },
      });
      signal.throwIfAborted();
      if (result.id !== summary.id || result.case_id !== summary.case_id)
        throw new Error("Unexpected summary");
      return result;
    },
    onSuccess: async (result) => {
      await client.cancelQueries({ queryKey: key, exact: true });
      setRevision(result.revision);
      setText(result.edited_text ?? result.model_text);
      client.setQueryData<Summary[]>(key, (rows) =>
        rows?.map((row) =>
          row.id === result.id && row.revision <= result.revision
            ? result
            : row,
        ),
      );
      void client.invalidateQueries({ queryKey: key, exact: true });
    },
    onError: (error) => {
      if (error instanceof ApiError && error.status === 401) onReauthenticate();
      if (error instanceof ApiError && [401, 403, 404].includes(error.status))
        client.removeQueries({ queryKey: key, exact: true });
      if (error instanceof ApiError && error.status === 409)
        void client.invalidateQueries({ queryKey: key, exact: true });
    },
  });
  const changed = revision !== summary.revision;
  const unsaved = text !== (summary.edited_text ?? summary.model_text);
  const denied =
    review.error instanceof ApiError &&
    [401, 403, 404].includes(review.error.status);
  if (denied) return <p role="alert">دسترسی به خلاصه وجود ندارد.</p>;
  return (
    <article className="rounded-xl bg-emerald-50 p-3 space-y-3">
      <p className="text-sm">
        {summary.stale
          ? "خلاصه قدیمی است؛ گفت‌وگو تغییر کرده است."
          : "خلاصهٔ نسخهٔ فعلی گفت‌وگو"}
      </p>
      <div>
        <p className="font-bold">متن اصلی مدل</p>
        <p className="whitespace-pre-wrap" dir="auto">
          {summary.model_text}
        </p>
      </div>
      {summary.edited_text && (
        <div>
          <p className="font-bold">نظر ثبت‌شدهٔ کارشناس</p>
          <p className="whitespace-pre-wrap" dir="auto">
            {summary.edited_text}
          </p>
        </div>
      )}
      <p>
        وضعیت:{" "}
        {
          {
            draft: "پیش‌نویس",
            edited: "ویرایش‌شده",
            approved: "تأییدشده",
            rejected: "ردشده",
          }[summary.status]
        }
      </p>
      {summary.reviewed_at && (
        <time dateTime={summary.reviewed_at}>
          زمان بازبینی: {new Date(summary.reviewed_at).toLocaleString("fa-IR")}
        </time>
      )}
      <label className="block">
        متن بازبینی{" "}
        <textarea
          value={text}
          disabled={review.isPending}
          onChange={(event) => setText(event.target.value)}
          className="block w-full rounded border p-2"
        />
      </label>
      {unsaved && <p>برای تأیید متن ویرایش‌شده، ابتدا ویرایش را ثبت کنید.</p>}
      {(changed ||
        (review.error instanceof ApiError && review.error.status === 409)) && (
        <p role="alert">
          خلاصه هم‌زمان تغییر کرده است. متن خود را نگه دارید و نسخهٔ جدید را
          بازبینی کنید.
        </p>
      )}
      {changed && (
        <button
          type="button"
          onClick={() => {
            setRevision(summary.revision);
            review.reset();
          }}
        >
          استفاده از نسخهٔ تازه با حفظ متن من
        </button>
      )}
      {review.isError &&
        !(review.error instanceof ApiError && review.error.status === 409) && (
          <p role="alert">ثبت بازبینی انجام نشد.</p>
        )}
      <div className="flex flex-wrap gap-2">
        <button
          type="button"
          disabled={review.isPending || changed || !text.trim()}
          onClick={() => review.mutate("edited")}
        >
          ثبت ویرایش
        </button>
        <button
          type="button"
          disabled={review.isPending || changed || unsaved}
          onClick={() => review.mutate("approved")}
        >
          تأیید خلاصه
        </button>
        <button
          type="button"
          disabled={review.isPending || changed}
          onClick={() => review.mutate("rejected")}
        >
          رد خلاصه
        </button>
      </div>
    </article>
  );
}
