import { useState, type FormEvent } from "react";
import { ApiError } from "../../api/client";
import {
  itemKindLabels,
  useCreateDriverReport,
  useVehicles,
  type ItemKind,
} from "./useDriverReports";

type Props = {
  accountId: number;
  token: string;
  sessionSignal: AbortSignal;
  onReauthenticate: () => void;
};

const kindOptions = Object.entries(itemKindLabels) as [ItemKind, string][];

export function DriverReportForm({
  accountId,
  token,
  sessionSignal,
  onReauthenticate,
}: Props) {
  const vehicles = useVehicles(accountId, token, sessionSignal);
  const createReport = useCreateDriverReport(accountId, token, sessionSignal);

  const [vehicleId, setVehicleId] = useState("");
  const [kind, setKind] = useState<ItemKind>("earbud_case");
  const [description, setDescription] = useState("");
  const [foundLocation, setFoundLocation] = useState("");
  const [foundAt, setFoundAt] = useState("");
  const [privateMark, setPrivateMark] = useState("");
  const [formError, setFormError] = useState<string | null>(null);
  const [createdCode, setCreatedCode] = useState<string | null>(null);

  if (vehicles.isPending) {
    return (
      <p role="status" className="mt-6">
        در حال دریافت خودروها…
      </p>
    );
  }
  if (vehicles.isError) {
    const denied =
      vehicles.error instanceof ApiError &&
      [401, 403].includes(vehicles.error.status);
    return (
      <div className="mt-6">
        <p role="alert">
          {denied
            ? "برای ثبت گزارش راننده دوباره با حساب کارشناس وارد شوید."
            : "دریافت فهرست خودروها انجام نشد."}
        </p>
        <button
          type="button"
          className="mt-3 rounded-xl bg-emerald-800 px-5 py-3 text-white"
          onClick={denied ? onReauthenticate : () => void vehicles.refetch()}
        >
          {denied ? "ورود دوباره" : "تلاش دوباره"}
        </button>
      </div>
    );
  }
  if (!vehicles.data.length) {
    return (
      <p role="status" className="mt-6">
        هنوز خودرویی ثبت نشده است.
      </p>
    );
  }

  function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setFormError(null);
    setCreatedCode(null);

    const parsedVehicleId = Number(vehicleId);
    if (!Number.isInteger(parsedVehicleId) || parsedVehicleId <= 0) {
      setFormError("لطفاً خودرو را انتخاب کنید.");
      return;
    }
    const trimmedDescription = description.trim();
    if (!trimmedDescription) {
      setFormError("شرح وسیله نمی‌تواند خالی باشد.");
      return;
    }
    const trimmedLocation = foundLocation.trim();
    if (!trimmedLocation) {
      setFormError("محل پیدا شدن نمی‌تواند خالی باشد.");
      return;
    }
    const parsedDate = new Date(foundAt);
    if (!foundAt || Number.isNaN(parsedDate.getTime())) {
      setFormError("زمان پیدا شدن معتبر نیست.");
      return;
    }
    const trimmedMark = privateMark.trim();
    if (!trimmedMark) {
      setFormError("نشانهٔ خصوصی راننده الزامی است.");
      return;
    }

    createReport.mutate(
      {
        vehicle_id: parsedVehicleId,
        kind,
        description: trimmedDescription,
        found_location: trimmedLocation,
        found_at: parsedDate.toISOString(),
        private_mark: trimmedMark,
      },
      {
        onSuccess: (report) => {
          setCreatedCode(report.tracking_code);
          setDescription("");
          setFoundLocation("");
          setFoundAt("");
          setPrivateMark("");
        },
        onError: (error) => {
          if (error instanceof ApiError && [401, 403].includes(error.status)) {
            onReauthenticate();
            return;
          }
          if (error instanceof ApiError && error.status === 404) {
            setFormError("خودروی انتخاب‌شده پیدا نشد.");
            return;
          }
          if (error instanceof ApiError && error.status === 422) {
            setFormError("اطلاعات گزارش معتبر نیست. همهٔ فیلدها را بررسی کنید.");
            return;
          }
          setFormError("ثبت گزارش انجام نشد. دوباره تلاش کنید.");
        },
      },
    );
  }

  return (
    <form className="mt-6 grid gap-4" onSubmit={handleSubmit} noValidate>
      <div>
        <h2 className="text-lg font-bold">ثبت گزارش راننده</h2>
        <p className="mt-1 text-sm leading-7 text-slate-600">
          برای هر تماس راننده یک گزارش مستقل ثبت کنید. نشانهٔ خصوصی به مسافر یا
          مدل نمایش داده نمی‌شود.
        </p>
      </div>

      {createdCode && (
        <p
          role="status"
          className="rounded-xl border border-emerald-200 bg-emerald-50 p-3 text-sm text-emerald-950"
        >
          گزارش با کد پیگیری <bdi className="font-bold">{createdCode}</bdi> ثبت
          شد.
        </p>
      )}

      {formError && (
        <p
          role="alert"
          className="rounded-xl border border-rose-200 bg-rose-50 p-3 text-sm text-rose-900"
        >
          {formError}
        </p>
      )}

      <label className="grid gap-1 text-sm font-medium">
        <span>خودرو</span>
        <select
          value={vehicleId}
          onChange={(event) => setVehicleId(event.target.value)}
          className="rounded-xl border border-slate-300 bg-white px-3 py-2"
        >
          <option value="">انتخاب خودرو…</option>
          {vehicles.data.map((vehicle) => (
            <option key={vehicle.id} value={vehicle.id}>
              {vehicle.model}، {vehicle.color} ({vehicle.plate})
            </option>
          ))}
        </select>
      </label>

      <label className="grid gap-1 text-sm font-medium">
        <span>نوع وسیله</span>
        <select
          value={kind}
          onChange={(event) => setKind(event.target.value as ItemKind)}
          className="rounded-xl border border-slate-300 bg-white px-3 py-2"
        >
          {kindOptions.map(([value, label]) => (
            <option key={value} value={value}>
              {label}
            </option>
          ))}
        </select>
      </label>

      <label className="grid gap-1 text-sm font-medium">
        <span>شرح وسیله</span>
        <textarea
          rows={2}
          value={description}
          onChange={(event) => setDescription(event.target.value)}
          className="rounded-xl border border-slate-300 px-3 py-2"
        />
      </label>

      <label className="grid gap-1 text-sm font-medium">
        <span>محل پیدا شدن</span>
        <input
          type="text"
          value={foundLocation}
          onChange={(event) => setFoundLocation(event.target.value)}
          className="rounded-xl border border-slate-300 px-3 py-2"
        />
      </label>

      <label className="grid gap-1 text-sm font-medium">
        <span>زمان پیدا شدن</span>
        <input
          type="datetime-local"
          value={foundAt}
          onChange={(event) => setFoundAt(event.target.value)}
          className="rounded-xl border border-slate-300 px-3 py-2"
        />
      </label>

      <label className="grid gap-1 text-sm font-medium">
        <span>نشانهٔ خصوصی راننده (محرمانه)</span>
        <textarea
          rows={2}
          value={privateMark}
          onChange={(event) => setPrivateMark(event.target.value)}
          className="rounded-xl border border-slate-300 px-3 py-2"
        />
      </label>

      <button
        type="submit"
        disabled={createReport.isPending}
        className="cursor-pointer rounded-xl bg-emerald-800 px-5 py-3 font-bold text-white hover:bg-emerald-900 disabled:opacity-60"
      >
        {createReport.isPending ? "در حال ثبت گزارش…" : "ثبت گزارش راننده"}
      </button>
    </form>
  );
}
