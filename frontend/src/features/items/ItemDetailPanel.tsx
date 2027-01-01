import { useState } from "react";
import { ApiError } from "../../api/client";
import { ActiveReservationPanel } from "../reservations/ActiveReservationPanel";
import { ReservationPanel } from "../reservations/ReservationPanel";
import { itemKindLabels } from "./useDriverReports";
import { DriverReportEditor } from "./DriverReportEditor";
import { ItemMergePanel } from "./ItemMergePanel";
import { itemStatusLabels, useItem, useItemMatches } from "./useItems";

const dateTime = new Intl.DateTimeFormat("fa-IR", {
  dateStyle: "medium",
  timeStyle: "short",
});

type Props = {
  accountId: number;
  token: string;
  sessionSignal: AbortSignal;
  itemId: number;
  onSelectItem?: (id: number) => void;
  onBack: () => void;
  onReauthenticate: () => void;
};

export function ItemDetailPanel({
  accountId,
  token,
  sessionSignal,
  itemId,
  onSelectItem,
  onBack,
  onReauthenticate,
}: Props) {
  const [editingReportId, setEditingReportId] = useState<number | null>(null);
  const detail = useItem(accountId, token, sessionSignal, itemId);
  const status = detail.error instanceof ApiError ? detail.error.status : null;
  const denied = status === 401 || status === 403;
  const active =
    detail.data?.status === "reserved" && detail.data.id === itemId
      ? detail.data.active_reservation
      : null;

  return (
    <section aria-label="جزئیات وسیله" className="mt-6 space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h2 className="text-lg font-bold">جزئیات وسیله</h2>
        <button
          type="button"
          onClick={onBack}
          className="cursor-pointer rounded-xl border border-slate-300 px-4 py-2 text-sm font-medium text-slate-700 hover:bg-slate-50"
        >
          بازگشت به نتایج
        </button>
      </div>

      {detail.isPending ? (
        <p role="status">در حال دریافت جزئیات وسیله…</p>
      ) : status === 404 ? (
        <p role="alert" className="rounded-xl bg-red-50 p-4 text-red-900">
          این وسیله پیدا نشد.
        </p>
      ) : !detail.data || denied ? (
        <div role="alert" className="rounded-xl bg-red-50 p-4 text-red-900">
          {denied
            ? "برای مشاهدهٔ جزئیات وسیله دوباره با حساب کارشناس وارد شوید."
            : "دریافت جزئیات وسیله انجام نشد."}
          <button
            type="button"
            className="mx-2 underline"
            onClick={denied ? onReauthenticate : () => void detail.refetch()}
          >
            {denied ? "ورود دوباره" : "تلاش دوباره"}
          </button>
        </div>
      ) : (
        <div className="space-y-4 rounded-xl border border-slate-200 p-4 text-sm">
          {detail.isRefetchError ? (
            <p role="alert" className="text-red-900">
              وضعیت تازهٔ وسیله دریافت نشد.
              <button
                className="mx-2 underline"
                type="button"
                onClick={() => void detail.refetch()}
              >
                به‌روزرسانی وضعیت
              </button>
            </p>
          ) : (
            <p className="flex flex-wrap items-center justify-between gap-2 font-bold">
              <span>
                وضعیت مرجع: <span>{itemStatusLabels[detail.data.status]}</span>
              </span>
              {detail.data.item_ids.length > 1 && (
                <span className="text-emerald-800">
                  {detail.data.reports.length} گزارش ادغام‌شده در یک وسیله
                </span>
              )}
            </p>
          )}

          <ActiveReservationPanel
            key={`${accountId}:${itemId}`}
            accountId={accountId}
            itemId={itemId}
            active={detail.isSuccess ? active : null}
            status={detail.isSuccess ? detail.data.status : null}
            token={token}
            sessionSignal={sessionSignal}
            onReauthenticate={onReauthenticate}
          />
          <ul className="space-y-3" aria-label="سابقهٔ گزارش‌ها">
            {detail.data.reports.map((report) => (
              <li
                key={report.id}
                className="space-y-2 rounded-xl border border-slate-200 bg-slate-50 p-3"
              >
                <div className="flex flex-wrap items-center justify-between gap-2 font-bold">
                  <bdi dir="ltr">{report.tracking_code}</bdi>
                  <span>{itemKindLabels[report.kind]}</span>
                </div>
                <p className="text-slate-700">
                  خودرو: {report.vehicle.model}، {report.vehicle.color} (
                  <bdi dir="ltr">{report.vehicle.plate}</bdi>)
                </p>
                <p className="text-slate-700">محل: {report.found_location}</p>
                <p className="text-slate-700">
                  زمان پیدایش:{" "}
                  <time dateTime={report.found_at}>
                    {dateTime.format(new Date(report.found_at))}
                  </time>
                </p>
                <p className="text-slate-800">شرح: {report.description}</p>
                <p className="rounded-lg bg-amber-50 p-2 text-amber-950">
                  <span className="font-bold">نشانهٔ خصوصی راننده: </span>
                  {report.private_mark}
                </p>
                <button
                  type="button"
                  className="rounded-lg border border-emerald-700 px-3 py-2 text-emerald-900"
                  onClick={() =>
                    setEditingReportId(
                      editingReportId === report.id ? null : report.id,
                    )
                  }
                >
                  {editingReportId === report.id
                    ? "بستن ویرایش"
                    : "اصلاح مشخصات گزارش"}
                </button>
                {editingReportId === report.id && (
                  <DriverReportEditor
                    accountId={accountId}
                    token={token}
                    sessionSignal={sessionSignal}
                    report={report}
                    onReauthenticate={onReauthenticate}
                  />
                )}
              </li>
            ))}
          </ul>
          {detail.data && onSelectItem && (
            <ItemMergePanel
              accountId={accountId}
              token={token}
              sessionSignal={sessionSignal}
              item={detail.data}
              itemId={itemId}
              onSelectItem={onSelectItem}
              onReauthenticate={onReauthenticate}
            />
          )}
          <MatchingCases
            accountId={accountId}
            token={token}
            sessionSignal={sessionSignal}
            itemId={detail.data.id}
            onReauthenticate={onReauthenticate}
          />
        </div>
      )}
      {detail.data && !active && !denied && status !== 404 && (
        <ReservationPanel
          key={`${accountId}:${itemId}`}
          accountId={accountId}
          itemId={itemId}
          available={detail.isSuccess && detail.data.status === "available"}
          merged={detail.data.id !== itemId}
          token={token}
          sessionSignal={sessionSignal}
          onReauthenticate={onReauthenticate}
        />
      )}
    </section>
  );
}

