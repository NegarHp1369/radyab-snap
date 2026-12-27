import { useEffect, useState } from "react";

type Status = "checking" | "ready" | "failed";

const messages: Record<Status, string> = {
  checking: "در حال بررسی اتصال…",
  ready: "اتصال به سرور و پایگاه داده برقرار است.",
  failed: "اتصال برقرار نشد. چند لحظهٔ دیگر دوباره امتحان کنید.",
};

export function StatusPage() {
  const [status, setStatus] = useState<Status>("checking");
  const [attempt, setAttempt] = useState(0);

  useEffect(() => {
    const controller = new AbortController();
    const timeout = setTimeout(() => controller.abort(), 8000);
    let active = true;
    async function check() {
      try {
        const response = await fetch("/api/v1/ready", {
          signal: controller.signal,
          cache: "no-store",
        });
        const ok = response.ok && (await response.json()).status === "ok";
        if (active) setStatus(ok ? "ready" : "failed");
      } catch {
        if (active) setStatus("failed");
      } finally {
        clearTimeout(timeout);
      }
    }
    void check();
    return () => {
      active = false;
      clearTimeout(timeout);
      controller.abort();
    };
  }, [attempt]);

  return (
    <main className="grid min-h-dvh place-items-center px-6 py-12 text-center">
      <section aria-labelledby="heading" className="max-w-md">
        <svg
          aria-hidden="true"
          viewBox="0 0 96 96"
          className="mx-auto mb-7 size-24"
          fill="none"
        >
          <ellipse cx="48" cy="82" rx="26" ry="5" fill="#cfe5db" />
          <path
            d="M48 80C41 72 16 53 16 34a32 32 0 1 1 64 0c0 19-25 38-32 46Z"
            fill="#00634c"
          />
          <path
            d="M41 29v-5a3 3 0 0 1 3-3h8a3 3 0 0 1 3 3v5"
            stroke="#fcfdf9"
            strokeWidth="4"
          />
          <rect x="31" y="28" width="34" height="24" rx="5" fill="#fcfdf9" />
          <path d="M40 28v24m16-24v24" stroke="#60cfa4" strokeWidth="3" />
        </svg>
        <p className="mb-2 text-sm font-bold text-emerald-800">نسخهٔ آزمایشی</p>
        <h1 id="heading" className="text-3xl font-bold leading-relaxed">
          ردیاب وسایل جامانده
        </h1>
        <p className="mt-2 leading-8 text-slate-600">
          این صفحه برای بررسی اتصال است. ثبت و پیگیری وسیله هنوز فعال نیست.
        </p>
        <p
          role="status"
          className="mt-7 border-t border-emerald-950/15 pt-5 text-sm leading-7"
        >
          <span
            aria-hidden="true"
            data-status={status}
            className="ml-2 inline-block size-2.5 rounded-full bg-amber-500 data-[status=ready]:bg-emerald-600 data-[status=failed]:bg-red-600"
          />
          {messages[status]}
        </p>
        {status === "failed" && (
          <button
            type="button"
            className="mt-4 cursor-pointer rounded-lg bg-emerald-800 px-5 py-3 text-white hover:bg-emerald-900 focus-visible:outline-2 focus-visible:outline-offset-4"
            onClick={() => {
              setStatus("checking");
              setAttempt((n) => n + 1);
            }}
          >
            تلاش دوباره
          </button>
        )}
      </section>
    </main>
  );
}
