// @vitest-environment jsdom
import { render, screen, cleanup, fireEvent } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { StatusPage } from "./StatusPage";

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

it("checks the API through the same origin", async () => {
  const request = vi.fn().mockResolvedValue(Response.json({ status: "ok" }));
  vi.stubGlobal("fetch", request);
  render(<StatusPage />);
  expect(
    await screen.findByText("اتصال به سرور و پایگاه داده برقرار است."),
  ).toBeTruthy();
  expect(request.mock.calls[0][0]).toBe("/api/v1/ready");
});

it("offers a retry when the API is unavailable", async () => {
  vi.stubGlobal(
    "fetch",
    vi
      .fn()
      .mockResolvedValueOnce(new Response("", { status: 503 }))
      .mockResolvedValueOnce(Response.json({ status: "ok" })),
  );
  render(<StatusPage />);
  fireEvent.click(await screen.findByRole("button", { name: "تلاش دوباره" }));
  expect(
    await screen.findByText("اتصال به سرور و پایگاه داده برقرار است."),
  ).toBeTruthy();
});
