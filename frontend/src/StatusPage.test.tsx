// @vitest-environment jsdom
import { render, screen, cleanup, fireEvent } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { ApiProvider } from "./api/ApiProvider";
import { StatusPage } from "./StatusPage";

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

it("checks the API through the same origin", async () => {
  const request = vi.fn().mockResolvedValue(Response.json({ status: "ok" }));
  vi.stubGlobal("fetch", request);
  render(<StatusPage />, { wrapper: ApiProvider });
  expect(
    await screen.findByText("اتصال به سرور و پایگاه داده برقرار است."),
  ).toBeTruthy();
  expect(request.mock.calls[0][0]).toBe("/api/v1/ready");
  expect(request.mock.calls[0][1].cache).toBe("no-store");
});

it("shares an in-flight check and cancels it when the last observer leaves", () => {
  const request = vi.fn(() => new Promise<Response>(() => {}));
  vi.stubGlobal("fetch", request);
  const { unmount } = render(
    <>
      <StatusPage />
      <StatusPage />
    </>,
    { wrapper: ApiProvider },
  );
  expect(request).toHaveBeenCalledOnce();
  const signal = vi.mocked(fetch).mock.calls[0][1]?.signal;
  expect(signal?.aborted).toBe(false);
  unmount();
  expect(signal?.aborted).toBe(true);
});

it("offers a retry when the API is unavailable", async () => {
  vi.stubGlobal(
    "fetch",
    vi
      .fn()
      .mockResolvedValueOnce(new Response("", { status: 503 }))
      .mockResolvedValueOnce(Response.json({ status: "ok" })),
  );
  render(<StatusPage />, { wrapper: ApiProvider });
  fireEvent.click(await screen.findByRole("button", { name: "تلاش دوباره" }));
  expect(
    await screen.findByText("اتصال به سرور و پایگاه داده برقرار است."),
  ).toBeTruthy();
  expect(fetch).toHaveBeenCalledTimes(2);
});
