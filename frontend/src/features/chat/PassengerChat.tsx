import { ChatAction } from "./ChatAction";
import { DraftComposer } from "../accounts/DraftComposer";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { apiJson, ApiError } from "../../api/client";
import { apiPaths } from "../../api/paths";
import type { ChatAccess } from "./OpenReport";

const states = {
  ai_active: "گفت‌وگو با دستیار",
  waiting: "در انتظار کارشناس",
  in_progress: "در حال پیگیری",
  closed: "بسته شده",
};
const senders = {
  passenger: "شما",
  assistant: "دستیار",
  operator: "کارشناس",
  system: "سامانه",
};
const delivery = {
  pending: "در صف",
  streaming: "در حال دریافت",
  complete: "ثبت شده",
  cancelled: "متوقف شده",
  interrupted: "پاسخ ناقص",
  failed: "ناموفق",
};
type Detail = {
  retry_message_id: number | null;
  reply_request_id: string | null;
  case_id: number;
  tracking_code: string;
  version: number;
  chat_version: number;
  operator: { display_name: string } | null;
  status: keyof typeof states;
};
type Message = {
  id: number;
  seq_no: number;
  body: string;
  sender: keyof typeof senders;
  status: keyof typeof delivery;
  created_at: string;
};
type Props = ChatAccess & { caseId: number; onBack: () => void };
const time = new Intl.DateTimeFormat("fa-IR", {
  dateStyle: "short",
  timeStyle: "short",
});

export function PassengerChat({
  caseId,
  accountId,
  token,
  sessionSignal,
  onBack,
  onReauthenticate,
}: Props) {
  const detailPath = apiPaths.caseDetail(caseId);
  const messagesPath = apiPaths.messages(caseId);
  const read = <T,>(path: string, signal: AbortSignal) =>
    apiJson<T>(path, {
      token,
      signal: AbortSignal.any([signal, sessionSignal]),
    });
  const detail = useQuery({
    queryKey: [accountId, detailPath],
    queryFn: ({ signal }) => read<Detail>(detailPath, signal),
    gcTime: 0,
    refetchInterval: 3000,
  });
  const history = useQuery({
    queryKey: [accountId, messagesPath, 0],
    queryFn: ({ signal }) => read<Message[]>(messagesPath + "?after=0", signal),
    gcTime: 0,
    refetchInterval: 3000,
  });
  const cache = useQueryClient();
  function refresh() {
    if (sessionSignal.aborted) return;
    for (const path of [messagesPath, detailPath])
      void cache.invalidateQueries({ queryKey: [accountId, path] });
  }
  const error = detail.error ?? history.error;
  const expired = error instanceof ApiError && error.status === 401;
  const info = detail.data;
  return (
    <section className="mt-5 grid gap-4">
      <button
        className="justify-self-start text-emerald-800 underline"
        onClick={onBack}
      >
        بازگشت به سفرها
      </button>
      {error ? (
        <div role="alert">
          دریافت گفت‌وگو ممکن نشد.
          <button
            className="mx-2 underline"
            onClick={
              expired
                ? onReauthenticate
                : () => {
                    void detail.refetch();
                    void history.refetch();
                  }
            }
          >
            {expired ? "ورود دوباره" : "تلاش دوباره"}
          </button>
        </div>
      ) : !info || !history.data ? (
        <p role="status">در حال دریافت گفت‌وگو…</p>
      ) : (
        <>
          <header className="rounded-2xl bg-emerald-50 p-4">
            <h2 className="font-bold">
              پرونده <bdi>{info.tracking_code}</bdi>
            </h2>
            <p role="status">
              {states[info.status]}
              {info.operator && " · " + info.operator.display_name}
            </p>
          </header>
          <ol
            className="grid max-h-[55vh] gap-3 overflow-y-auto"
            aria-label="تاریخچهٔ گفت‌وگو"
          >
            {history.data.map((message) => (
              <li
                key={message.id}
                className={
                  "max-w-[90%] rounded-xl p-3 " +
                  (message.sender === "passenger"
                    ? "bg-emerald-100"
                    : "justify-self-end bg-slate-100")
                }
              >
                <strong className="text-sm">{senders[message.sender]}</strong>
                <p
                  dir="auto"
                  className="whitespace-pre-wrap wrap-anywhere py-1"
                >
                  {message.body}
                </p>
                <small className="text-slate-600">
                  <time dateTime={message.created_at}>
                    {time.format(new Date(message.created_at))}
                  </time>{" "}
                  · {delivery[message.status]}
                </small>
              </li>
            ))}
          </ol>
          {info.status === "ai_active" && info.retry_message_id && (
            <ChatAction
              key={info.reply_request_id}
              caseId={caseId}
              retryMessageId={info.retry_message_id}
              token={token}
              signal={sessionSignal}
              onReauthenticate={onReauthenticate}
              refresh={refresh}
            />
          )}
          {info.status === "ai_active" && (
            <ChatAction
              caseId={caseId}
              token={token}
              signal={sessionSignal}
              onReauthenticate={onReauthenticate}
              refresh={refresh}
            />
          )}

          {info.status !== "closed" && (
            <DraftComposer
              caseId={caseId}
              kind="message"
              onSend={async ({ text, clientId, signal }) => {
                await apiJson<Message>(messagesPath, {
                  method: "POST",
                  token,
                  signal,
                  body: { body: text.trim(), client_message_id: clientId },
                });
                refresh();
              }}
            />
          )}
        </>
      )}
    </section>
  );
}
