import { useState } from "react";
import { OpenReport } from "../chat/OpenReport";
import { ApiError } from "../../api/client";
import { useTrips } from "./useTrips";

const dateTime = new Intl.DateTimeFormat("fa-IR", {
  dateStyle: "medium",
  timeStyle: "short",
});

type Props = {
  onOpen: (id: number) => void;
  accountId: number;
  token: string;
  sessionSignal: AbortSignal;
  onReauthenticate: () => void;
};

export function TripList({
  onOpen,
  accountId,
  token,
  sessionSignal,
  onReauthenticate,
}: Props) {
  const [tripId, selectTrip] = useState<number>();
  const trips = useTrips(accountId, token, sessionSignal);

  if (trips.isPending) {
    return (
      <p role="status" className="mt-6">
        در حال دریافت سفرها…
      </p>
    );
  }
  if (trips.isError) {
    const denied =
      trips.error instanceof ApiError &&
      [401, 403].includes(trips.error.status);
    return (
      <div className="mt-6">
        <p role="alert">
          {denied
            ? "برای مشاهدهٔ سفرها دوباره با حساب مسافر وارد شوید."
            : "دریافت سفرها انجام نشد."}
        </p>
        <button
          type="button"
          className="mt-3 rounded-xl bg-emerald-800 px-5 py-3 text-white"
          onClick={denied ? onReauthenticate : () => void trips.refetch()}
        >
          {denied ? "ورود دوباره" : "تلاش دوباره"}
        </button>
      </div>
    );
  }
  if (!trips.data.length) {
    return (
      <p role="status" className="mt-6">
        هنوز سفری برای شما ثبت نشده است.
      </p>
    );
  }

  return (
    <>
      <fieldset className="mt-6 min-w-0">
        <legend className="text-lg font-bold">سفرهای من</legend>
        <p className="mb-4 mt-1 text-sm leading-7 text-slate-600">
          سفری را که وسیله‌تان در آن جا مانده انتخاب کنید.
        </p>
        <div className="grid gap-3">
          {trips.data.map((trip) => (
            <label
              key={trip.id}
              className="flex cursor-pointer items-start gap-3 rounded-2xl border border-slate-200 p-4 hover:border-emerald-500 has-checked:border-emerald-700 has-checked:bg-emerald-50 focus-within:ring-2 focus-within:ring-emerald-700"
            >
              <input
                type="radio"
                name="trip_id"
                value={trip.id}
                checked={trip.id === tripId}
                onChange={() => selectTrip(trip.id)}
                className="mt-1 size-4 shrink-0 accent-emerald-800"
              />
              <span className="min-w-0 grow wrap-anywhere">
                <span className="block font-bold">
                  {trip.origin} تا {trip.destination}
                </span>
                <time
                  className="mt-1 block text-sm text-slate-600"
                  dateTime={trip.ended_at}
                >
                  پایان سفر، {dateTime.format(new Date(trip.ended_at))}
                </time>
                <span className="mt-3 flex flex-wrap items-center justify-between gap-2 border-t border-emerald-950/10 pt-3 text-sm">
                  <span>
                    {trip.vehicle.model}، {trip.vehicle.color}
                  </span>
                  <bdi className="rounded-md border border-slate-300 bg-white px-2 py-0.5 text-slate-800">
                    {trip.vehicle.plate}
                  </bdi>
                </span>
              </span>
            </label>
          ))}
        </div>
      </fieldset>
      {tripId && trips.data.some((trip) => trip.id === tripId) && (
        <OpenReport
          onOpen={onOpen}
          key={tripId}
          tripId={tripId}
          accountId={accountId}
          token={token}
          sessionSignal={sessionSignal}
          onReauthenticate={onReauthenticate}
        />
      )}
    </>
  );
}
