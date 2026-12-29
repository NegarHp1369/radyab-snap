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
    );
  vi.stubGlobal("fetch", request);
  render(<App />, { wrapper: ApiProvider });
  submit();
  expect(await screen.findByText("سارا، خوش آمدید")).toBeTruthy();
  expect(screen.getByText("مسافر")).toBeTruthy();
  expect(request).toHaveBeenCalledTimes(2);
  expect(request).toHaveBeenCalledWith(
    "/api/v1/auth/login",
    expect.objectContaining({
      method: "POST",
      body: JSON.stringify({ username: "passenger1", password: "synthetic" }),
    }),
  );
  expect(request).toHaveBeenLastCalledWith(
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
