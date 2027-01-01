import { useContext, useId, useState, useSyncExternalStore } from "react";
import { ApiError } from "../../api/client";
import { createDraftStore, DraftContext } from "../accounts/drafts";
import type { ActiveReservation, ItemStatus } from "../items/useItems";
import {
  useCancelReservation,
  useDelivery,
  type Access,
} from "./useReservation";

type Props = Access & {
  active: ActiveReservation | null;
  status: ItemStatus | null;
};
type Notice = { id: number; error: boolean; text: string };

const primary =
  "min-h-11 cursor-pointer rounded-xl bg-emerald-800 px-4 py-2 font-bold text-white hover:bg-emerald-900 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-emerald-800 disabled:cursor-not-allowed disabled:bg-slate-200 disabled:text-slate-600";
const secondary =
  "min-h-11 cursor-pointer rounded-xl border border-slate-300 px-4 py-2 font-medium text-slate-800 hover:bg-slate-50 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-emerald-800 disabled:cursor-not-allowed disabled:text-slate-500";
const confirmClass =
  "min-h-11 cursor-pointer rounded-xl bg-red-800 px-4 py-2 font-bold text-white hover:bg-red-900 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-red-800 disabled:cursor-not-allowed disabled:bg-slate-200 disabled:text-slate-600";

function formatReservationId(id: number) {
  return id.toLocaleString("fa-IR", { useGrouping: false });
}

export function ActiveReservationPanel({ active, status, ...access }: Props) {
  // A fresh read can remove the form before the operator sees the result.
  const [notice, setNotice] = useState<Notice | null>(null);
  const [checking, setChecking] = useState<number | null>(null);
  if (access.sessionSignal.aborted) return null;
  function clearNotice() {
    setNotice(null);
    setChecking(null);
  }
  return (
    <>
      {checking !== null &&
        checking !== active?.reservation_id &&
        (status === "delivered" ? (
          <p
            role="status"
            className="rounded-xl bg-emerald-50 p-3 font-bold text-emerald-950"
          >
            طبق آخرین وضعیت سرور، وسیله تحویل شده است.
          </p>
        ) : (
          <p role="status" className="leading-6 text-amber-950">
            {status === null
              ? "نتیجهٔ تحویل هنوز مشخص نیست. پس از اتصال، وضعیت را به‌روز کنید."
              : "رزرو قبلی دیگر در دسترس نیست. وضعیت فعلی وسیله را بررسی کنید."}
          </p>
        ))}
      {notice &&
        (notice.error || !active || active.reservation_id === notice.id) && (
          <p
            role={notice.error ? "alert" : "status"}
            className={
              notice.error
                ? "rounded-xl bg-red-50 p-3 leading-6 text-red-900"
                : "rounded-xl bg-emerald-50 p-3 font-bold text-emerald-950"
            }
          >
            {notice.text}
          </p>
        )}
      {active && (notice?.error || active.reservation_id !== notice?.id) && (
        <ReservationActions
          key={active.reservation_id}
          {...access}
          active={active}
          checking={checking === active.reservation_id}
          clearNotice={clearNotice}
          onUncertain={() => setChecking(active.reservation_id)}
          onDelivery={(error) => {
            setChecking(null);
            const text = !error
              ? "تحویل ثبت شد و پرونده بسته شد."
              : error instanceof ApiError && error.status === 403
                ? "دیگر مسئول این پرونده نیستید. تحویل ثبت نشد."
                : "تحویل ثبت نشد. وضعیت فعلی رزرو را بررسی کنید.";
            setNotice({ id: active.reservation_id, error: !!error, text });
          }}
          onCancellation={(error) => {
            if (error instanceof ApiError && error.status === 422) return;
            const id = active.reservation_id;
            const text = !error
              ? `رزرو شمارهٔ ${formatReservationId(id)} لغو شد.`
              : error instanceof ApiError && error.status === 403
                ? "دیگر مسئول این پرونده نیستید. رزرو لغو نشد."
                : `لغو رزرو شمارهٔ ${formatReservationId(id)} انجام نشد. وضعیت فعلی وسیله را بررسی کنید.`;
            setNotice({ id, error: !!error, text });
          }}
        />
      )}
    </>
  );
}

