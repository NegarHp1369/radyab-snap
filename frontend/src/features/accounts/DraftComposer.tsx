import { useMutation } from "@tanstack/react-query";
import { useContext, useSyncExternalStore } from "react";
import { ApiError } from "../../api/client";
import { DraftContext, type Draft } from "./drafts";

type Target = { caseId: number; kind: "message" | "note" };
export type DraftSubmission = Target & Draft & { signal: AbortSignal };
type Props = Target & {
  onSend: (submission: DraftSubmission) => Promise<void>;
};

export function DraftComposer(props: Props) {
  const scope = useContext(DraftContext);
  if (!scope || (props.kind === "note" && scope.user.role !== "operator"))
    return null;
  const key = [scope.user.id, scope.user.role, props.caseId, props.kind].join(
    ":",
  );
  return <Editor key={key} draftKey={key} {...props} />;
}

function Editor({
  caseId,
  kind,
  onSend,
  draftKey,
}: Props & { draftKey: string }) {
  const { store, signal, reauthenticate } = useContext(DraftContext)!;
  const draft = useSyncExternalStore(store.subscribe, () =>
    store.read(draftKey),
  );
  const isNote = kind === "note";
  const send = useMutation({
    gcTime: 0,
    mutationFn: (sent: Draft) => onSend({ ...sent, caseId, kind, signal }),
    onSuccess: (_, sent) => {
      if (!signal.aborted) store.confirm(draftKey, sent);
    },
    onError: (error) => {
      if (!signal.aborted && error instanceof ApiError && error.status === 401)
        reauthenticate();
    },
  });
  return (
    <form
      className="mt-5"
      onSubmit={(event) => {
        event.preventDefault();
        if (draft?.text.trim() && !send.isPending && !signal.aborted)
          send.mutate(draft);
      }}
    >
      <label className="block font-bold">
        {isNote ? "یادداشت داخلی" : "پیام"}
        <textarea
          className="mt-2 block w-full rounded-xl border border-slate-300 p-3 font-normal outline-emerald-700"
          rows={3}
          dir="auto"
          autoComplete="off"
          value={draft?.text ?? ""}
          onKeyDown={(event) => {
            if (
              !isNote &&
              event.key === "Enter" &&
              !event.shiftKey &&
              !event.nativeEvent.isComposing
            ) {
              event.preventDefault();
              if (!event.repeat) event.currentTarget.form?.requestSubmit();
            }
          }}
          onChange={(event) => store.edit(draftKey, event.target.value)}
        />
      </label>
      {!isNote && (
        <p className="mt-1 text-sm text-slate-600">
          ارسال با Enter و خط جدید با Shift+Enter
        </p>
      )}
      {isNote && (
        <p className="mt-1 text-sm text-slate-600">
          فقط کارشناسان این یادداشت را می‌بینند.
        </p>
      )}
      {send.isError && (
        <p role="alert" className="mt-2 text-red-700">
          {send.error instanceof ApiError &&
          send.error.status === 409 &&
          !isNote
            ? "وضعیت گفت‌وگو تغییر کرده یا پاسخ قبلی در حال پردازش است. پیش‌نویس محفوظ است."
            : "ارسال تأیید نشد. پیش‌نویس را بررسی کنید و دوباره تلاش کنید."}
        </p>
      )}
      <button
        className="mt-3 rounded-xl bg-emerald-800 px-5 py-3 text-white disabled:opacity-50"
        disabled={!draft?.text.trim() || send.isPending}
        type="submit"
      >
        {send.isPending
          ? "در حال ارسال…"
          : isNote
            ? "ثبت یادداشت"
            : "ارسال پیام"}
      </button>
    </form>
  );
}
