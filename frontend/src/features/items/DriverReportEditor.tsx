import { useState, type FormEvent } from "react";
import { ApiError } from "../../api/client";
import {
  itemKindLabels,
  useUpdateDriverReport,
  useVehicles,
  type ItemKind,
} from "./useDriverReports";
import type { ItemReportDetail } from "./useItems";

type Props = {
  accountId: number;
  token: string;
  sessionSignal: AbortSignal;
  report: ItemReportDetail;
  onReauthenticate: () => void;
};

const fieldClass = "rounded-xl border border-slate-300 bg-white px-3 py-2";
const kindOptions = Object.entries(itemKindLabels) as [ItemKind, string][];

export function DriverReportEditor({
  accountId,
  token,
  sessionSignal,
  report,
  onReauthenticate,
}: Props) {
  const vehicles = useVehicles(accountId, token, sessionSignal);
  const update = useUpdateDriverReport(accountId, token, sessionSignal);
  const [vehicleId, setVehicleId] = useState(String(report.vehicle.id));
  const [kind, setKind] = useState<ItemKind>(report.kind);
  const [description, setDescription] = useState(report.description);
  const [location, setLocation] = useState(report.found_location);
  const [foundAt, setFoundAt] = useState(
    new Date(report.found_at).toISOString().slice(0, 16),
  );
  const [error, setError] = useState<string | null>(null);

  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setError(null);
    const date = new Date(foundAt);
    if (
      !description.trim() ||
      !location.trim() ||
      Number(vehicleId) <= 0 ||
      Number.isNaN(date.getTime())
    ) {
      setError("اطلاعات گزارش معتبر نیست. همهٔ فیلدها را بررسی کنید.");
      return;
    }
    update.mutate(
      {
        reportId: report.id,
        body: {
          vehicle_id: Number(vehicleId),
          kind,
          description: description.trim(),
          found_location: location.trim(),
          found_at: date.toISOString(),
        },
      },
      {
        onError: (cause) => {
          if (cause instanceof ApiError && [401, 403].includes(cause.status)) {
            onReauthenticate();
          } else if (cause instanceof ApiError && cause.status === 404) {
            setError("گزارش یا خودروی انتخاب‌شده پیدا نشد.");
          } else {
            setError("اصلاح گزارش انجام نشد. دوباره تلاش کنید.");
          }
        },
      },
    );
  }

  return (
    <form
      className="grid gap-3 rounded-xl border border-emerald-200 p-3"
      onSubmit={submit}
    >
      <label className="grid gap-1">
        <span>خودرو</span>
        <select
          className={fieldClass}
          value={vehicleId}
          onChange={(event) => setVehicleId(event.target.value)}
        >
          {vehicles.data?.map((vehicle) => (
            <option key={vehicle.id} value={vehicle.id}>
              {vehicle.model}، {vehicle.color} ({vehicle.plate})
            </option>
          ))}
        </select>
      </label>
      <label className="grid gap-1">
        <span>نوع وسیله</span>
        <select
          className={fieldClass}
          value={kind}
          onChange={(event) => setKind(event.target.value as ItemKind)}
        >
          {kindOptions.map(([value, label]) => (
            <option key={value} value={value}>
              {label}
            </option>
          ))}
        </select>
      </label>
      <label className="grid gap-1">
        <span>شرح وسیله</span>
        <textarea
          className={fieldClass}
          value={description}
          onChange={(event) => setDescription(event.target.value)}
        />
      </label>
      <label className="grid gap-1">
        <span>محل پیدا شدن</span>
        <input
          className={fieldClass}
          value={location}
          onChange={(event) => setLocation(event.target.value)}
        />
      </label>
      <label className="grid gap-1">
        <span>زمان پیدا شدن</span>
        <input
          className={fieldClass}
          type="datetime-local"
          value={foundAt}
          onChange={(event) => setFoundAt(event.target.value)}
        />
      </label>
      <p className="text-xs text-slate-600">
        کد گزارش، سابقه و نشانهٔ خصوصی تغییر نمی‌کنند.
      </p>
      {error && (
        <p role="alert" className="text-red-800">
          {error}
        </p>
      )}
      <button
        className="rounded-xl bg-emerald-800 px-4 py-2 font-bold text-white disabled:opacity-60"
        disabled={update.isPending || vehicles.isPending}
      >
        {update.isPending ? "در حال ذخیره…" : "ذخیرهٔ اصلاحات"}
      </button>
    </form>
  );
}
