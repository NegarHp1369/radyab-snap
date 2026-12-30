import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useRef } from "react";
import { ApiError, apiJson } from "../../api/client";
import { apiPaths } from "../../api/paths";

export type Session = {
  access_token: string;
  token_type: "bearer";
  expires_in: number;
  user: { id: number; display_name: string; role: "passenger" | "operator" };
};

const field =
  "mt-2 block w-full rounded-xl border border-slate-300 px-4 py-3 text-base outline-emerald-700 focus:border-emerald-700";

export function Login({ onLogin }: { onLogin: (session: Session) => void }) {
  const form = useRef<HTMLFormElement>(null);
  const client = useQueryClient();
  const login = useMutation({
    gcTime: 0,
    // Read at submit time so credentials never become cached mutation variables.
    mutationFn: async () => {
      const fields = new FormData(form.current!);
      const body = {
        username: String(fields.get("username")),
        password: String(fields.get("password")),
      };
      return apiJson<Session>(apiPaths.login, { method: "POST", body });
    },
    onSuccess: (session) => {
      client.removeQueries({ queryKey: [session.user.id] });
      onLogin(session);
    },
    onError: () => {
      const password = form.current?.querySelector("input[type=password]");
      if (password instanceof HTMLInputElement) {
        password.value = "";
        password.focus();
      }
    },
  });
  const status =
    login.error instanceof ApiError ? login.error.status : undefined;
  return (
    <form
      ref={form}
      onSubmit={(event) => {
        event.preventDefault();
        if (!login.isPending) login.mutate();
      }}
    >
      <h1 className="text-2xl font-bold">ورود به حساب</h1>
      <p className="mb-7 mt-2 text-sm leading-7 text-slate-600">
        برای پیگیری وسایل جامانده وارد حساب خود شوید.
      </p>
      <label className="block text-sm font-bold">
        نام کاربری
        <input
          className={field}
          name="username"
          dir="auto"
          autoComplete="username"
          required
          maxLength={256}
          readOnly={login.isPending}
        />
      </label>
      <label className="mt-5 block text-sm font-bold">
        رمز عبور
        <input
          className={field}
          name="password"
          dir="ltr"
          type="password"
          autoComplete="current-password"
          required
          readOnly={login.isPending}
        />
      </label>
      {login.isError && (
        <p role="alert" className="mt-4 text-sm leading-7 text-red-700">
          {status === 401
            ? "نام کاربری یا رمز عبور درست نیست."
            : status === 422
              ? "نام کاربری و رمز عبور را بررسی کنید."
              : "ورود انجام نشد. دوباره تلاش کنید."}
        </p>
      )}
      <button
        className="mt-7 w-full cursor-pointer rounded-xl bg-emerald-800 py-3 font-bold text-white hover:bg-emerald-900 disabled:cursor-wait disabled:opacity-70"
        type="submit"
        disabled={login.isPending}
      >
        {login.isPending ? "در حال ورود…" : "ورود"}
      </button>
    </form>
  );
}
