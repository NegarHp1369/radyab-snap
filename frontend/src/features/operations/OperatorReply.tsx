import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useCallback, useContext, useEffect, useRef, useState } from "react";
import { ApiError, apiJson } from "../../api/client";
import { apiPaths } from "../../api/paths";
import { DraftComposer, type DraftSubmission } from "../accounts/DraftComposer";
import { DraftContext } from "../accounts/drafts";

type Props = {
  accountId: number;
  caseId: number;
  token: string;
  onUnavailable: () => void;
};

type Detail = {
  case_id: number;
  status: string;
  operator: { id: number; role: string } | null;
  version: number;
  chat_version: number;
};

const senders = {
  passenger: "مسافر",
  operator: "کارشناس",
  assistant: "دستیار",
  system: "سامانه",
};

type Message = {
  id: number;
  seq_no: number;
  sender: keyof typeof senders;
  body: string;
  status: string;
  created_at: string;
};

const time = new Intl.DateTimeFormat("fa-IR", {
  dateStyle: "short",
  timeStyle: "short",
});

function assigned(data: Detail | undefined, caseId: number, accountId: number) {
  return (
    data?.case_id === caseId &&
    data.status === "in_progress" &&
    data.operator?.id === accountId &&
    data.operator.role === "operator"
  );
}

export function OperatorReply(props: Props) {
  const scope = useContext(DraftContext);
  if (
    !scope ||
    scope.signal.aborted ||
    scope.user.role !== "operator" ||
    scope.user.id !== props.accountId ||
    !props.token
  )
    return null;

  return (
    <Conversation
      key={props.accountId + ":" + props.caseId}
      {...props}
      sessionSignal={scope.signal}
      reauthenticate={scope.reauthenticate}
    />
  );
}