function ReservationActions({
  active,
  checking,
  clearNotice,
  onCancellation,
  onDelivery,
  onUncertain,
  ...access
}: Access & {
  active: ActiveReservation;
  checking: boolean;
  clearNotice: () => void;
  onCancellation: (error: Error | null) => void;
  onDelivery: (error: Error | null) => void;
  onUncertain: () => void;
}) {
  const hintId = useId();
  const scope = useContext(DraftContext);
  const [localStore] = useState(createDraftStore);
  const store = scope?.store ?? localStore;
  const draftKey = [
    access.accountId,
    "cancel",
    active.case_id,
    active.reservation_id,
  ].join(":");
  const draft = useSyncExternalStore(store.subscribe, () =>
    store.read(draftKey),
  );
  const { mutation, pending, retry, send } = useCancelReservation(
    access,
    store,
    active,
    onCancellation,
  );
  const delivery = useDelivery(access, active, onDelivery, onUncertain);
  const [action, setAction] = useState<"cancel" | "deliver" | null>(
    !retry && !pending && (delivery.pending || delivery.retry)
      ? "deliver"
      : null,
  );
  // A later reassignment can restore this same reservation. Block only the rejected form.
  if (
    [mutation.error, delivery.mutation.error].some(
      (error) =>
        error instanceof ApiError && [403, 404, 409].includes(error.status),
    )
  )
    return null;
  const reason = draft?.text.trim();
  return (
    <section
      aria-label="رزرو فعال"
      className="grid min-w-0 gap-3 border-y border-slate-200 py-3"
    >
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="min-w-0 leading-6">
          <h3 className="font-bold">
            پروندهٔ{" "}
            <bdi dir="ltr" className="wrap-anywhere">
              {active.tracking_code}
            </bdi>
          </h3>
          <p className="text-slate-600">
            شمارهٔ رزرو {formatReservationId(active.reservation_id)}
          </p>
        </div>
        {!action && !retry && !pending && !delivery.pending && (
          <div className="flex flex-wrap gap-2">
            <button
              type="button"
              className={primary}
              onClick={() => {
                clearNotice();
                setAction("deliver");
              }}
            >
              ثبت تحویل
            </button>
            <button
              type="button"
              className="min-h-11 cursor-pointer rounded-xl border border-red-300 px-4 py-2 font-bold text-red-800 hover:bg-red-50 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-red-800"
              onClick={() => {
                clearNotice();
                setAction("cancel");
              }}
            >
              لغو رزرو
            </button>
          </div>
        )}
      </div>
      {delivery.pending ? (
        <p role="status">
          {checking ? "در حال بررسی وضعیت تحویل…" : "در حال ثبت تحویل…"}
        </p>
      ) : action === "deliver" ? (
        <DeliveryConfirmation
          retry={!!delivery.retry}
          onConfirm={() => {
            clearNotice();
            delivery.send(delivery.retry ?? { key: crypto.randomUUID() });
          }}
          onDismiss={() => {
            clearNotice();
            setAction(null);
          }}
        />
      ) : retry ? (
        <>
          <p role="alert" className="text-amber-950 leading-6">
            پاسخ لغو نرسید. برای بررسی نتیجه، همان درخواست را دوباره بفرستید.
          </p>
          <button
            type="button"
            className={secondary}
            onClick={() => send(retry)}
          >
            تلاش دوباره
          </button>
        </>
      ) : pending && !action ? (
        <p role="status">در حال لغو رزرو…</p>
      ) : action === "cancel" ? (
        <form
          aria-label="لغو رزرو"
          className="grid min-w-0 gap-3"
          onSubmit={(event) => {
            event.preventDefault();
            if (!draft || !reason || pending) return;
            send({ key: draft.clientId, body: { reason }, draft, draftKey });
          }}
        >
          <label className="min-w-0 font-medium">
            دلیل داخلی لغو
            <textarea
              required
              autoFocus
              autoComplete="off"
              aria-describedby={hintId}
              dir="auto"
              className="mt-2 block w-full resize-y rounded-xl border border-slate-300 p-3 text-base font-normal outline-emerald-700 disabled:bg-slate-50"
              rows={2}
              value={draft?.text ?? ""}
              disabled={pending}
              onChange={(event) => {
                if (mutation.isError) mutation.reset();
                store.edit(draftKey, event.target.value);
              }}
            />
          </label>
          <p id={hintId} className="leading-6 text-slate-700">
            با لغو رزرو، وسیله آزاد می‌شود. مسافر پیام لغو را می‌بیند و دلیل شما
            خصوصی می‌ماند.
          </p>
          {mutation.error instanceof ApiError &&
            mutation.error.status === 422 && (
              <p role="alert" className="text-red-900">
                دلیل لغو را بررسی و اصلاح کنید.
              </p>
            )}
          <div className="flex flex-wrap gap-2">
            <button
              type="submit"
              className={confirmClass + " grow"}
              disabled={pending || !reason}
            >
              {pending ? "در حال لغو رزرو…" : "تأیید لغو رزرو"}
            </button>
            <button
              type="button"
              className={secondary}
              disabled={pending}
              onClick={() => {
                mutation.reset();
                setAction(null);
              }}
            >
              انصراف
            </button>
          </div>
        </form>
      ) : null}
    </section>
  );
}

function DeliveryConfirmation({
  retry,
  onConfirm,
  onDismiss,
}: {
  retry: boolean;
  onConfirm: () => void;
  onDismiss: () => void;
}) {
  const hintId = useId();
  return (
    <div className="grid gap-3">
      {retry ? (
        <p id={hintId} role="alert" className="leading-6 text-amber-950">
          پاسخ تحویل نرسید. طبق آخرین بررسی، این رزرو هنوز فعال است. با تلاش
          دوباره همان درخواست ارسال می‌شود.
        </p>
      ) : (
        <p id={hintId} className="leading-6 text-slate-800">
          وسیله را به مسافر تحویل دادید؟ با تأیید شما پرونده بسته می‌شود و مسافر
          پیام تحویل را می‌بیند.
        </p>
      )}
      <div className="flex flex-wrap gap-2">
        <button
          type="button"
          className={primary + " grow"}
          aria-describedby={hintId}
          onClick={onConfirm}
        >
          {retry ? "تلاش دوباره" : "تأیید تحویل"}
        </button>
        <button
          type="button"
          autoFocus
          className={secondary}
          onClick={onDismiss}
        >
          انصراف
        </button>
      </div>
    </div>
  );
}
