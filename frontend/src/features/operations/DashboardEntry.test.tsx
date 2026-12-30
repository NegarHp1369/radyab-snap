// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { App } from "../../App";
import { ApiProvider } from "../../api/ApiProvider";
import { apiPaths } from "../../api/paths";

afterEach(() => {
  cleanup();
  window.history.replaceState(null, "", "/");
  vi.unstubAllGlobals();
});

function login(role: "passenger" | "operator") {
  const user = { role, id: 7, display_name: "آزمایشی" };
  const request = vi
    .fn<typeof fetch>()
    .mockResolvedValueOnce(
      Response.json({
        user,
        access_token: "test-session",
        token_type: "bearer",
        expires_in: 1800,
      }),
    )
    .mockResolvedValueOnce(Response.json(user));
  vi.stubGlobal("fetch", request);
  render(<App />, { wrapper: ApiProvider });
  fireEvent.change(screen.getByLabelText("نام کاربری"), {
    target: { value: "test" },
  });
  fireEvent.change(screen.getByLabelText("رمز عبور"), {
    target: { value: "synthetic" },
  });
  fireEvent.click(screen.getByRole("button", { name: "ورود" }));
  return request;
}

it("opens the waiting queue from the verified operator account and returns to driver reports", async () => {
  const request = login("operator");
  const entry = await screen.findByRole("button", { name: "پرونده‌ها" });
  expect(screen.getByRole("button", { name: "ثبت گزارش راننده" })).toBeTruthy();
  request.mockResolvedValueOnce(
    Response.json([
      {
        id: 1,
        tracking_code: "C-01",
        status: "waiting",
        kind: "bag",
        assignee: null,
      },
    ]),
  );
  fireEvent.click(entry);
  expect(location.pathname).toBe("/cases");
  await screen.findByText("C-01");
  expect(request.mock.calls.map(([url]) => url)).toEqual([
    apiPaths.login,
    apiPaths.me,
    apiPaths.cases + "?status=waiting",
  ]);
  fireEvent.click(screen.getByRole("button", { name: "بازگشت به حساب" }));
  expect(location.pathname).toBe("/");
  expect(screen.queryByText("C-01")).toBeNull();
  expect(screen.getByRole("button", { name: "ثبت گزارش راننده" })).toBeTruthy();
});

it.each(["/", "/cases"])(
  "only renders passenger trips at %s for a passenger",
  async (path) => {
    window.history.replaceState(null, "", path);
    const request = login("passenger").mockResolvedValueOnce(Response.json([]));
    await screen.findByText("هنوز سفری برای شما ثبت نشده است.");
    expect(screen.queryByText("پرونده‌ها")).toBeNull();
    expect(screen.queryByRole("searchbox")).toBeNull();
    expect(request.mock.calls.map(([url]) => url)).toEqual([
      apiPaths.login,
      apiPaths.me,
      apiPaths.trips,
    ]);
  },
);
