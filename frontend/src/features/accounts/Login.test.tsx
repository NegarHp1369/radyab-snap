// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { ApiProvider } from "../../api/ApiProvider";
import { App } from "../../App";

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

function submit() {
  fireEvent.change(screen.getByLabelText("نام کاربری"), {
    target: { value: "passenger1" },
  });
  fireEvent.change(screen.getByLabelText("رمز عبور"), {
    target: { value: "synthetic" },
  });
  fireEvent.click(screen.getByRole("button", { name: "ورود" }));
}

function loginResponse() {
  return Response.json({
    access_token: "mock-token",
    token_type: "bearer",
    expires_in: 1800,
    user: { id: 1, display_name: "نام قبلی", role: "passenger" },
  });
}

it("submits credentials once and reads the current identity with a bearer token", async () => {
  const request = vi
    .fn()
    .mockResolvedValueOnce(loginResponse())
    .mockResolvedValueOnce(
      Response.json({ id: 1, display_name: "سارا", role: "passenger" }),
    )
    .mockResolvedValueOnce(Response.json([]));
  vi.stubGlobal("fetch", request);
  render(<App />, { wrapper: ApiProvider });
  submit();
  expect(await screen.findByText("سارا، خوش آمدید")).toBeTruthy();
  expect(screen.getByText("مسافر")).toBeTruthy();
  expect(
    await screen.findByText("هنوز سفری برای شما ثبت نشده است."),
  ).toBeTruthy();
  expect(request).toHaveBeenCalledTimes(3);
  expect(request).toHaveBeenCalledWith(
    "/api/v1/auth/login",
    expect.objectContaining({
      method: "POST",
      body: JSON.stringify({ username: "passenger1", password: "synthetic" }),
    }),
  );
  expect(request).toHaveBeenNthCalledWith(
    2,
    "/api/v1/me",
    expect.objectContaining({
      method: "GET",
      signal: expect.any(AbortSignal),
    }),
  );
  expect(request.mock.calls[1][1].headers.get("Authorization")).toBe(
    "Bearer mock-token",
  );
  expect(document.body.textContent).not.toContain("mock-token");
});

it("loads and selects a passenger trip after retrying a failed request", async () => {
  const request = vi
    .fn()
    .mockResolvedValueOnce(loginResponse())
    .mockResolvedValueOnce(
      Response.json({ id: 1, display_name: "سارا", role: "passenger" }),
    )
    .mockResolvedValueOnce(Response.json({}, { status: 503 }))
    .mockResolvedValueOnce(
      Response.json([
        {
          id: 42,
          origin: "آزادی",
          destination: "ونک",
          ended_at: "2026-01-10T10:00:00Z",
          vehicle: { model: "پژو ۲۰۶", color: "سفید", plate: "DEMO-01" },
        },
      ]),
    );
  vi.stubGlobal("fetch", request);
  render(<App />, { wrapper: ApiProvider });
  submit();
  fireEvent.click(await screen.findByRole("button", { name: "تلاش دوباره" }));
  const trip = await screen.findByRole("radio", { name: /آزادی.*ونک/ });
  expect(screen.getByText(/پژو ۲۰۶.*سفید/)).toBeTruthy();
  expect(screen.getByText("DEMO-01")).toBeTruthy();
  fireEvent.click(trip);
  expect((trip as HTMLInputElement).checked).toBe(true);
  expect(request).toHaveBeenLastCalledWith(
    "/api/v1/trips",
    expect.objectContaining({ method: "GET", signal: expect.any(AbortSignal) }),
  );
  expect(request.mock.calls[3][1].headers.get("Authorization")).toBe(
    "Bearer mock-token",
  );
});

it("does not request passenger trips for an operator", async () => {
  const request = vi
    .fn()
    .mockResolvedValueOnce(loginResponse())
    .mockResolvedValueOnce(
      Response.json({ id: 1, display_name: "ندا", role: "operator" }),
    );
  vi.stubGlobal("fetch", request);
  render(<App />, { wrapper: ApiProvider });
  submit();
  expect(await screen.findByText("کارشناس پشتیبانی")).toBeTruthy();
  expect(request).toHaveBeenCalledTimes(2);
});

it("hides the previous identity when the session is no longer valid", async () => {
  vi.stubGlobal(
    "fetch",
    vi
      .fn()
      .mockResolvedValueOnce(loginResponse())
      .mockResolvedValueOnce(
        Response.json(
          { detail: "Invalid authentication credentials" },
          { status: 401 },
        ),
      ),
  );
  render(<App />, { wrapper: ApiProvider });
  submit();
  const retry = await screen.findByRole("button", { name: "ورود دوباره" });
  expect(document.body.textContent).not.toContain("نام قبلی");
  fireEvent.click(retry);
  expect(screen.getByLabelText("نام کاربری")).toBeTruthy();
});

it("clears the password and allows another attempt after rejection", async () => {
  vi.stubGlobal(
    "fetch",
    vi
      .fn()
      .mockResolvedValue(
        Response.json({ detail: "Invalid credentials" }, { status: 401 }),
      ),
  );
  render(<App />, { wrapper: ApiProvider });
  submit();
  expect((await screen.findByRole("alert")).textContent).toContain(
    "نام کاربری یا رمز عبور",
  );
  expect((screen.getByLabelText("رمز عبور") as HTMLInputElement).value).toBe(
    "",
  );
  expect(
    (screen.getByRole("button", { name: "ورود" }) as HTMLButtonElement)
      .disabled,
  ).toBe(false);
});
