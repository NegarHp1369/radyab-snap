import { ApiError } from "../../api/client";
import { ReservationPanel } from "../reservations/ReservationPanel";
import { itemKindLabels } from "./useDriverReports";
import { itemStatusLabels, useItem } from "./useItems";

const dateTime = new Intl.DateTimeFormat("fa-IR", {
  dateStyle: "medium",
  timeStyle: "short",
});

type Props = {
  accountId: number;
  token: string;
  sessionSignal: AbortSignal;
  itemId: number;
  onBack: () => void;
  onReauthenticate: () => void;
};

export function ItemDetailPanel({
  accountId,
  token,
  sessionSignal,
  itemId,
  onBack,
  onReauthenticate,
}: Props) {
  const detail = useItem(accountId, token, sessionSignal, itemId);
  const status = detail.error instanceof ApiError ? detail.error.status : null;
  const denied = status === 401 || status === 403;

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
              </li>
            ))}
          </ul>
        </div>
      )}
      {detail.data && !denied && status !== 404 && (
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
