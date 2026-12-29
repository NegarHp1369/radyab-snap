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

it("submits credentials once and shows the signed-in identity", async () => {
  const request = vi.fn().mockResolvedValue(
    Response.json({
      access_token: "mock-token",
      token_type: "bearer",
      expires_in: 1800,
      user: { id: 1, display_name: "سارا", role: "passenger" },
    }),
  );
  vi.stubGlobal("fetch", request);
  render(<App />, { wrapper: ApiProvider });
  submit();
  expect(await screen.findByText("سارا، خوش آمدید")).toBeTruthy();
  expect(screen.getByText("مسافر")).toBeTruthy();
  expect(request).toHaveBeenCalledTimes(1);
  expect(request).toHaveBeenCalledWith(
    "/api/v1/auth/login",
    expect.objectContaining({
      method: "POST",
      body: JSON.stringify({ username: "passenger1", password: "synthetic" }),
    }),
  );
  expect(document.body.textContent).not.toContain("mock-token");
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