function MatchingCases({
  accountId,
  token,
  sessionSignal,
  itemId,
  onReauthenticate,
}: Omit<Props, "onBack">) {
  const matches = useItemMatches(accountId, token, sessionSignal, itemId);
  const status =
    matches.error instanceof ApiError ? matches.error.status : null;
  const denied = status === 401 || status === 403;

  return (
    <section className="space-y-3 border-t border-slate-200 pt-4">
      <h3 className="text-base font-bold">پرونده‌های مشابه</h3>
      {matches.isPending ? (
        <p role="status">در حال بررسی پرونده‌ها…</p>
      ) : matches.isError ? (
        <div role="alert" className="rounded-xl bg-red-50 p-3 text-red-900">
          {denied
            ? "برای دیدن پیشنهادها دوباره با حساب کارشناس وارد شوید."
            : "دریافت پرونده‌های مشابه انجام نشد."}
          <button
            type="button"
            className="mx-2 underline"
            onClick={denied ? onReauthenticate : () => void matches.refetch()}
          >
            {denied ? "ورود دوباره" : "تلاش دوباره"}
          </button>
        </div>
      ) : matches.data.length === 0 ? (
        <p role="status">پروندهٔ مشابهی پیدا نشد.</p>
      ) : (
        <>
          <p className="text-slate-600">
            شباهت به‌تنهایی برای ادغام گزارش‌ها کافی نیست.
          </p>
          <ul aria-label="پرونده‌های مشابه" className="space-y-3">
            {matches.data.map((match) => (
              <li
                key={match.case_id}
                className="space-y-2 rounded-xl border border-emerald-200 p-3 leading-6"
              >
                <div className="flex flex-wrap justify-between gap-2 font-bold">
                  <bdi dir="ltr">{match.tracking_code}</bdi>
                  <span>{itemKindLabels[match.kind]}</span>
                </div>
                <p>
                  خودرو: {match.vehicle.model}، {match.vehicle.color} (
                  <bdi dir="ltr">{match.vehicle.plate}</bdi>)
                </p>
                <p>
                  پایان سفر:{" "}
                  <time dateTime={match.trip_ended_at}>
                    {dateTime.format(new Date(match.trip_ended_at))}
                  </time>
                </p>
                <p className="whitespace-pre-wrap wrap-anywhere">
                  پیام اول مسافر: {match.passenger_text}
                </p>
                <p className="rounded-lg bg-emerald-50 p-2 text-emerald-950">
                  <strong>دلیل پیشنهاد: </strong>
                  {match.reason}
                  <span className="block">
                    گزارش‌های مرتبط:{" "}
                    <bdi dir="ltr">{match.report_codes.join("، ")}</bdi>
                  </span>
                </p>
              </li>
            ))}
          </ul>
        </>
      )}
    </section>
  );
}
