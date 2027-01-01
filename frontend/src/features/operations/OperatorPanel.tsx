import { useQuery, useQueryClient } from "@tanstack/react-query";
import {
  useEffect,
  useLayoutEffect,
  useMemo,
  useRef,
  useState,
  type ReactNode,
} from "react";
import { ApiError, apiJson } from "../../api/client";
import { apiPaths } from "../../api/paths";
import { CaseHistory } from "../reservations/CaseHistory";
import { CloseCaseAction } from "../reservations/CloseCaseAction";
import { AcceptCaseAction, AcceptanceFeedback } from "./AcceptCaseAction";
import {
  caseVersion,
  createCaseFreshness,
  readCaseList,
} from "./caseFreshness";
import {
  dashboardAccessDenied,
  dashboardRefreshMs,
  readDashboard,
} from "./dashboardRead";
import { OperatorReply } from "./OperatorReply";
import { TransferCaseAction, useCaseTransfer } from "./TransferCaseAction";

const tabs = [
  ["waiting", "در انتظار"],
  ["in_progress", "پرونده‌های من"],
  ["closed", "بسته‌شده"],
] as const;
type Tab = (typeof tabs)[number][0];
const kinds = {
  earbud_case: "کیس هندزفری",
  wallet: "کیف پول",
  phone: "گوشی",
  bag: "کیف",
  keys: "کلید",
  other: "سایر",
};
type Summary = {
  id: number;
  tracking_code: string;
  kind: keyof typeof kinds;
  status: Tab | "ai_active";
  assignee: string | null;
  version?: number;
  operator_id?: number | null;
};

function legacyRows(rows?: Summary[]) {
  return !!rows?.length && rows.every((row) => row.version === undefined);
}

function canAccept(row: Summary) {
  return (
    row.status === "waiting" &&
    row.assignee === null &&
    Number.isSafeInteger(row.id) &&
    row.id > 0
  );
}

function canClose(row: Summary) {
  return (
    row.status === "in_progress" &&
    row.assignee !== null &&
    Number.isSafeInteger(row.id) &&
    row.id > 0
  );
}

type Props = {
  accountId: number;
  token: string;
  sessionSignal: AbortSignal;
  onReauthenticate: () => void;
  onSelect?: (caseId: number | null) => void;
  renderSelectedCase?: (caseId: number) => ReactNode;
};

export function OperatorPanel(props: Props) {
  return <Queue key={props.accountId} {...props} />;
}

