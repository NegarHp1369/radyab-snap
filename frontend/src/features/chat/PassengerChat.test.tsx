// @vitest-environment jsdom
import { cleanup, render, screen } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { ApiProvider } from "../../api/ApiProvider";
import { PassengerChat } from "./PassengerChat";
afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});
const props = {
  caseId: 9,
  accountId: 2,
  token: "test",
  sessionSignal: new AbortController().signal,
  onReauthenticate: vi.fn(),
  onBack: vi.fn(),
};
const detail = {
  case_id: 9,
  tracking_code: "C-09",
  status: "in_progress",
  operator: { display_name: "سارا" },
};
const message = {
  id: 4,
  sender: "assistant",
  status: "interrupted",
  created_at: "2026-01-01T10:00:00Z",
  body: "متن ناقص",
};
it("loads public history and assignee again after remount", async () => {
  const request = vi.fn(async (path: string) =>
    Response.json(path.includes("messages") ? [message] : detail),
  );
  vi.stubGlobal("fetch", request);
  for (let i = 0; i < 2; i++) {
    const view = render(<PassengerChat {...props} />, { wrapper: ApiProvider });
    await screen.findByText("متن ناقص");
    expect(screen.getByText(/سارا/)).toBeTruthy();
    expect(screen.getByText(/پاسخ ناقص/)).toBeTruthy();
    view.unmount();
  }
  expect(request.mock.calls.map(([path]) => path)).toEqual(
    Array(2)
      .fill(["/api/v1/cases/9", "/api/v1/cases/9/messages?after=0"])
      .flat(),
  );
});
