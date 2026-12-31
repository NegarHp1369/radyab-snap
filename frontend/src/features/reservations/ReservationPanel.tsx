import { useContext, useState, useSyncExternalStore } from "react";
import { ApiError } from "../../api/client";
import { createDraftStore, DraftContext } from "../accounts/drafts";
import { itemKindLabels } from "../items/useDriverReports";
import {
  useMyCases,
  useReservationReview,
  useReserveItem,
  type Access,
} from "./useReservation";

type Props = Access & { available: boolean; merged: boolean };
const primary =
  "min-h-11 w-full cursor-pointer rounded-xl bg-emerald-800 px-4 py-2.5 font-bold text-white hover:bg-emerald-900 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-emerald-800 disabled:cursor-not-allowed disabled:bg-slate-200 disabled:text-slate-600";
const field =
  "mt-2 block w-full min-w-0 rounded-xl border border-slate-300 bg-white p-3 font-normal outline-emerald-700 disabled:bg-slate-50";
const link =
  "min-h-10 cursor-pointer font-bold text-emerald-900 underline underline-offset-4";
const senders = {
  passenger: "مسافر",
  operator: "کارشناس",
  system: "سامانه",
  assistant: "دستیار",
};

function failure(error: unknown) {
  if (error instanceof ApiError) {
    if (error.status === 401) return "برای ادامه دوباره وارد شوید.";
    if (error.status === 403)
      return "دیگر به این پرونده دسترسی ندارید. پروندهٔ دیگری انتخاب کنید.";
    if (error.status === 404)
      return "پرونده یا وسیله پیدا نشد. به نتایج جست‌وجو برگردید.";
    if (error.status === 422)
      return "اطلاعات رزرو را بررسی کنید و دوباره بفرستید.";
    if (error.detail === "Chat version conflict")
      return "گفت‌وگو تغییر کرده. قبل از ثبت رزرو، پیام تازه را بخوانید.";
    if (error.detail === "Case is not in progress")
      return "این پرونده دیگر در حال پیگیری نیست. پروندهٔ دیگری انتخاب کنید.";
    if (error.detail === "Item has been merged")
      return "این وسیله ادغام شده. از نتایج جست‌وجو، وسیلهٔ مرجع را باز کنید.";
    if (error.detail === "Item or case already reserved or delivered")
      return "این وسیله یا پرونده قبلاً رزرو یا تحویل شده است.";
    if (error.status === 409)
      return "رزرو ثبت نشد. اطلاعات پرونده و وسیله را دوباره بررسی کنید.";
  }
  return "دریافت اطلاعات رزرو انجام نشد.";
}

