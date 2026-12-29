import { useEffect, useState } from "react";
import { Login, type Session } from "./features/accounts/Login";

export function App() {
  const [session, setSession] = useState<Session | null>(null);
  useEffect(() => {
    if (!session) return;
    const timer = window.setTimeout(
      () => setSession(null),
      session.expires_in * 1000,
    );
    return () => window.clearTimeout(timer);
  }, [session]);

  return (
    <main
      className="grid min-h-dvh place-items-center bg-linear-to-b from-emerald-50 to-[#f7faf6] px-5 py-10"
      dir="rtl"
    >
      <section className="w-full max-w-md overflow-hidden rounded-3xl border border-emerald-950/10 bg-white shadow-xl shadow-emerald-950/5">
        <header className="relative flex items-center gap-3 overflow-hidden bg-emerald-900 px-7 py-7 text-white">
          <svg
            aria-hidden="true"
            viewBox="0 0 48 52"
            className="size-12"
            fill="none"
          >
            <path
              d="M24 50C20 46 3 29 3 22a21 21 0 1 1 42 0c0 7-17 24-21 28Z"
              fill="#91f3c8"
            />
            <rect x="12" y="15" width="24" height="17" rx="4" fill="#064e3b" />
            <path d="M20 16v-4h8v4" stroke="#064e3b" strokeWidth="3" />
            <path d="M18 15v17m12-17v17" stroke="#91f3c8" strokeWidth="2" />
          </svg>
          <p className="font-bold text-lg">ردیاب وسایل جامانده</p>
          <svg
            aria-hidden="true"
            viewBox="0 0 120 100"
            className="absolute left-0 h-full w-24"
            fill="none"
          >
            <path
              d="M-5 80C125 85 0 10 73 22S128 58 132 -8"
              stroke="#6ee7b7"
              strokeDasharray="5 5"
              strokeWidth="2"
            />
            <circle cx="73" cy="22" r="6" fill="#fcd34d" />
          </svg>
        </header>
        <div className="p-7 sm:p-9">
          {session ? (
            <div role="status">
              <h1 className="text-2xl font-bold">
                {session.user.display_name}، خوش آمدید
              </h1>
              <p className="mt-3 text-emerald-800">
                {session.user.role === "operator"
                  ? "کارشناس پشتیبانی"
                  : "مسافر"}
              </p>
            </div>
          ) : (
            <Login onLogin={setSession} />
          )}
        </div>
      </section>
    </main>
  );
}
