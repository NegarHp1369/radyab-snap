import { useState } from "react";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { ApiError, apiJson } from "../../api/client";
import { apiPaths } from "../../api/paths";
import {
  emptyItemFilters,
  itemStatusLabels,
  useItems,
  type ItemDetail,
  type ItemMatch,
} from "./useItems";

type Props = {
  accountId: number;
  token: string;
  sessionSignal: AbortSignal;
  item: ItemDetail;
  itemId: number;
  onSelectItem: (id: number) => void;
  onReauthenticate: () => void;
};
type Decision = { target: number; reason: string; key: string };
type Result = { root_item_id: number; merged_item_id: number };

const link =
  "cursor-pointer font-bold text-emerald-900 underline underline-offset-4";
const field = "rounded-xl border border-slate-300 bg-white p-3";

export function ItemMergePanel(props: Props) {
  const [open, setOpen] = useState(false);
  if (open) return <MergeForm {...props} close={() => setOpen(false)} />;
  if (props.item.id !== props.itemId || !props.item.reports.length) return null;
  return (
    <button type="button" className={link} onClick={() => setOpen(true)}>
      ادغام گزارش تکراری
    </button>
  );
}

function failure(error: unknown) {
  if (error instanceof ApiError) {
    if (error.detail === "Both items have active reservations")
      return "هر دو وسیله رزرو فعال دارند. مسئول یکی از پرونده‌ها باید ابتدا رزرو همان پرونده را لغو کند. سپس دوباره ادغام کنید.";
    if (error.detail === "Conflicting delivery")
      return "تحویل قطعی با رزرو یا تحویل وسیلهٔ دیگر تعارض دارد. ادغام ممکن نیست.";
    if (error.status === 401 || error.status === 403)
      return "برای ادغام دوباره با حساب کارشناس وارد شوید.";
    if (error.status === 422) return "کد گزارش و دلیل ادغام را بررسی کنید.";
    if (error.status === 409 || error.status === 404)
      return "گزارش‌ها تغییر کرده‌اند. از نتایج جست‌وجو، مرجع فعلی را بررسی کنید.";
  }
  return "نتیجهٔ ادغام مشخص نیست. همان درخواست را دوباره بفرستید.";
}

