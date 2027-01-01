import { useState, type FormEvent } from "react";
import { ApiError } from "../../api/client";
import { ItemDetailPanel } from "./ItemDetailPanel";
import { ItemResults } from "./ItemResults";
import { itemKindLabels, useVehicles, type ItemKind } from "./useDriverReports";
import {
  emptyItemFilters,
  itemStatusLabels,
  useItems,
  type ItemFilters,
  type ItemStatus,
} from "./useItems";

type Props = {
  selectedItemId: number | null;
  onSelectItem: (id: number | null) => void;
  accountId: number;
  token: string;
  sessionSignal: AbortSignal;
  onReauthenticate: () => void;
};

const kindOptions = Object.entries(itemKindLabels) as [ItemKind, string][];
const statusOptions = Object.entries(itemStatusLabels) as [
  ItemStatus,
  string,
][];
const fieldClass = "rounded-xl border border-slate-300 bg-white px-3 py-2";

export function ItemSearch(props: Props) {
  // Reset filters and drop the previous account's results on account change.
  return <Search key={props.accountId} {...props} />;
}

function Search({
  accountId,
  token,
  sessionSignal,
  onReauthenticate,
  selectedItemId,
  onSelectItem,
}: Props) {
  const [draft, setDraft] = useState<ItemFilters>(emptyItemFilters);
  const [applied, setApplied] = useState<ItemFilters>(emptyItemFilters);
  const vehicles = useVehicles(accountId, token, sessionSignal);
  const items = useItems(accountId, token, sessionSignal, applied);
  const vehiclesDenied =
    vehicles.error instanceof ApiError &&
    (vehicles.error.status === 401 || vehicles.error.status === 403);

  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setApplied({ ...draft, trackingCode: draft.trackingCode.trim() });
  }

  function clear() {
    setDraft(emptyItemFilters);
    setApplied(emptyItemFilters);
  }

  if (selectedItemId !== null) {
    return (
      <ItemDetailPanel
        key={selectedItemId}
        accountId={accountId}
        token={token}
        sessionSignal={sessionSignal}
        itemId={selectedItemId}
        onSelectItem={onSelectItem}
        onBack={() => onSelectItem(null)}
        onReauthenticate={onReauthenticate}
      />
    );
  }

  return (
    <section aria-label="وسایل پیداشده" className="mt-6 space-y-4">
      <h2 className="text-lg font-bold">جست‌وجوی وسایل پیداشده</h2>
      <form className="grid gap-3 text-sm" onSubmit={submit}>
        <label className="grid gap-1">
          <span>کد گزارش</span>
          <input
            type="search"
            dir="ltr"
            value={draft.trackingCode}
            onChange={(event) =>
              setDraft({ ...draft, trackingCode: event.target.value })
            }
            className={fieldClass}
          />
        </label>
        <label className="grid gap-1">
          <span>خودرو</span>
          <select
            value={draft.vehicleId}
            onChange={(event) =>
              setDraft({ ...draft, vehicleId: event.target.value })
            }
            className={fieldClass}
          >
            <option value="">همهٔ خودروها</option>
            {vehicles.data?.map((vehicle) => (
              <option key={vehicle.id} value={vehicle.id}>
                {vehicle.model}، {vehicle.color} ({vehicle.plate})
              </option>
            ))}
          </select>
          {vehicles.isPending && (
            <span className="text-xs text-slate-500">
              در حال دریافت فهرست خودروها…
            </span>
          )}
          {vehicles.isError && (
            <span role="alert" className="text-xs text-red-800">
              {vehiclesDenied
                ? "برای دریافت فهرست خودروها دوباره با حساب کارشناس وارد شوید."
                : "دریافت فهرست خودروها انجام نشد."}
              <button
                type="button"
                className="mx-2 underline"
                onClick={
                  vehiclesDenied
                    ? onReauthenticate
                    : () => void vehicles.refetch()
                }
              >
                {vehiclesDenied ? "ورود دوباره" : "تلاش دوباره"}
              </button>
            </span>
          )}
        </label>
        <label className="grid gap-1">
          <span>نوع وسیله</span>
          <select
            value={draft.kind}
            onChange={(event) =>
              setDraft({ ...draft, kind: event.target.value as ItemKind | "" })
            }
            className={fieldClass}
          >
            <option value="">همهٔ وسایل</option>
            {kindOptions.map(([value, label]) => (
              <option key={value} value={value}>
                {label}
              </option>
            ))}
          </select>
        </label>
        <label className="grid gap-1">
          <span>وضعیت</span>
          <select
            value={draft.status}
            onChange={(event) =>
              setDraft({
                ...draft,
                status: event.target.value as ItemStatus | "",
              })
            }
            className={fieldClass}
          >
            <option value="">همهٔ وضعیت‌ها</option>
            {statusOptions.map(([value, label]) => (
              <option key={value} value={value}>
                {label}
              </option>
            ))}
          </select>
        </label>
        <div className="flex gap-2">
          <button
            type="submit"
            className="grow cursor-pointer rounded-xl bg-emerald-800 px-5 py-2 font-bold text-white hover:bg-emerald-900"
          >
            جست‌وجو
          </button>
          <button
            type="button"
            onClick={clear}
            className="cursor-pointer px-3 text-emerald-800 underline"
          >
            پاک کردن فیلترها
          </button>
        </div>
      </form>
      <ItemResults
        items={items}
        onSelectItem={onSelectItem}
        onReauthenticate={onReauthenticate}
      />
    </section>
  );
}
