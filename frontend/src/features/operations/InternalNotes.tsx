import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useContext, useEffect, useRef, useState } from "react";
import { ApiError, apiJson } from "../../api/client";
import { apiPaths } from "../../api/paths";
import { DraftComposer, type DraftSubmission } from "../accounts/DraftComposer";
import { DraftContext } from "../accounts/drafts";
import type { Session } from "../accounts/Login";

type Note = {
  id: number;
  case_id: number;
  author_id: number;
  author_name: string;
  client_note_id: string;
  body: string;
  created_at: string;
};

type Props = { caseId: number; session: Session };

const dateTime = new Intl.DateTimeFormat("fa-IR", {
  dateStyle: "medium",
  timeStyle: "short",
});

// Mount inside CurrentAccount for the selected case, alongside the public composer.
export function InternalNotes({ caseId, session }: Props) {
  const scope = useContext(DraftContext);
  if (
    !scope ||
    scope.signal.aborted ||
    scope.user.role !== "operator" ||
    scope.user.id !== session.user.id ||
    session.user.role !== "operator" ||
    !session.access_token
  )
    return null;

  return (
    <NotesPanel
      key={[scope.user.id, caseId].join(":")}
      caseId={caseId}
      session={session}
      sessionSignal={scope.signal}
      reauthenticate={scope.reauthenticate}
    />
  );
}

function NotesPanel({
  caseId,
  session,
  sessionSignal,
  reauthenticate,
}: Props & { sessionSignal: AbortSignal; reauthenticate: () => void }) {
  const client = useQueryClient();
  const path = apiPaths.notes(caseId);
  const queryKey = [session.user.id, path];
  const token = session.access_token;
  const [feedback, setFeedback] = useState("");
  const pending = useRef<AbortController | null>(null);
  useEffect(() => () => pending.current?.abort(), [sessionSignal]);

  const notes = useQuery({
    queryKey,
    gcTime: 0,
    networkMode: "always",
    queryFn: async ({ signal }) => {
      const combined = AbortSignal.any([signal, sessionSignal]);
      try {
        const rows = await apiJson<Note[]>(path, { token, signal: combined });
        combined.throwIfAborted();
        if (rows.some((row) => row.case_id !== caseId))
          throw new Error("Unexpected case in notes");
        return rows;
      } catch (error) {
        combined.throwIfAborted();
        if (error instanceof ApiError) {
          if (error.status === 401) reauthenticate();
          if (error.status === 403 || error.status === 404) {
            pending.current?.abort();
            setFeedback("");
            return null;
          }
        }
        throw error;
      }
    },
  });

  async function sendNote({ clientId, text, signal }: DraftSubmission) {
    const controller = new AbortController();
    pending.current = controller;
    const combined = AbortSignal.any([signal, controller.signal]);
    setFeedback("");
    try {
      const saved = await apiJson<Note>(path, {
        method: "POST",
        token,
        signal: combined,
        body: { body: text, client_note_id: clientId },
      });
      combined.throwIfAborted();
      if (
        saved.case_id !== caseId ||
        saved.author_id !== session.user.id ||
        saved.client_note_id !== clientId ||
        saved.body !== text
      )
        throw new Error("Unexpected note acknowledgement");
      setFeedback("یادداشت ثبت شد.");
      void client.invalidateQueries({ queryKey, exact: true });
    } catch (error) {
      combined.throwIfAborted();
      if (error instanceof ApiError) {
        if (error.status === 409) {
          setFeedback(
            "این شناسه قبلاً برای متن دیگری ثبت شده است. متن را ویرایش کنید.",
          );
          void client.invalidateQueries({ queryKey, exact: true });
        } else if (error.status === 422) {
          setFeedback("متن یا شناسهٔ یادداشت معتبر نیست.");
        } else if (error.status === 403 || error.status === 404) {
          // An older successful read must not restore the revoked data.
          await client.cancelQueries({ queryKey, exact: true });
          combined.throwIfAborted();
          client.setQueryData(queryKey, null);
        }
      }
      throw error;
    } finally {
      if (pending.current === controller) pending.current = null;
    }
  }

  return (
    <section
      dir="rtl"
      aria-label="یادداشت‌های داخلی"
      className="mt-6 min-w-0 rounded-2xl border border-emerald-900/15 p-4"
    >
      <header className="flex flex-wrap items-center gap-2">
        <h2 className="text-lg font-bold">یادداشت‌های داخلی</h2>
        <span className="inline-flex items-center gap-1 rounded-full bg-amber-50 px-2 py-1 text-xs font-bold text-amber-900">
          <svg
            aria-hidden="true"
            viewBox="0 0 20 20"
            fill="none"
            stroke="currentColor"
            strokeWidth="1.6"
            className="size-4"
          >
            <rect x="4" y="9" width="12" height="9" rx="2" />
            <path d="M6.5 9V6a3.5 3.5 0 0 1 7 0v3M10 12v3" />
          </svg>
          محرمانه
        </span>
      </header>
      {notes.isPending ? (
        <p className="mt-4" role="status">
          در حال دریافت یادداشت‌ها…
        </p>
      ) : notes.isError || !notes.data ? (
        <div className="mt-4">
          <p role="alert">
            {notes.isError
              ? "دریافت یادداشت‌ها انجام نشد."
              : "به یادداشت‌های این پرونده دسترسی ندارید یا پرونده پیدا نشد."}
          </p>
          <button
            type="button"
            className="mt-3 rounded-xl bg-emerald-800 px-4 py-2 text-white"
            onClick={() => void notes.refetch()}
          >
            تلاش دوباره
          </button>
        </div>
      ) : (
        <>
          {notes.data.length ? (
            <ol className="mt-4 divide-y divide-emerald-950/10 rounded-xl bg-emerald-50/60 px-3">
              {notes.data.map((note) => (
                <li key={note.id} className="py-3 wrap-anywhere">
                  <div className="flex flex-wrap items-baseline justify-between gap-1 text-sm">
                    <bdi className="font-bold">{note.author_name}</bdi>
                    <time
                      className="text-xs text-slate-600"
                      dateTime={note.created_at}
                    >
                      {dateTime.format(new Date(note.created_at))}
                    </time>
                  </div>
                  <p dir="auto" className="mt-1 whitespace-pre-wrap leading-7">
                    {note.body}
                  </p>
                </li>
              ))}
            </ol>
          ) : (
            <p role="status" className="mt-4 text-sm text-slate-600">
              هنوز یادداشتی ثبت نشده است.
            </p>
          )}
          <div onInput={() => setFeedback("")}>
            <DraftComposer caseId={caseId} kind="note" onSend={sendNote} />
          </div>
          {feedback && (
            <p role="status" className="mt-2 text-sm leading-7">
              {feedback}
            </p>
          )}
        </>
      )}
    </section>
  );
}