function MergeForm({
  accountId,
  token,
  sessionSignal,
  item,
  itemId,
  onSelectItem,
  onReauthenticate,
  close,
}: Props & { close: () => void }) {
  const cache = useQueryClient();
  const [target, setTarget] = useState("");
  const [reason, setReason] = useState("");
  const vehicle = item.reports[0].vehicle.id;
  const items = useItems(accountId, token, sessionSignal, {
    ...emptyItemFilters,
    vehicleId: String(vehicle),
  });
  const options = items.data?.filter(
    (candidate) =>
      candidate.id !== item.id &&
      candidate.reports.every((report) => report.vehicle.id === vehicle),
  );
  const selected = options?.find(
    (candidate) => candidate.id === Number(target),
  );
  async function refreshMergeState(ids: number[]) {
    if (sessionSignal.aborted) return;
    const uniqueIds = [...new Set(ids)];
    await Promise.allSettled([
      cache.invalidateQueries({
        queryKey: [accountId, apiPaths.items],
        refetchType: "all",
      }),
      ...uniqueIds.flatMap((id) => [
        cache.fetchQuery<ItemDetail>({
          queryKey: [accountId, apiPaths.item(id)],
          staleTime: 0,
          queryFn: ({ signal }) =>
            apiJson<ItemDetail>(apiPaths.item(id), {
              token,
              signal: AbortSignal.any([signal, sessionSignal]),
            }),
        }),
        cache.fetchQuery<ItemMatch[]>({
          queryKey: [accountId, apiPaths.matches(id)],
          staleTime: 0,
          queryFn: ({ signal }) =>
            apiJson<ItemMatch[]>(apiPaths.matches(id), {
              token,
              signal: AbortSignal.any([signal, sessionSignal]),
            }),
        }),
      ]),
    ]);
  }
  const mutation = useMutation({
    mutationFn: (decision: Decision) =>
      apiJson<Result>(apiPaths.mergeItem(itemId), {
        method: "POST",
        token,
        signal: sessionSignal,
        idempotencyKey: decision.key,
        body: { target_item_id: decision.target, reason: decision.reason },
      }),
    onSuccess: async (result, decision) => {
      await refreshMergeState([
        itemId,
        decision.target,
        result.root_item_id,
        result.merged_item_id,
      ]);
    },
    onError: async (_error, decision) => {
      await refreshMergeState([itemId, decision.target]);
    },
  });
  const recovered =
    mutation.isError &&
    mutation.variables !== undefined &&
    item.item_ids.includes(itemId) &&
    item.item_ids.includes(mutation.variables.target);
  if (mutation.isSuccess || recovered) {
    const root = mutation.data?.root_item_id ?? item.id;
    return (
      <div className="rounded-xl bg-emerald-50 p-3 text-emerald-950">
        <p role="status">
          {mutation.isSuccess || recovered
            ? "گزارش‌ها ادغام شدند."
            : "این گزارش به مرجع دیگری منتقل شده است."}
        </p>
        <button
          type="button"
          className={link}
          onClick={() => (root === itemId ? close() : onSelectItem(root))}
        >
          {root === itemId ? "بستن" : "مشاهدهٔ وسیلهٔ مرجع"}
        </button>
      </div>
    );
  }
  const error = mutation.error ?? items.error;
  const denied = error instanceof ApiError && [401, 403].includes(error.status);
  return (
    <form
      aria-label="ادغام گزارش تکراری"
      className="grid gap-3 rounded-xl border border-emerald-200 p-4"
      onSubmit={(event) => {
        event.preventDefault();
        if (!selected || !reason.trim() || mutation.isPending || denied) return;
        const last = mutation.variables;
        const key =
          last?.target === selected.id && last.reason === reason.trim()
            ? last.key
            : crypto.randomUUID();
        mutation.mutate({ target: selected.id, reason: reason.trim(), key });
      }}
    >
      <h3 className="font-bold">ادغام گزارش تکراری</h3>
      {items.isPending ? (
        <p role="status">در حال دریافت گزارش‌های همین خودرو…</p>
      ) : items.isError ? (
        <button
          type="button"
          className={link}
          onClick={() => void items.refetch()}
        >
          دریافت دوبارهٔ گزارش‌ها
        </button>
      ) : !options?.length ? (
        <p>گزارش مستقل دیگری برای این خودرو پیدا نشد.</p>
      ) : (
        <>
          <label className="grid gap-1">
            <span>گزارش مقصد</span>
            <select
              className={field}
              value={target}
              disabled={mutation.isPending}
              onChange={(event) => {
                setTarget(event.target.value);
                mutation.reset();
              }}
            >
              <option value="">انتخاب گزارش</option>
              {options.map((candidate) => (
                <option key={candidate.id} value={candidate.id}>
                  {candidate.reports
                    .map((report) => report.tracking_code)
                    .join("، ")}{" "}
                  · {itemStatusLabels[candidate.status]}
                </option>
              ))}
            </select>
          </label>
          {selected?.reports.map((report) => (
            <p key={report.id} className="wrap-anywhere text-slate-700">
              <bdi dir="ltr">{report.tracking_code}</bdi> · {report.description}{" "}
              · {report.found_location}
            </p>
          ))}
          <p>
            فقط اگر گزارش‌ها مربوط به یک وسیله‌اند، ادغام را تأیید کنید. وسیلهٔ
            رزروشده یا تحویل‌شده مرجع می‌ماند.
          </p>
          <label className="grid gap-1">
            دلیل ادغام
            <textarea
              className={field}
              maxLength={2000}
              value={reason}
              disabled={mutation.isPending}
              onChange={(event) => {
                setReason(event.target.value);
                mutation.reset();
              }}
            />
          </label>
          <button
            type="submit"
            disabled={
              !selected || !reason.trim() || mutation.isPending || denied
            }
            className="cursor-pointer rounded-xl bg-emerald-800 p-3 font-bold text-white disabled:bg-slate-200 disabled:text-slate-600"
          >
            {mutation.isPending ? "در حال ادغام…" : "تأیید ادغام"}
          </button>
          {mutation.isError && mutation.variables && !denied && (
            <button
              type="button"
              disabled={mutation.isPending}
              className={link}
              onClick={() => mutation.mutate(mutation.variables)}
            >
              تلاش دوباره با همان کلید
            </button>
          )}
        </>
      )}
      {error && (
        <p role="alert" className="rounded-xl bg-red-50 p-3 text-red-900">
          {items.isError && !denied
            ? "دریافت گزارش‌ها انجام نشد."
            : failure(error)}
        </p>
      )}
      {denied && (
        <button type="button" className={link} onClick={onReauthenticate}>
          ورود دوباره
        </button>
      )}
      <button
        type="button"
        className={link}
        disabled={mutation.isPending}
        onClick={close}
      >
        انصراف
      </button>
    </form>
  );
}
