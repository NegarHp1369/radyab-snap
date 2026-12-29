// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { ApiProvider } from "../../api/ApiProvider";
import { App } from "../../App";

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
  window.history.replaceState(null, "", "/");
});

function signIn(role: "operator" | "passenger") {
  const user = {
    id: role === "operator" ? 3 : 1,
    display_name: role === "operator" ? "ندا" : "سارا",
    role,
  };
  fireEvent.change(screen.getByLabelText("نام کاربری"), {
    target: { value: role === "operator" ? "operator1" : "passenger1" },
  });
  fireEvent.change(screen.getByLabelText("رمز عبور"), {
    target: { value: "synthetic" },
  });
  fireEvent.click(screen.getByRole("button", { name: "ورود" }));
  return user;
}

function loginResponse(user: {
  id: number;
  display_name: string;
  role: "operator" | "passenger";
}) {
  return Response.json({
    access_token: "mock-token",
    token_type: "bearer",
    expires_in: 1800,
    user,
  });
}

it("navigates to the separate driver report page from the operator main page button", async () => {
  const operator = { id: 3, display_name: "ندا", role: "operator" as const };
  const vehicles = [
    { id: 1, plate: "DEMO-01", model: "پژو ۲۰۶", color: "سفید" },
  ];
  const request = vi
    .fn()
    .mockResolvedValueOnce(loginResponse(operator))
    .mockResolvedValueOnce(Response.json(operator))
    .mockResolvedValueOnce(Response.json(vehicles));
  vi.stubGlobal("fetch", request);

  render(<App />, { wrapper: ApiProvider });
  signIn("operator");

  const openButton = await screen.findByRole("button", {
    name: "ثبت گزارش راننده",
  });
  expect(window.location.pathname).toBe("/");
  expect(request).toHaveBeenCalledTimes(2);
  expect(request).not.toHaveBeenCalledWith(
    "/api/v1/vehicles",
    expect.anything(),
  );

  fireEvent.click(openButton);
  expect(window.location.pathname).toBe("/driver-reports");
  expect(
    await screen.findByRole("heading", { name: "ثبت گزارش راننده" }),
  ).toBeTruthy();
  expect(request).toHaveBeenCalledWith(
    "/api/v1/vehicles",
    expect.objectContaining({ method: "GET", signal: expect.any(AbortSignal) }),
  );

  fireEvent.click(screen.getByRole("button", { name: "بازگشت به صفحهٔ اصلی" }));
  expect(window.location.pathname).toBe("/");
  expect(
    await screen.findByRole("button", { name: "ثبت گزارش راننده" }),
  ).toBeTruthy();
});

it("never shows the driver report button or page to a passenger", async () => {
  window.history.replaceState(null, "", "/driver-reports");
  const passenger = { id: 1, display_name: "سارا", role: "passenger" as const };
  const request = vi
    .fn()
    .mockResolvedValueOnce(loginResponse(passenger))
    .mockResolvedValueOnce(Response.json(passenger))
    .mockResolvedValueOnce(Response.json([]));
  vi.stubGlobal("fetch", request);

  render(<App />, { wrapper: ApiProvider });
  signIn("passenger");

  expect(
    await screen.findByText("هنوز سفری برای شما ثبت نشده است."),
  ).toBeTruthy();
  expect(screen.queryByRole("button", { name: "ثبت گزارش راننده" })).toBeNull();
  expect(
    screen.queryByRole("heading", { name: "ثبت گزارش راننده" }),
  ).toBeNull();
  expect(request).not.toHaveBeenCalledWith(
    "/api/v1/vehicles",
    expect.anything(),
  );
});
