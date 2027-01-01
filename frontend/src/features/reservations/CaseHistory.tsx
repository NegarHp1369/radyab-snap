import { useQuery } from "@tanstack/react-query";
import { useId, useState } from "react";
import { ApiError, apiJson } from "../../api/client";
import { apiPaths } from "../../api/paths";
import type { Session } from "../accounts/Login";
import type { CaseAccess } from "./useCloseCase";

const titles = {
  opened: "ثبت پرونده",
  operator_requested: "درخواست کارشناس",
  accepted: "پذیرش پرونده",
  transferred: "واگذاری پرونده",
  reserved: "رزرو وسیله",
  cancelled: "لغو رزرو",
  delivered: "تحویل وسیله",
  closed: "بستن پرونده بدون تحویل",
};

type CaseEvent = {
  id: number;
  case_id: number;
  kind: keyof typeof titles;
  occurred_at: string;
  actor: Session["user"];
  new_operator: Session["user"] | null;
  reservation_id: number | null;
  reason: string | null;
};

const dateTime = new Intl.DateTimeFormat("fa-IR", {
  dateStyle: "medium",
  timeStyle: "short",
});
const number = new Intl.NumberFormat("fa-IR", { useGrouping: false });

export function CaseHistory(access: CaseAccess) {
  const [expanded, setExpanded] = useState(false);
  const contentId = useId();
  if (access.sessionSignal.aborted) return null;
  return (
    <div dir="rtl" className="mt-3 min-w-0 border-y border-emerald-900/15">
      <button
        type="button"
        aria-expanded={expanded}
        aria-controls={contentId}
        onClick={() => setExpanded(!expanded)}
        className="group flex min-h-12 w-full cursor-pointer items-center gap-2 px-1 py-3 text-start font-bold text-emerald-900 hover:text-emerald-700 focus-visible:outline-2 focus-visible:outline-emerald-800"
      >
        <svg
          aria-hidden="true"
          className="size-5 shrink-0"
          viewBox="0 0 24 24"
          fill="none"
          stroke="currentColor"
          strokeWidth="1.8"
          strokeLinecap="round"
          strokeLinejoin="round"
        >
          <path d="M3 4v5h5M3.5 9a9 9 0 1 1 0 6M12 7v5l3 2" />
        </svg>
        تاریخچهٔ عملیات
        <svg
          aria-hidden="true"
          className="ms-auto size-5 shrink-0 motion-safe:transition-transform group-aria-expanded:rotate-180"
          viewBox="0 0 20 20"
          fill="none"
          stroke="currentColor"
          strokeWidth="1.8"
          strokeLinecap="round"
          strokeLinejoin="round"
        >
          <path d="m5 8 5 5 5-5" />
        </svg>
      </button>
      <div
        id={contentId}
        hidden={!expanded}
        className="px-1 pb-4 text-sm leading-6"
      >
        {expanded && <EventList {...access} />}
      </div>
    </div>
  );
}

function EventList({
  accountId,
  caseId,
  token,
  sessionSignal,
  onReauthenticate,
}: CaseAccess) {
  const path = apiPaths.events(caseId);
  const history = useQuery({
    queryKey: [accountId, path],
    gcTime: 0,
    networkMode: "always",
    queryFn: async ({ signal }) => {
      const combined = AbortSignal.any([signal, sessionSignal]);
      try {
        const rows = await apiJson<CaseEvent[]>(path, {
          token,
          signal: combined,
        });
        combined.throwIfAborted();
        if (
          rows.some(
            (row) =>
              row.case_id !== caseId ||
              Number.isNaN(Date.parse(row.occurred_at)),
          )
        )
          throw new Error("Invalid case event");
        return rows;
      } catch (error) {
        combined.throwIfAborted();
        if (error instanceof ApiError) {
          if (error.status === 401) onReauthenticate();
          if (error.status === 403 || error.status === 404) return null;
        }
        throw error;
      }
    },
  });

  if (history.isPending) return <p role="status">در حال دریافت تاریخچه…</p>;
  if (history.isError || !history.data)
    return (
      <div className="flex flex-wrap items-center justify-between gap-2">
        <p role="alert" className="text-red-900">
          {history.isError
            ? "دریافت تاریخچه انجام نشد."
            : "تاریخچهٔ این پرونده در دسترس نیست."}
        </p>
        <button
          type="button"
          className="min-h-11 cursor-pointer px-2 font-bold text-emerald-800 underline underline-offset-4 disabled:opacity-60"
          disabled={history.isFetching}
          onClick={() => void history.refetch()}
        >
          تلاش دوباره
        </button>
      </div>
    );
  if (!history.data.length)
    return (
      <p role="status" className="text-slate-600">
        هنوز عملیاتی ثبت نشده است.
      </p>
    );
  return (
    <ol aria-label="رویدادهای پرونده" className="pt-1">
      {history.data.map((event) => (
        <li
          key={event.id}
          className="relative ps-6 pb-5 wrap-anywhere last:pb-0 not-last:before:absolute not-last:before:inset-s-[9px] not-last:before:top-3 not-last:before:-bottom-3 not-last:before:w-px not-last:before:bg-emerald-900/20"
        >
          <span
            aria-hidden="true"
            className="absolute inset-s-[5px] top-[7px] size-[9px] rounded-full bg-emerald-700 ring-4 ring-white"
          />
          <div className="flex flex-wrap justify-between gap-x-2 max-[380px]:flex-col min-[380px]:items-baseline">
            <strong>{titles[event.kind]}</strong>
            <time
              className="text-xs text-slate-600 tabular-nums"
              dateTime={event.occurred_at}
            >
              {dateTime.format(new Date(event.occurred_at))}
            </time>
          </div>
          <p className="text-slate-700">
            {event.new_operator && event.new_operator.id !== event.actor.id ? (
              <>
                از <bdi>{event.actor.display_name}</bdi> به{" "}
                <bdi>{event.new_operator.display_name}</bdi>
              </>
            ) : (
              <>
                {event.actor.role === "passenger" ? "مسافر" : "کارشناس"}{" "}
                <bdi>{event.actor.display_name}</bdi>
              </>
            )}
            {event.reservation_id !== null && (
              <span className="text-slate-600">
                {" "}
                · رزرو شمارهٔ {number.format(event.reservation_id)}
              </span>
            )}
          </p>
          {event.reason && (
            <p className="mt-1 whitespace-pre-wrap">
              <span className="me-2 text-xs font-bold text-amber-900">
                دلیل داخلی
              </span>
              <bdi>{event.reason}</bdi>
            </p>
          )}
        </li>
      ))}
    </ol>
  );
}
