import { PassengerChat } from "../chat/PassengerChat";
import { useQuery } from "@tanstack/react-query";
import { useEffect, useState, type ReactNode } from "react";
import { ApiError, apiJson } from "../../api/client";
import { apiPaths } from "../../api/paths";
import { DriverReportPage } from "../items/DriverReportPage";
import { ItemSearch } from "../items/ItemSearch";
import { InternalNotes } from "../operations/InternalNotes";
import { ChatSummary } from "../operations/ChatSummary";
import { OperatorPanel } from "../operations/OperatorPanel";
import { DraftContext, type DraftStore } from "./drafts";
import type { Session } from "./Login";
import { TripList } from "./TripList";

const DRIVER_REPORTS_PATH = "/driver-reports";
const CASES_PATH = "/cases";
const ITEMS_PATH = "/items";

type Props = {
  drafts: DraftStore;
  children?: ReactNode;
  session: Session;
  sessionSignal: AbortSignal;
  onReauthenticate: () => void;
};

export function CurrentAccount({
  drafts,
  children,
  session,
  sessionSignal,
  onReauthenticate,
}: Props) {
  const [pathname, setPathname] = useState(() => window.location.pathname);

  useEffect(() => {
    const syncPath = () => setPathname(window.location.pathname);
    window.addEventListener("popstate", syncPath);
    return () => window.removeEventListener("popstate", syncPath);
  }, []);

  function navigate(path: string) {
    if (window.location.pathname !== path) {
      window.history.pushState(null, "", path);
    }
    setPathname(path);
  }

  const identity = useQuery({
    queryKey: [session.user.id, apiPaths.me],
    queryFn: ({ signal }) =>
      apiJson<Session["user"]>(apiPaths.me, {
        token: session.access_token,
        signal: AbortSignal.any([signal, sessionSignal]),
      }),
    gcTime: 0,
    networkMode: "always",
  });

  if (identity.isPending) {
    return <p role="status">در حال بررسی حساب…</p>;
  }
  if (identity.isError || identity.data.id !== session.user.id) {
    const invalidSession =
      !identity.isError ||
      (identity.error instanceof ApiError && identity.error.status === 401);
    return (
      <div>
        <p role="alert">
          {invalidSession
            ? "نشست شما معتبر نیست. دوباره وارد شوید."
            : "دریافت اطلاعات حساب انجام نشد."}
        </p>
        <button
          type="button"
          className="mt-4 rounded-xl bg-emerald-800 px-5 py-3 text-white"
          onClick={
            invalidSession ? onReauthenticate : () => void identity.refetch()
          }
        >
          {invalidSession ? "ورود دوباره" : "تلاش دوباره"}
        </button>
      </div>
    );
  }

  const caseId = Number(/^\/cases\/(\d+)$/.exec(pathname)?.[1]);
  const itemId = Number(/^\/items\/(\d+)$/.exec(pathname)?.[1]);
  const selectedItemId =
    Number.isSafeInteger(itemId) && itemId > 0 ? itemId : null;

  return (
    <DraftContext.Provider
      value={{
        store: drafts,
        user: identity.data,
        signal: sessionSignal,
        reauthenticate: onReauthenticate,
      }}
    >
      <div>
        <h1 className="text-2xl font-bold">
          {identity.data.display_name}، خوش آمدید
        </h1>
        <p className="mt-3 text-emerald-800">
          {identity.data.role === "operator" ? "کارشناس پشتیبانی" : "مسافر"}
        </p>
        {identity.data.role === "passenger" &&
          (Number.isSafeInteger(caseId) && caseId > 0 ? (
            <PassengerChat
              key={identity.data.id + ":" + caseId}
              caseId={caseId}
              accountId={identity.data.id}
              token={session.access_token}
              sessionSignal={sessionSignal}
              onReauthenticate={onReauthenticate}
              onBack={() => navigate("/")}
            />
          ) : (
            <TripList
              onOpen={(id) => navigate("/cases/" + id)}
              key={identity.data.id}
              accountId={identity.data.id}
              token={session.access_token}
              sessionSignal={sessionSignal}
              onReauthenticate={onReauthenticate}
            />
          ))}
        {identity.data.role === "operator" &&
          (pathname === DRIVER_REPORTS_PATH ? (
            <DriverReportPage
              key={identity.data.id}
              accountId={identity.data.id}
              token={session.access_token}
              sessionSignal={sessionSignal}
              onReauthenticate={onReauthenticate}
              onBack={() => navigate("/")}
            />
          ) : pathname === ITEMS_PATH || selectedItemId !== null ? (
            <>
              <button
                type="button"
                className="mt-4 text-emerald-800 underline"
                onClick={() => navigate("/")}
              >
                بازگشت به حساب
              </button>
              <ItemSearch
                selectedItemId={selectedItemId}
                onSelectItem={(id) =>
                  navigate(id === null ? ITEMS_PATH : `${ITEMS_PATH}/${id}`)
                }
                accountId={identity.data.id}
                token={session.access_token}
                sessionSignal={sessionSignal}
                onReauthenticate={onReauthenticate}
              />
            </>
          ) : pathname === CASES_PATH ? (
            <>
              <button
                type="button"
                className="mt-4 text-emerald-800 underline"
                onClick={() => navigate("/")}
              >
                بازگشت به حساب
              </button>
              <OperatorPanel
                accountId={identity.data.id}
                token={session.access_token}
                sessionSignal={sessionSignal}
                onReauthenticate={onReauthenticate}
                renderSelectedCase={(selectedId) => (
                  <>
                    <InternalNotes caseId={selectedId} session={session} />
                    <ChatSummary
                      caseId={selectedId}
                      accountId={identity.data.id}
                      token={session.access_token}
                      sessionSignal={sessionSignal}
                      onReauthenticate={onReauthenticate}
                    />
                  </>
                )}
              />
            </>
          ) : (
            <div className="mt-6 space-y-3">
              <button
                type="button"
                onClick={() => navigate(CASES_PATH)}
                className="w-full cursor-pointer rounded-xl bg-emerald-900 px-5 py-3 font-bold text-white hover:bg-emerald-800"
              >
                پرونده‌ها
              </button>
              <button
                type="button"
                onClick={() => navigate(DRIVER_REPORTS_PATH)}
                className="w-full cursor-pointer rounded-xl bg-emerald-800 px-5 py-3 font-bold text-white hover:bg-emerald-900"
              >
                ثبت گزارش راننده
              </button>
              <button
                type="button"
                onClick={() => navigate(ITEMS_PATH)}
                className="w-full cursor-pointer rounded-xl border border-emerald-800 px-5 py-3 font-bold text-emerald-900 hover:bg-emerald-50"
              >
                جست‌وجوی وسایل
              </button>
            </div>
          ))}
        {children}
      </div>
    </DraftContext.Provider>
  );
}
