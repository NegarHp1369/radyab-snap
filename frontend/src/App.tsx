import type { PropsWithChildren } from "react";
import { CurrentAccount } from "./features/accounts/CurrentAccount";
import { Login } from "./features/accounts/Login";
import { useAccountSession } from "./features/accounts/useAccountSession";

export function App({ children }: PropsWithChildren) {
  const {
    drafts,
    session,
    sessionSignal,
    signIn,
    reauthenticate,
    needsLogin,
    signOut,
    pending,
    unconfirmed,
  } = useAccountSession();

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
          {pending ? (
            <p role="status">در حال خروج از حساب…</p>
          ) : session && sessionSignal ? (
            <>
              <CurrentAccount
                drafts={drafts}
                session={session}
                sessionSignal={sessionSignal}
                onReauthenticate={reauthenticate}
              >
                {children}
              </CurrentAccount>
              <button
                type="button"
                onClick={signOut}
                className="mt-6 w-full cursor-pointer rounded-xl border border-emerald-800 py-3 font-bold text-emerald-900 hover:bg-emerald-50"
              >
                خروج از حساب
              </button>
            </>
          ) : (
            <>
              {needsLogin && (
                <p
                  role="status"
                  className="mb-5 rounded-xl bg-emerald-50 p-3 text-sm leading-7"
                >
                  نشست شما پایان یافت. برای ادامه با همان حساب وارد شوید و این
                  صفحه را باز نگه دارید.
                </p>
              )}
              {unconfirmed && (
                <p
                  role="alert"
                  className="mb-5 rounded-xl bg-amber-50 p-3 text-sm leading-7 text-amber-900"
                >
                  اطلاعات حساب از این صفحه پاک شد. خروج از سرور تأیید نشد و ممکن
                  است نشست تا پایان اعتبار فعال بماند.
                </p>
              )}
              <Login onLogin={signIn} />
            </>
          )}
        </div>
      </section>
    </main>
  );
}
