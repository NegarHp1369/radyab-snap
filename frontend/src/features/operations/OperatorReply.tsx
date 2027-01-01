import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  useCallback,
  useContext,
  useEffect,
  useRef,
  useState,
  useSyncExternalStore,
  type ReactNode,
} from "react";
import { ApiError, apiJson } from "../../api/client";
import { apiPaths } from "../../api/paths";
import { DraftComposer } from "../accounts/DraftComposer";
import { DraftContext, type Draft } from "../accounts/drafts";
import {
  acceptsAssignment,
  caseVersion,
  sameAssignment,
  type CaseFreshness,
} from "./caseFreshness";
import {
  dashboardAccessDenied,
  dashboardRefreshMs,
  readDashboard,
} from "./dashboardRead";

type Props = {
  accountId: number;
  caseId: number;
  token: string;
  freshness: CaseFreshness;
  onUnavailable: () => void;
  transferredVersion?: number;
  renderAssignmentAction?: (version: number) => ReactNode;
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

class ConflictingAssignment extends Error {}

function assignment(detail: Detail) {
  return {
    version: detail.version,
    status: detail.status,
    operatorId: detail.operator?.id ?? null,
  };
}

function reconcileHistory(rows: Message[], previous?: Message[]): Message[] {
  const bySequence = new Map<number, Message>();
  const ids = new Set<number>();
  for (const row of rows) {
    if (!caseVersion(row.id) || row.id === 0 || !caseVersion(row.seq_no))
      throw new Error("Invalid message identity");
    const existing = bySequence.get(row.seq_no);
    if (existing?.id === row.id) continue;
    if (existing || ids.has(row.id))
      throw new Error("Conflicting message identity");
    ids.add(row.id);
    bySequence.set(row.seq_no, row);
  }
  const ordered = [...bySequence.values()].sort((a, b) => a.seq_no - b.seq_no);
  if (
    ordered.some((row, index) => row.seq_no !== index + 1) ||
    previous?.some((row, index) => ordered[index]?.id !== row.id)
  )
    throw new Error("Incomplete public history");
  // A committed complete message cannot become partial in a later snapshot.
  return ordered.map((row, index) =>
    previous?.[index]?.status === "complete" ? previous[index] : row,
  );
}

const time = new Intl.DateTimeFormat("fa-IR", {
  dateStyle: "short",
  timeStyle: "short",
});

// Keep retry identity with the in-memory draft across case changes. No
// message text or account data survives the lifetime of the stored draft.
const replyIds = new WeakMap<Draft, string>();
function replyId(draft: Draft) {
  return replyIds.get(draft) ?? draft.clientId;
}

function useReplyDraft(accountId: number, caseId: number) {
  const { store } = useContext(DraftContext)!;
  const key = [accountId, "operator", caseId, "message"].join(":");
  const draft = useSyncExternalStore(store.subscribe, () => store.read(key));

  useEffect(() => {
    let previous = store.read(key);
    return store.subscribe(() => {
      const current = store.read(key);
      if (
        current &&
        previous &&
        current !== previous &&
        current.text.trim() === previous.text.trim()
      ) {
        replyIds.set(current, replyId(previous));
      }
      previous = current;
    });
  }, [store, key]);

  function confirm(id: string) {
    const latest = store.read(key);
    if (latest && replyId(latest) === id) store.confirm(key, latest);
  }
  return { draft, confirm };
}

function assigned(
  data: Detail | undefined,
  caseId: number,
  accountId: number,
  transferredVersion: number,
  freshness: CaseFreshness,
): data is Detail {
  const known = freshness.current(caseId);
  return (
    data?.case_id === caseId &&
    data.version > transferredVersion &&
    data.status === "in_progress" &&
    data.operator?.id === accountId &&
    data.operator.role === "operator" &&
    (!known || sameAssignment(assignment(data), known))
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
  freshness,
  onUnavailable,
  transferredVersion = -1,
  sessionSignal,
  reauthenticate,
  renderAssignmentAction,
}: Props & { sessionSignal: AbortSignal; reauthenticate: () => void }) {
  const client = useQueryClient();
  const detailPath = apiPaths.caseDetail(caseId);
  const messagesPath = apiPaths.messages(caseId);
  const detailKey = [accountId, detailPath];
  const historyKey = [accountId, messagesPath, 0];
  const pending = useRef<AbortController | null>(null);
  const [validation, setValidation] = useState(false);
  const { draft, confirm } = useReplyDraft(accountId, caseId);
  const [conflictId, setConflictId] = useState<string | null>(null);
  const conflict = draft && replyId(draft) === conflictId;
  const [notice, setNotice] = useState<{ id: number; text: string } | null>(
    null,
  );
  const lastSequence = useRef<number | null>(null);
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

  async function read<T>(
    path: string,
    signal: AbortSignal,
    reconcile: (data: T) => T,
  ) {
    const combined = AbortSignal.any([signal, sessionSignal]);
    try {
      return await readDashboard(combined, async (readSignal) => {
        const data = await apiJson<T>(path, { token, signal: readSignal });
        readSignal.throwIfAborted();
        return reconcile(data);
      });
    } catch (error) {
      combined.throwIfAborted();
      if (error instanceof ConflictingAssignment) deny();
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
    refetchInterval: dashboardRefreshMs,
    queryFn: async ({ signal }) => {
      const data = await read<Detail>(detailPath, signal, (incoming) => {
        if (
          incoming.case_id !== caseId ||
          !caseVersion(incoming.version) ||
          !caseVersion(incoming.chat_version) ||
          !["ai_active", "waiting", "in_progress", "closed"].includes(
            incoming.status,
          ) ||
          (incoming.operator !== null &&
            (!caseVersion(incoming.operator?.id) ||
              incoming.operator.id === 0 ||
              incoming.operator.role !== "operator"))
        )
          throw new Error("Unexpected case or version");

        const previous = client.getQueryData<Detail>(detailKey);
        const candidate = assignment(incoming);
        const known = freshness.current(caseId);
        if (
          !acceptsAssignment(candidate, known) ||
          (previous && !acceptsAssignment(candidate, assignment(previous)))
        ) {
          if (
            (candidate.version === known?.version ||
              candidate.version === previous?.version) &&
            (candidate.status !== "in_progress" ||
              candidate.operatorId !== accountId)
          )
            throw new ConflictingAssignment(
              "Case assignment could not be confirmed",
            );
          throw new Error("Stale case assignment");
        }
        return incoming;
      });
      signal.throwIfAborted();
      if (!freshness.observe(caseId, assignment(data)))
        throw new Error("Stale case assignment");
      return {
        ...data,
        chat_version: Math.max(
          data.chat_version,
          client.getQueryData<Detail>(detailKey)?.chat_version ?? 0,
        ),
      };
    },
  });
  // A cached row alone cannot authorize a newly opened conversation. Another
  // panel query can also change the current assignment while this one is open.
  const verified = detail.isFetchedAfterMount && detail.isSuccess;
  const hasAssignment = assigned(
    detail.data,
    caseId,
    accountId,
    transferredVersion,
    freshness,
  );
  const canReply =
    verified &&
    hasAssignment &&
    detail.data.version >= (freshness.current(caseId)?.version ?? 0);
  useEffect(() => {
    if (verified && !hasAssignment) deny();
  }, [verified, hasAssignment, deny]);

  const history = useQuery({
    queryKey: historyKey,
    enabled: canReply,
    gcTime: 0,
    refetchInterval: dashboardRefreshMs,
    queryFn: ({ signal }) =>
      read<Message[]>(messagesPath + "?after=0", signal, (rows) =>
        reconcileHistory(rows, client.getQueryData<Message[]>(historyKey)),
      ),
  });
  const conversation =
    hasAssignment &&
    history.isFetchedAfterMount &&
    !dashboardAccessDenied(detail.error) &&
    !dashboardAccessDenied(history.error)
      ? history.data
      : undefined;

  useEffect(() => {
    if (!history.isFetchedAfterMount || !history.data) return;
    const previous = lastSequence.current;
    lastSequence.current = history.data.at(-1)?.seq_no ?? 0;
    if (previous === null || lastSequence.current <= previous) return;
    const incoming = history.data.find(
      (item) => item.seq_no > previous && item.sender !== "operator",
    );
    if (incoming)
      setNotice({
        id: incoming.id,
        text: "پیام جدید از " + senders[incoming.sender] + " رسید.",
      });
  }, [history.data, history.isFetchedAfterMount]);

  async function sendReply(sent: Draft, asNew = false) {
    sessionSignal.throwIfAborted();
    if (pending.current) throw new Error("Reply already pending");
    const isCurrent = () => {
      const current = client.getQueryState<Detail>(detailKey);
      return (
        current?.status === "success" &&
        assigned(
          current.data,
          caseId,
          accountId,
          transferredVersion,
          freshness,
        ) &&
        current.data.version >= (freshness.current(caseId)?.version ?? 0)
      );
    };
    if (!isCurrent()) {
      throw new Error("Current assignment must be verified before sending");
    }
    if (asNew) {
      if (replyId(sent) !== conflictId)
        throw new Error("Conflict already resolved");
      replyIds.set(sent, crypto.randomUUID());
      setConflictId(null);
    }
    const controller = new AbortController();
    pending.current = controller;
    const combined = AbortSignal.any([sessionSignal, controller.signal]);
    const body = sent.text.trim();
    const clientId = replyId(sent);
    setValidation(false);
    setNotice(null);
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
      confirm(clientId);
      setNotice({ id: saved.id, text: "پیام شما ارسال شد." });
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
          const current = await detail.refetch();
          combined.throwIfAborted();
          if (error.detail === "Message ID conflict") setConflictId(clientId);
          if (current.isSuccess && isCurrent()) {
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

  const resend = useMutation({
    gcTime: 0,
    mutationFn: (rejected: Draft) => sendReply(rejected, true),
    onError: (error) => {
      if (
        !sessionSignal.aborted &&
        error instanceof ApiError &&
        error.status === 401
      )
        reauthenticate();
    },
  });

  return (
    <section
      dir="rtl"
      aria-label="گفت‌وگو با مسافر"
      className="mt-5 rounded-2xl border border-emerald-200 p-4"
    >
      <h2 className="text-lg font-bold">گفت‌وگو با مسافر</h2>
      {canReply && renderAssignmentAction?.(detail.data.version)}
      {(detail.isError || history.isError) && (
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
      )}
      {!conversation && !detail.isError && !history.isError && (
        <p role="status" className="mt-3">
          در حال دریافت گفت‌وگو…
        </p>
      )}
      {conversation && (
        <>
          <p
            role="status"
            aria-live="polite"
            aria-atomic="true"
            className="sr-only"
          >
            {notice && <span key={notice.id}>{notice.text}</span>}
          </p>
          {conversation.length ? (
            <ol
              aria-label="تاریخچهٔ گفت‌وگو"
              className="mt-3 grid max-h-80 gap-2 overflow-y-auto"
            >
              {conversation.map((item) => (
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
          <fieldset
            disabled={!canReply || conflict || resend.isPending}
            onInput={() => setValidation(false)}
          >
            <DraftComposer
              key={conflictId}
              caseId={caseId}
              kind="message"
              onSend={async (sent) => {
                if (
                  !draft ||
                  draft.clientId !== sent.clientId ||
                  conflict ||
                  resend.isPending
                )
                  throw new Error("Draft changed before submission");
                resend.reset();
                await sendReply(draft);
              }}
            />
          </fieldset>
          {conflict && (
            <div className="mt-2">
              <p role="alert" className="text-red-800">
                این شناسه قبلاً برای پیام دیگری استفاده شده است. پیش‌نویس محفوظ
                است. تاریخچه را بررسی کنید و در صورت نیاز پیام را با شناسهٔ تازه
                بفرستید.
              </p>
              <button
                type="button"
                className="mt-2 rounded-xl bg-emerald-800 px-4 py-2 text-white"
                disabled={!canReply}
                onClick={() => resend.mutate(draft)}
              >
                ارسال به‌عنوان پیام جدید
              </button>
              <button
                type="button"
                className="mx-3 underline"
                onClick={() => setConflictId(null)}
              >
                ویرایش پیش‌نویس
              </button>
            </div>
          )}
          {resend.isError && !conflict && (
            <p role="alert" className="mt-2 text-red-800">
              ارسال تأیید نشد. پیش‌نویس را بررسی کنید و دوباره تلاش کنید.
            </p>
          )}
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
