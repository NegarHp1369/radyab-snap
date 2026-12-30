import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { ApiError, apiJson } from "../../api/client";
import { apiPaths } from "../../api/paths";
import { itemKindLabels } from "../items/useDriverReports";

export type ChatAccess = {
  accountId: number;
  token: string;
  sessionSignal: AbortSignal;
  onReauthenticate: () => void;
};
type Opened = {
  case_id: number;
  tracking_code: string;
  version: number;
  chat_version: number;
};

export function OpenReport({
  accountId,
  token,
  sessionSignal,
  onReauthenticate,
  tripId,
  onOpen,
}: ChatAccess & { tripId: number; onOpen?: (id: number) => void }) {
  const [key, setKey] = useState(() => crypto.randomUUID());
  const cache = useQueryClient();
  const create = useMutation({
    gcTime: 0,
    mutationFn: (form: FormData) =>
      apiJson<Opened>(apiPaths.cases, {
        method: "POST",
        token,
        signal: sessionSignal,
        idempotencyKey: key,
        body: {
          trip_id: tripId,
          client_message_id: key,
          body: String(form.get("body")).trim(),
          kind: form.get("kind"),
        },
      }),
    onSuccess: () => {
      if (!sessionSignal.aborted)
        void cache.invalidateQueries({ queryKey: [accountId, apiPaths.cases] });
    },
    onError: (error) => {
      if (
        error instanceof ApiError &&
        error.status === 401 &&
        !sessionSignal.aborted
      )
        onReauthenticate();
    },
  });
  if (create.data)
    return (
      <p role="status" className="mt-4 rounded-xl bg-emerald-50 p-4">
        گزارش ثبت شد. کد پیگیری <bdi>{create.data.tracking_code}</bdi>
        {onOpen && (
          <button
            type="button"
            className="mt-3 block font-bold text-emerald-900 underline"
            onClick={() => onOpen(create.data.case_id)}
          >
            مشاهدهٔ گفت‌وگو
          </button>
        )}
      </p>
    );
  return (
    <form
      className="mt-5 grid gap-3"
      onChange={() => setKey(crypto.randomUUID())}
      onSubmit={(event) => {
        event.preventDefault();
        const form = new FormData(event.currentTarget);
        if (!create.isPending && String(form.get("body")).trim())
          create.mutate(form);
      }}
    >
      <fieldset disabled={create.isPending} className="grid gap-3">
        <label>
          نوع وسیله
          <select
            required
            name="kind"
            className="mt-1 w-full rounded-xl border p-3"
          >
            <option value="">انتخاب کنید</option>
            {Object.entries(itemKindLabels).map(([value, label]) => (
              <option key={value} value={value}>
                {label}
              </option>
            ))}
          </select>
        </label>
        <label>
          شرح وسیلهٔ گمشده
          <textarea
            required
            name="body"
            rows={3}
            className="mt-1 w-full rounded-xl border p-3"
          />
        </label>
        {create.isError && (
          <p role="alert">
            ثبت گزارش تأیید نشد. سفر و متن را بررسی کنید و دوباره تلاش کنید.
          </p>
        )}
        <button className="rounded-xl bg-emerald-800 p-3 text-white">
          {create.isPending ? "در حال ثبت…" : "ثبت گزارش گم‌شدن"}
        </button>
      </fieldset>
    </form>
  );
}
