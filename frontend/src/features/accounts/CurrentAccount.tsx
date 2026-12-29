import { useQuery } from "@tanstack/react-query";
import { ApiError, apiJson } from "../../api/client";
import { apiPaths } from "../../api/paths";
import type { Session } from "./Login";

type Props = {
  session: Session;
  onReauthenticate: () => void;
};

export function CurrentAccount({ session, onReauthenticate }: Props) {
  const identity = useQuery({
    queryKey: [session.user.id, apiPaths.me],
    queryFn: ({ signal }) =>
      apiJson<Session["user"]>(apiPaths.me, {
        token: session.access_token,
        signal,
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
  return (
    <div role="status">
      <h1 className="text-2xl font-bold">
        {identity.data.display_name}، خوش آمدید
      </h1>
      <p className="mt-3 text-emerald-800">
        {identity.data.role === "operator" ? "کارشناس پشتیبانی" : "مسافر"}
      </p>
    </div>
  );
}