export function ReservationPanel(props: Props) {
  const {
    accountId,
    itemId,
    sessionSignal,
    onReauthenticate,
    available,
    merged,
  } = props;
  const [open, setOpen] = useState(false);
  const [caseId, setCaseId] = useState<number | null>(null);
  const scope = useContext(DraftContext);
  const [localStore] = useState(createDraftStore);
  const store = scope?.store ?? localStore;
  const draftKey = [accountId, "reservation", itemId, caseId].join(":");
  const draft = useSyncExternalStore(store.subscribe, () =>
    store.read(draftKey),
  );
  const { mutation, pending, retry, send } = useReserveItem(props, store);
  const editing = open && available && !merged && !mutation.isSuccess && !retry;
  const cases = useMyCases(props, editing);
  const selected = cases.data?.find((row) => row.id === caseId);
  const lostAccess =
    mutation.error instanceof ApiError &&
    [401, 403, 404].includes(mutation.error.status);
  const review = useReservationReview(
    props,
    editing && !lostAccess && selected ? selected.id : null,
  );

  if (sessionSignal.aborted) return null;
  if (mutation.isSuccess)
    return (
      <div
        role="status"
        className="rounded-xl bg-emerald-50 p-4 text-emerald-950"
      >
        <p className="font-bold">رزرو ثبت شد.</p>
        <p className="mt-1">
          پروندهٔ <bdi dir="ltr">{mutation.variables.code}</bdi> · شمارهٔ رزرو{" "}
          {mutation.data.reservation_id.toLocaleString("fa-IR", {
            useGrouping: false,
          })}
        </p>
      </div>
    );
  if (retry)
    return (
      <div className="grid gap-3">
        <p role="alert" className="text-amber-950">
          نتیجهٔ رزرو برای پروندهٔ <bdi dir="ltr">{retry.code}</bdi> مشخص نیست.
          برای پیگیری، همان درخواست را دوباره بفرستید.
        </p>
        <button
          type="button"
          className={primary}
          onClick={() => {
            setCaseId(retry.body.case_id);
            setOpen(true);
            send(retry);
          }}
        >
          تلاش دوباره
        </button>
      </div>
    );
  if (pending && !editing) return <p role="status">در حال ثبت رزرو…</p>;
  if (merged)
    return (
      <p role="status">
        این وسیله ادغام شده. از نتایج جست‌وجو، وسیلهٔ مرجع را باز کنید.
      </p>
    );
  if (!available)
    return mutation.error ? (
      <p role="alert">{failure(mutation.error)}</p>
    ) : null;
  if (!open)
    return (
      <button type="button" className={primary} onClick={() => setOpen(true)}>
        رزرو برای مسافر
      </button>
    );

  const stale =
    mutation.error instanceof ApiError &&
    mutation.error.detail === "Chat version conflict";
  const readError = cases.error ?? review.error;
  const expired = readError instanceof ApiError && readError.status === 401;
  const blocked =
    lostAccess ||
    (mutation.error instanceof ApiError && mutation.error.status === 409);
  const ready =
    selected &&
    review.isSuccess &&
    !review.isFetching &&
    !cases.isError &&
    !pending &&
    !blocked &&
    draft?.text.trim();

  return (
    <form
      aria-label="رزرو برای مسافر"
      className="grid min-w-0 gap-3 border-t border-slate-200 pt-3"
      onSubmit={(event) => {
        event.preventDefault();
        if (!ready || !selected || !review.data || !draft) return;
        send({
          key: crypto.randomUUID(),
          code: selected.tracking_code,
          draftKey,
          draft,
          body: {
            case_id: selected.id,
            reason: draft.text.trim(),
            chat_version: review.data.version,
          },
        });
      }}
    >
      <div className="flex items-center justify-between gap-3">
        <h3 className="text-base font-bold">رزرو برای مسافر</h3>
        <button
          type="button"
          className={link}
          disabled={pending}
          onClick={() => {
            mutation.reset();
            setCaseId(null);
            setOpen(false);
          }}
        >
          انصراف
        </button>
      </div>
      {cases.isPending ? (
        <p role="status">در حال دریافت پرونده‌ها…</p>
      ) : (
        cases.isSuccess &&
        (cases.data.length === 0 ? (
          <p role="status">
            پرونده‌ای در حال پیگیری ندارید. ابتدا از صف انتظار پرونده‌ای را
            بپذیرید.
          </p>
        ) : (
          <label className="min-w-0 font-medium">
            پرونده‌های من
            <select
              value={selected?.id ?? ""}
              className={field}
              disabled={pending}
              onChange={(event) => {
                mutation.reset();
                setCaseId(Number(event.target.value) || null);
              }}
            >
              <option value="">پرونده را انتخاب کنید</option>
              {cases.data.map((row) => (
                <option key={row.id} value={row.id}>
                  {row.tracking_code} · {itemKindLabels[row.kind]}
                </option>
              ))}
            </select>
          </label>
        ))
      )}
      {selected && !cases.error && !lostAccess && (
        <>
          {review.isFetching ? (
            <p role="status">در حال دریافت گفت‌وگو…</p>
          ) : (
            review.isSuccess && (
              <div className="text-slate-700" aria-live="polite">
                {review.data.last ? (
                  <>
                    <p className="text-xs font-medium">
                      آخرین پیام · {senders[review.data.last.sender]}
                    </p>
                    <p
                      dir="auto"
                      className="mt-1 max-h-36 overflow-auto whitespace-pre-wrap break-words leading-6"
                    >
                      {review.data.last.body}
                    </p>
                  </>
                ) : (
                  "هنوز پیامی ثبت نشده است."
                )}
              </div>
            )
          )}
          {!review.isError && (
            <div>
              <label className="font-medium">
                دلیل داخلی رزرو
                <textarea
                  className={field}
                  dir="auto"
                  rows={3}
                  autoComplete="off"
                  aria-describedby="reason-hint"
                  value={draft?.text ?? ""}
                  disabled={pending}
                  onChange={(event) => store.edit(draftKey, event.target.value)}
                />
              </label>
              <p
                id="reason-hint"
                className="mt-1 text-xs leading-5 text-slate-600"
              >
                مسافر پیام رزرو را می‌بیند. دلیل شما برای او ارسال نمی‌شود.
              </p>
            </div>
          )}
        </>
      )}
      {readError ? (
        <div role="alert" className="text-red-900">
          <p>{failure(readError)}</p>
          <button
            className={link}
            type="button"
            onClick={
              expired
                ? onReauthenticate
                : () => void (cases.error ? cases : review).refetch()
            }
          >
            {expired ? "ورود دوباره" : "تلاش دوباره"}
          </button>
        </div>
      ) : (
        mutation.error && (
          <div role="alert" className="text-red-900">
            <p>{failure(mutation.error)}</p>
            {stale && selected && (
              <button
                type="button"
                className={link}
                onClick={() => {
                  mutation.reset();
                  void review.refetch();
                }}
              >
                بازبینی گفت‌وگو
              </button>
            )}
          </div>
        )
      )}
      {selected && (
        <button type="submit" className={primary} disabled={!ready}>
          {pending ? "در حال ثبت رزرو…" : "ثبت رزرو"}
        </button>
      )}
    </form>
  );
}
