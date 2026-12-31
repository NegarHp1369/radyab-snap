import type { UseQueryResult } from "@tanstack/react-query";
import { ApiError } from "../../api/client";
import { itemKindLabels } from "./useDriverReports";
import { itemStatusLabels, type ItemSummary } from "./useItems";

type Props = {
  items: UseQueryResult<ItemSummary[]>;
  onSelectItem: (itemId: number) => void;
  onReauthenticate: () => void;
};

export function ItemResults({ items, onSelectItem, onReauthenticate }: Props) {
  const status = items.error instanceof ApiError ? items.error.status : null;
  const denied = status === 401 || status === 403;

  if (items.isPending) {
    return <p role="status">در حال جست‌وجوی وسایل…</p>;
  }
  if (status === 422) {
    return (
      <p role="alert" className="rounded-xl bg-red-50 p-4 text-red-900">
        فیلترهای جست‌وجو معتبر نیستند. آن‌ها را اصلاح یا پاک کنید.
      </p>
    );
  }
  if (items.isError) {
    return (
      <div role="alert" className="rounded-xl bg-red-50 p-4 text-red-900">
        {denied
          ? "برای جست‌وجوی وسایل دوباره با حساب کارشناس وارد شوید."
          : "جست‌وجوی وسایل انجام نشد."}
        <button
          type="button"
          className="mx-2 underline"
          onClick={denied ? onReauthenticate : () => void items.refetch()}
        >
          {denied ? "ورود دوباره" : "تلاش دوباره"}
        </button>
      </div>
    );
  }
  if (items.data.length === 0) {
    return <p role="status">وسیله‌ای با این فیلترها پیدا نشد.</p>;
  }
  return (
    <ul className="space-y-3" aria-label="نتایج جست‌وجو">
      {items.data.map((item) => (
        <li
          key={item.id}
          className="rounded-xl border border-slate-200 p-4 text-sm"
        >
          <p className="flex flex-wrap justify-between gap-2 font-bold">
            <span>
              {Array.from(
                new Set(
                  item.reports.map((report) => itemKindLabels[report.kind]),
                ),
              ).join("، ") || itemKindLabels.other}
            </span>
            <span>{itemStatusLabels[item.status]}</span>
          </p>
          {item.item_ids.length > 1 && (
            <p className="mt-1 text-emerald-800">
              {item.reports.length} گزارش ادغام‌شده در یک وسیله
            </p>
          )}
          <ul className="mt-2 space-y-1 text-slate-700">
            {item.reports.map((report) => (
              <li key={report.id}>
                <bdi dir="ltr" className="font-bold">
                  {report.tracking_code}
                </bdi>
                {" · "}
                {report.vehicle.model}، {report.vehicle.color} (
                <bdi dir="ltr">{report.vehicle.plate}</bdi>){" · "}
                {report.found_location}
              </li>
            ))}
          </ul>
          <button
            type="button"
            onClick={() => onSelectItem(item.id)}
            className="mt-3 cursor-pointer text-sm font-medium text-emerald-800 underline"
          >
            مشاهدهٔ جزئیات
          </button>
        </li>
      ))}
    </ul>
  );
}