function Conversation({
  accountId,
  caseId,
  token,
  onUnavailable,
  sessionSignal,
  reauthenticate,
}: Props & { sessionSignal: AbortSignal; reauthenticate: () => void }) {
  const client = useQueryClient();
  const detailPath = apiPaths.caseDetail(caseId);
  const messagesPath = apiPaths.messages(caseId);
  const detailKey = [accountId, detailPath];
  const historyKey = [accountId, messagesPath, 0];
  const pending = useRef<AbortController | null>(null);
  const [validation, setValidation] = useState(false);
  useEffect(() => () => pending.current?.abort(), [sessionSignal]);

  const refreshLists = useCallback(() => {
    void client.invalidateQueries({ queryKey: [accountId, apiPaths.cases] });
  }, [accountId, client]);

  const deny = useCallback(() => {
    // Keep the explanation in the panel even if My Cases drops this row.
    pending.current?.abort();
    onUnavailable();
    refreshLists();
  }, [onUnavailable, refreshLists]);

  async function read<T>(path: string, signal: AbortSignal) {
    const combined = AbortSignal.any([signal, sessionSignal]);
    try {
      const data = await apiJson<T>(path, { token, signal: combined });
      combined.throwIfAborted();
      return data;
    } catch (error) {
      combined.throwIfAborted();
      if (error instanceof ApiError) {
        if (error.status === 401) reauthenticate();
        if (error.status === 403 || error.status === 404) deny();
      }
      throw error;
    }
  }

  const detail = useQuery({
    queryKey: detailKey,
    gcTime: 0,
    refetchInterval: 3000,
    queryFn: async ({ signal }) => {
      const data = await read<Detail>(detailPath, signal);
      const previous = client.getQueryData<Detail>(detailKey);
      if (
        data.case_id !== caseId ||
        (previous &&
          (data.version < previous.version ||
            data.chat_version < previous.chat_version))
      )
        throw new Error("Unexpected case or stale version");
      return data;
    },
  });
  // A cached row alone cannot authorize a newly opened conversation. Another
  // panel query can also change the current assignment while this one is open.
  const verified = detail.isFetchedAfterMount && detail.isSuccess;
  const canReply = verified && assigned(detail.data, caseId, accountId);
  useEffect(() => {
    if (verified && !canReply) deny();
  }, [verified, canReply, deny]);

  const history = useQuery({
    queryKey: historyKey,
    enabled: canReply,
    gcTime: 0,
    refetchInterval: 3000,
    queryFn: async ({ signal }) => {
      const rows = await read<Message[]>(messagesPath + "?after=0", signal);
      const previous = client.getQueryData<Message[]>(historyKey);
      if (
        previous &&
        (rows.at(-1)?.seq_no ?? 0) < (previous.at(-1)?.seq_no ?? 0)
      )
        return previous;
      return rows;
    },
  });

  async function sendReply({ text, clientId, signal }: DraftSubmission) {
    if (pending.current) throw new Error("Reply already pending");
    const isCurrent = () =>
      assigned(client.getQueryData<Detail>(detailKey), caseId, accountId);
    if (!isCurrent()) {
      deny();
      throw new Error("Case no longer assigned");
    }
    const controller = new AbortController();
    pending.current = controller;
    const combined = AbortSignal.any([signal, controller.signal]);
    const body = text.trim();
    setValidation(false);
    try {
      const saved = await apiJson<Message>(messagesPath, {
        method: "POST",
        token,
        signal: combined,
        body: { body, client_message_id: clientId },
      });
      combined.throwIfAborted();
      if (
        saved.sender !== "operator" ||
        saved.status !== "complete" ||
        saved.body !== body ||
        !Number.isSafeInteger(saved.id) ||
        saved.id < 1 ||
        !Number.isSafeInteger(saved.seq_no) ||
        saved.seq_no < 1
      )
        throw new Error("Unexpected reply acknowledgment");
      void client.invalidateQueries({ queryKey: historyKey });
      void client.invalidateQueries({ queryKey: detailKey });
      refreshLists();
    } catch (error) {
      combined.throwIfAborted();
      if (error instanceof ApiError) {
        if (error.status === 422) setValidation(true);
        if (error.status === 403 || error.status === 404) deny();
        if (error.status === 409) {
          // Wait for current authority before allowing a retry.
          await client.invalidateQueries({ queryKey: detailKey });
          combined.throwIfAborted();
          if (isCurrent()) {
            void client.invalidateQueries({ queryKey: historyKey });
            refreshLists();
          }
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
      aria-label="گفت‌وگو با مسافر"
      className="mt-5 rounded-2xl border border-emerald-200 p-4"
    >
      <h2 className="text-lg font-bold">گفت‌وگو با مسافر</h2>
      {detail.isError || history.isError ? (
        <div role="alert" className="mt-3 text-red-800">
          دریافت گفت‌وگو انجام نشد.
          <button
            type="button"
            className="mx-2 underline"
            onClick={() => void (detail.isError ? detail : history).refetch()}
          >
            تلاش دوباره
          </button>
        </div>
      ) : !canReply || !history.isFetchedAfterMount || !history.data ? (
        <p role="status" className="mt-3">
          در حال دریافت گفت‌وگو…
        </p>
      ) : (
        <>
          {history.data.length ? (
            <ol
              aria-label="تاریخچهٔ گفت‌وگو"
              className="mt-3 grid max-h-80 gap-2 overflow-y-auto"
            >
              {history.data.map((item) => (
                <li
                  key={item.id}
                  className={
                    "max-w-[92%] rounded-xl p-3 " +
                    (item.sender === "operator"
                      ? "justify-self-end bg-emerald-50"
                      : "bg-slate-100")
                  }
                >
                  <strong className="text-sm">{senders[item.sender]}</strong>
                  <p
                    dir="auto"
                    className="whitespace-pre-wrap wrap-anywhere py-1"
                  >
                    {item.body}
                  </p>
                  <small className="text-slate-600">
                    <time dateTime={item.created_at}>
                      {time.format(new Date(item.created_at))}
                    </time>
                    {item.status !== "complete" && " · ناتمام"}
                  </small>
                </li>
              ))}
            </ol>
          ) : (
            <p className="mt-3 text-sm">هنوز پیامی در گفت‌وگو نیست.</p>
          )}
          <div onInput={() => setValidation(false)}>
            <DraftComposer caseId={caseId} kind="message" onSend={sendReply} />
          </div>
          {validation && (
            <p role="alert" className="mt-2 text-red-800">
              متن یا شناسهٔ پیام معتبر نیست.
            </p>
          )}
        </>
      )}
    </section>
  );
}