function Queue({
  accountId,
  token,
  sessionSignal,
  onReauthenticate,
  onSelect,
  renderSelectedCase,
}: Props) {
  const client = useQueryClient();
  const freshness = useMemo(
    () => createCaseFreshness(sessionSignal),
    [sessionSignal],
  );
  const [tab, setTab] = useState<Tab>("waiting");
  const [search, setSearch] = useState("");
  const [settledSearch, setSettledSearch] = useState("");
  const term = search.trim();
  const debouncing = term !== settledSearch;
  useEffect(() => {
    if (!debouncing) return;
    const timer = window.setTimeout(() => setSettledSearch(term), 250);
    return () => window.clearTimeout(timer);
  }, [term, debouncing]);
  const [kind, setKind] = useState("");
  const [selected, setSelected] = useState<number | null>(null);
  const [replyUnavailable, setReplyUnavailable] = useState(false);
  const [revokedCase, setRevokedCase] = useState<number | null>(null);
  const transferAccess = { accountId, token, sessionSignal, onReauthenticate };
  const transfer = useCaseTransfer(transferAccess, setRevokedCase, freshness);
  const [feedbackCase, setFeedbackCase] = useState<Summary | null>(null);
  const params = new URLSearchParams({ status: tab });
  if (tab === "in_progress") params.set("mine", "true");
  if (term) params.set("q", term);
  const filters = params.toString();
  const path = apiPaths.cases + "?" + filters;
  const filter = {
    key: filters,
    status: tab,
    mine: tab === "in_progress" ? accountId : undefined,
  };
  const listKey = [accountId, apiPaths.cases, filters];
  const query = useQuery<Summary[]>({
    queryKey: listKey,
    enabled: ({ state }) =>
      !sessionSignal.aborted &&
      !debouncing &&
      !(state.error instanceof ApiError && state.error.status === 422),
    refetchInterval: ({ state }) => {
      if (
        dashboardAccessDenied(state.error) ||
        (state.error instanceof ApiError && state.error.status === 422)
      )
        return false;
      return legacyRows(state.data) ? 1500 : dashboardRefreshMs;
    },
    queryFn: async ({ signal }) => {
      const scope = AbortSignal.any([signal, sessionSignal]);
      const startedAt = freshness.revision();
      const previous = client.getQueryData<Summary[]>(listKey);
      const list = await readDashboard(
        scope,
        async (readSignal) => {
          const candidate = await readCaseList<Summary>(
            path,
            token,
            readSignal,
          );
          readSignal.throwIfAborted();
          freshness.checkList(candidate, filter);
          return candidate;
        },
        !legacyRows(previous),
      );
      scope.throwIfAborted();
      const verifyCase = freshness.legacyMineConflict(list, filter);
      if (verifyCase !== undefined) {
        try {
          const detail = await readDashboard(
            scope,
            (readSignal) =>
              apiJson<{
                case_id: number;
                version: number;
                status: string;
                operator: { id: number; role: string } | null;
              }>(apiPaths.caseDetail(verifyCase), {
                token,
                signal: readSignal,
              }),
            false,
          );
          if (
            detail.case_id === verifyCase &&
            caseVersion(detail.version) &&
            detail.status === "in_progress" &&
            detail.operator?.id === accountId &&
            detail.operator.role === "operator"
          )
            freshness.observe(verifyCase, {
              version: detail.version,
              status: detail.status,
              operatorId: accountId,
            });
        } catch (error) {
          if (
            !(error instanceof ApiError) ||
            ![403, 404].includes(error.status)
          )
            throw error;
        }
      }
      return freshness.reconcileList(
        list,
        client.getQueryData<Summary[]>(listKey) ?? [],
        startedAt,
        filter,
      );
    },
    gcTime: 0,
    networkMode: "always",
  });
  const rows =
    query.data?.filter(
      (row) =>
        (!kind || row.kind === kind) &&
        !(
          tab === "in_progress" &&
          caseVersion(row.version) &&
          row.version <= transfer.transferredVersion(row.id)
        ),
    ) ?? [];
  const error = query.error instanceof ApiError ? query.error.status : null;
  const showQueue =
    !query.isError ||
    (query.data !== undefined &&
      error !== 422 &&
      !dashboardAccessDenied(query.error));
  const removed =
    selected !== null &&
    query.isSuccess &&
    !query.isFetching &&
    !rows.some((row) => row.id === selected);
  useEffect(() => {
    if (!removed || selected === revokedCase) return;
    // A queue refresh can remove the row before its result has been read.
    // User navigation and filter changes clear the selection via select().
    if (tab === "in_progress") setReplyUnavailable(true);
    setSelected(null);
    onSelect?.(null);
  }, [removed, selected, revokedCase, tab, onSelect]);
  function select(row: Summary | null) {
    setReplyUnavailable(false);
    const id = row?.id ?? null;
    setFeedbackCase(
      row &&
        ((tab === "waiting" && canAccept(row)) ||
          (tab === "in_progress" && canClose(row)))
        ? row
        : null,
    );
    if (id === selected) return;
    setRevokedCase(null);
    setSelected(id);
    onSelect?.(id);
  }
  function changeSearch(value: string) {
    select(null);
    setSearch(value);
    if (!value.trim()) setSettledSearch("");
  }
  // Keep the outcome visible after a refresh removes a closed case from "mine".
  const inQueue =
    tab === "in_progress" &&
    query.isSuccess &&
    rows.some((row) => row.id === selected && canClose(row));
  // A transfer can finish before or after the row leaves My Cases.
  const revoked = feedbackCase?.id === revokedCase;
  const mineButton = useRef<HTMLButtonElement>(null);
  const focusedControl = useRef<HTMLElement | null>(null);
  useLayoutEffect(() => {
    // A remote transfer can remove the composer before the list refreshes.
    const control = focusedControl.current;
    if (!control || control.isConnected) return;
    focusedControl.current = null;
    if (
      tab === "in_progress" &&
      (removed || revoked || replyUnavailable) &&
      document.activeElement === document.body
    )
      mineButton.current?.focus();
  });
  const handoff =
    feedbackCase?.status === "in_progress" &&
    caseVersion(feedbackCase.version) &&
    (revoked || replyUnavailable)
      ? { ...feedbackCase, version: feedbackCase.version }
      : undefined;
  const handoffFilters = new URLSearchParams({
    q: handoff?.tracking_code ?? "",
  });
  const handoffKey = [accountId, "case-transfer-status", handoff?.id];
  const handoffStatus = useQuery<Summary | null>({
    queryKey: handoffKey,
    enabled: !!handoff && !sessionSignal.aborted,
    gcTime: 0,
    refetchInterval: ({ state }) =>
      dashboardAccessDenied(state.error) ? false : dashboardRefreshMs,
    queryFn: async ({ signal }) => {
      if (!handoff) return null;
      const scope = AbortSignal.any([signal, sessionSignal]);
      return readDashboard(scope, async (readSignal) => {
        const list = await readCaseList<Summary>(
          apiPaths.cases + "?" + handoffFilters.toString(),
          token,
          readSignal,
        );
        readSignal.throwIfAborted();
        const row = list.rows.find((item) => item.id === handoff.id);
        freshness.checkList(
          { ...list, rows: row ? [row] : [] },
          { key: "handoff" },
        );
        const previous = client.getQueryData<Summary | null>(handoffKey);
        if (
          previous &&
          caseVersion(previous.version) &&
          (!caseVersion(row?.version) || row.version < previous.version)
        )
          throw new Error("Stale transfer status");
        return row?.status === "in_progress" &&
          caseVersion(row.version) &&
          row.version > handoff.version &&
          row.operator_id !== undefined &&
          row.operator_id !== null &&
          row.operator_id !== accountId &&
          row.assignee
          ? row
          : null;
      });
    },
  });
  const transferredVersion =
    selected === null ? -1 : transfer.transferredVersion(selected);
  // After transfer, a stale queue row cannot authorize closure. Wait for
  // the same fresh assignment check as replies before offering it again.
  const verifyReassignment = transferredVersion >= 0 && !replyUnavailable;
  const unavailableNotice = replyUnavailable && !revoked && (
    <p role="alert" className="rounded-xl bg-amber-50 p-4 text-amber-950">
      امکان ارسال پیام به این پرونده را ندارید. ممکن است مسئول پرونده تغییر کرده
      یا پرونده بسته شده باشد. پیش‌نویس شما محفوظ است.
    </p>
  );
  const closure =
    feedbackCase?.status === "in_progress" && !revoked ? (
      <CloseCaseAction
        key={feedbackCase.id}
        caseId={feedbackCase.id}
        trackingCode={feedbackCase.tracking_code}
        accountId={accountId}
        token={token}
        sessionSignal={sessionSignal}
        onReauthenticate={onReauthenticate}
        inQueue={inQueue}
        unavailableNotice={unavailableNotice}
      />
    ) : (
      unavailableNotice
    );
  return (
    <section
      dir="rtl"
      aria-label="پرونده‌ها"
      className="mt-6 space-y-4 text-slate-900"
    >
      <h2 className="text-xl font-bold">پرونده‌ها</h2>
      <div
        role="group"
        aria-label="وضعیت پرونده"
        className="flex rounded-xl bg-emerald-50 p-1 text-sm"
      >
        {tabs.map(([value, label]) => (
          <button
            type="button"
            key={value}
            ref={value === "in_progress" ? mineButton : undefined}
            aria-pressed={tab === value}
            className="grow rounded-lg px-1 py-3 aria-pressed:bg-emerald-900 aria-pressed:text-white"
            onClick={() => {
              if (value !== tab) {
                select(null);
                setTab(value);
              }
            }}
          >
            {label}
          </button>
        ))}
      </div>
      <label className="block text-sm">
        کد پیگیری
        <input
          type="search"
          dir="ltr"
          value={search}
          onChange={(event) => changeSearch(event.target.value)}
          className="mt-1 w-full rounded-xl border border-slate-300 p-3"
        />
      </label>
      <div className="flex flex-wrap items-center justify-between gap-2 text-sm">
        <select
          aria-label="نوع وسیله"
          className="rounded-xl border border-slate-300 p-2"
          value={kind}
          onChange={(event) => {
            select(null);
            setKind(event.target.value);
          }}
        >
          <option value="">همهٔ وسایل</option>
          {Object.entries(kinds).map(([key, title]) => (
            <option key={key} value={key}>
              {title}
            </option>
          ))}
        </select>
        <button
          type="button"
          className="p-2 text-emerald-800 underline"
          onClick={() => {
            setKind("");
            changeSearch("");
          }}
        >
          پاک کردن فیلترها
        </button>
      </div>
      {feedbackCase?.status === "waiting" && (
        <AcceptanceFeedback
          accountId={accountId}
          caseId={feedbackCase.id}
          trackingCode={feedbackCase.tracking_code}
        />
      )}
      {transfer.feedback}
      {!dashboardAccessDenied(handoffStatus.error) && handoffStatus.data && (
        <p
          role="status"
          className="rounded-xl bg-emerald-50 p-4 text-emerald-950"
        >
          پروندهٔ <bdi>{handoffStatus.data.tracking_code}</bdi> واگذار شد. مسئول
          فعلی: {handoffStatus.data.assignee}
        </p>
      )}
      {!inQueue && closure}
      {error === 422 ? (
        <p role="alert" className="rounded-xl bg-red-50 p-4 text-red-900">
          فیلترهای جست‌وجو معتبر نیستند. کد پیگیری را اصلاح کنید یا فیلترها را
          پاک کنید.
        </p>
      ) : query.isError ? (
        <div role="alert" className="rounded-xl bg-red-50 p-4 text-red-900">
          {error === 401
            ? "نشست شما معتبر نیست."
            : error === 403
              ? "به این فهرست دسترسی ندارید."
              : "دریافت پرونده‌ها انجام نشد."}
          <button
            type="button"
            className="mx-2 underline"
            onClick={
              error === 401 ? onReauthenticate : () => void query.refetch()
            }
          >
            {error === 401 ? "ورود دوباره" : "تلاش دوباره"}
          </button>
        </div>
      ) : null}
      {debouncing || query.isPending ? (
        <p role="status">در حال دریافت پرونده‌ها…</p>
      ) : !showQueue ? null : rows.length === 0 ? (
        <p role="status">پرونده‌ای پیدا نشد.</p>
      ) : (
        <ul className="space-y-2">
          {rows.map((row) => (
            <li
              key={row.id}
              onFocusCapture={(event) => {
                focusedControl.current = event.target;
              }}
              onBlurCapture={(event) => {
                if (event.relatedTarget) focusedControl.current = null;
              }}
            >
              <button
                type="button"
                aria-pressed={selected === row.id}
                aria-expanded={selected === row.id}
                onClick={() => select(selected === row.id ? null : row)}
                className="w-full rounded-xl border border-slate-200 p-4 text-start aria-pressed:border-emerald-700 aria-pressed:bg-emerald-50"
              >
                <span className="flex flex-wrap justify-between gap-2 font-bold">
                  <bdi dir="ltr" className="break-all">
                    {row.tracking_code}
                  </bdi>
                  {kinds[row.kind]}
                </span>
                <span className="mt-2 flex flex-wrap justify-between gap-2 text-sm text-slate-600">
                  <span>
                    {row.status === "in_progress"
                      ? "در حال رسیدگی"
                      : row.status === "waiting"
                        ? "در انتظار"
                        : row.status === "ai_active"
                          ? "گفت‌وگو با دستیار"
                          : "بسته‌شده"}
                  </span>
                  <span>{row.assignee ?? "بدون کارشناس"}</span>
                </span>
              </button>
              {selected === row.id &&
                query.isSuccess &&
                tab === "waiting" &&
                canAccept(row) && (
                  <div className="mt-2">
                    <AcceptCaseAction
                      accountId={accountId}
                      caseId={row.id}
                      token={token}
                      sessionSignal={sessionSignal}
                      onReauthenticate={onReauthenticate}
                      panel={{
                        trackingCode: row.tracking_code,
                        refreshing: query.isFetching,
                      }}
                    />
                  </div>
                )}
              {selected === row.id &&
                tab === "in_progress" &&
                row.status === "in_progress" &&
                revokedCase !== row.id &&
                !replyUnavailable && (
                  <OperatorReply
                    accountId={accountId}
                    caseId={row.id}
                    token={token}
                    freshness={freshness}
                    onUnavailable={() => setReplyUnavailable(true)}
                    transferredVersion={transferredVersion}
                    renderAssignmentAction={(version) => (
                      <>
                        <TransferCaseAction
                          {...transferAccess}
                          caseId={row.id}
                          trackingCode={row.tracking_code}
                          version={version}
                          transfer={transfer}
                        />
                        {inQueue && verifyReassignment && closure}
                      </>
                    )}
                  />
                )}
              {selected === row.id && inQueue && !verifyReassignment && closure}
              {selected === row.id &&
                Number.isSafeInteger(row.id) &&
                row.id > 0 && (
                  <CaseHistory
                    accountId={accountId}
                    caseId={row.id}
                    token={token}
                    sessionSignal={sessionSignal}
                    onReauthenticate={onReauthenticate}
                  />
                )}
              {selected === row.id && renderSelectedCase?.(row.id)}
            </li>
          ))}
        </ul>
      )}
      {selected !== null &&
        selected === revokedCase &&
        query.isSuccess &&
        !rows.some((row) => row.id === selected) &&
        renderSelectedCase?.(selected)}
    </section>
  );
}
