import { type ReactNode, useId, useState } from "react";
import { useCloseCase, type CaseAccess } from "./useCloseCase";

type Props = CaseAccess & {
  trackingCode: string;
  inQueue: boolean;
  unavailableNotice?: ReactNode;
};
const secondary =
  "min-h-11 cursor-pointer rounded-xl border border-slate-300 px-4 py-2 font-medium hover:bg-slate-50 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-emerald-800";
const confirm =
  "min-h-11 grow cursor-pointer rounded-xl bg-red-800 px-4 py-2 font-bold text-white hover:bg-red-900 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-red-800 disabled:cursor-not-allowed disabled:bg-slate-200 disabled:text-slate-600";

export function CloseCaseAction({
  trackingCode,
  inQueue,
  unavailableNotice,
  ...access
}: Props) {
  const { draft, edit, pending, send, receipt, error, recovery } = useCloseCase(
    access,
    inQueue,
  );
  const [expanded, setExpanded] = useState(false);
  const hintId = useId();
  const code = (
    <bdi dir="ltr" className="break-all font-bold">
      {trackingCode}
    </bdi>
  );
  if (access.sessionSignal.aborted) return null;
  if (pending || recovery?.isFetching || recovery?.isPending)
    return (
      <p role="status" className="mt-3 text-sm leading-7">
        {pending ? "در حال بستن پرونده" : "در حال بررسی وضعیت پرونده"} {code}…
      </p>
    );
  if (receipt || recovery?.data === "closed")
    return (
      <p
        role="status"
        className="mt-3 rounded-xl bg-emerald-50 p-3 leading-7 text-emerald-950"
      >
        {code} ·{" "}
        {receipt
          ? "پرونده بدون تحویل بسته شد."
          : "طبق آخرین وضعیت سرور، پرونده بسته است."}
        {receipt?.cancelled_reservation_id && " رزرو لغو شد."}
      </p>
    );
  if (recovery?.isError)
    return (
      <div
        role="alert"
        className="mt-3 grid gap-2 rounded-xl bg-amber-50 p-3 text-sm leading-7 text-amber-950"
      >
        <p>وضعیت پروندهٔ {code} مشخص نیست. پس از اتصال دوباره بررسی کنید.</p>
        <button
          type="button"
          className={secondary}
          onClick={() => void recovery.refetch()}
        >
          بررسی دوبارهٔ وضعیت
        </button>
      </div>
    );
  if (
    recovery?.data === "unavailable" ||
    error === 403 ||
    error === 404 ||
    error === 409
  )
    return (
      <p
        role="alert"
        className="mt-3 rounded-xl bg-red-50 p-3 leading-7 text-red-900"
      >
        {code} ·{" "}
        {error === 409
          ? "درخواست بستن پرونده رد شد. وضعیت فعلی پرونده را بررسی کنید."
          : "این پرونده دیگر در دسترس شما نیست."}
      </p>
    );
  // Either the conversation or the queue may refresh first after a closure.
  // Show the generic access warning only when there is no specific outcome.
  if (unavailableNotice) return unavailableNotice;
  if (!inQueue) return null;
  if (!expanded && !recovery && error !== 422)
    return (
      <button
        type="button"
        className={secondary + " mt-3 w-full text-red-800 hover:bg-red-50"}
        onClick={() => setExpanded(true)}
      >
        بستن پرونده بدون تحویل
      </button>
    );
  return (
    <form
      className="mt-4 grid min-w-0 gap-3"
      onSubmit={(event) => {
        event.preventDefault();
        send();
      }}
    >
      <h3 className="font-bold">بستن پرونده بدون تحویل</h3>
      <p id={hintId} className="text-sm leading-6 text-slate-700">
        اگر پرونده رزرو فعال داشته باشد، رزرو لغو و وسیله آزاد می‌شود. مسافر
        دلیل شما را نمی‌بیند.
      </p>
      <label className="min-w-0 text-sm font-bold">
        دلیل داخلی بستن پرونده
        <textarea
          dir="auto"
          autoFocus={!recovery}
          required
          autoComplete="off"
          rows={3}
          aria-describedby={hintId}
          aria-invalid={error === 422}
          className="mt-2 block w-full resize-y rounded-xl border border-slate-300 p-3 text-base font-normal outline-emerald-700 read-only:bg-slate-50"
          value={draft?.text ?? ""}
          readOnly={!!recovery}
          onChange={(event) => edit(event.target.value)}
        />
      </label>
      {error === 422 && (
        <p role="alert" className="text-sm text-red-900">
          دلیل بستن پرونده را بررسی و اصلاح کنید.
        </p>
      )}
      {recovery && (
        <p role="alert" className="text-sm leading-6 text-amber-950">
          پاسخ نرسید و پرونده هنوز باز است. با تلاش دوباره، همان درخواست را
          می‌فرستید.
        </p>
      )}
      <div className="flex flex-wrap gap-2">
        <button
          type="submit"
          className={confirm}
          disabled={!draft?.text.trim() || error === 422}
        >
          {recovery ? "تلاش دوباره" : "تأیید بستن پرونده"}
        </button>
        {!recovery && (
          <button
            type="button"
            className={secondary}
            onClick={() => {
              edit("");
              setExpanded(false);
            }}
          >
            انصراف
          </button>
        )}
      </div>
    </form>
  );
}
