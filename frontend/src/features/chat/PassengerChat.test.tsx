import { fireEvent } from "@testing-library/react";
import { createDraftStore, DraftContext } from "../accounts/drafts";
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

it("sends on Enter only and reuses the draft ID after failure", async () => {
  const sent: string[] = [];
  vi.stubGlobal("fetch", async (path: string, options: RequestInit) => {
    if (options.method === "POST") {
      sent.push(String(options.body));
      return sent.length === 1
        ? Response.json({ detail: "offline" }, { status: 503 })
        : Response.json({ ...message, sender: "passenger" });
    }
    return Response.json(path.includes("messages") ? [] : detail);
  });
  render(
    <DraftContext.Provider
      value={{
        user: { id: 2, role: "passenger", display_name: "ندا" },
        signal: props.sessionSignal,
        store: createDraftStore(),
        reauthenticate: vi.fn(),
      }}
    >
      <PassengerChat {...props} />
    </DraftContext.Provider>,
    { wrapper: ApiProvider },
  );
  const input = await screen.findByRole("textbox");
  fireEvent.change(input, { target: { value: "کلید" } });
  expect(fireEvent.keyDown(input, { key: "Enter", shiftKey: true })).toBe(true);
  expect(sent).toHaveLength(0);
  fireEvent.keyDown(input, { key: "Enter" });
  await screen.findByRole("alert");
  fireEvent.keyDown(input, { key: "Enter" });
  await vi.waitFor(() => expect((input as HTMLTextAreaElement).value).toBe(""));
  expect(sent).toHaveLength(2);
  expect(sent[0]).toBe(sent[1]);
  expect(JSON.parse(sent[0])).toEqual({
    body: "کلید",
    client_message_id: expect.any(String),
  });
});
