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

it("keeps the handoff key on retry and follows the server's latest assignment", async () => {
  const keys: string[] = [];
  vi.stubGlobal("fetch", async (path: string, options: RequestInit) => {
    if (path.endsWith("/request-operator")) {
      keys.push(new Headers(options.headers).get("Idempotency-Key")!);
      return keys.length === 1
        ? Response.json({ detail: "lost" }, { status: 503 })
        : Response.json({ case_id: 9, status: "waiting" });
    }
    return Response.json(
      path.includes("messages")
        ? []
        : keys.length === 2
          ? detail
          : { ...detail, status: "ai_active", operator: null },
    );
  });
  render(<PassengerChat {...props} />, { wrapper: ApiProvider });
  fireEvent.click(
    await screen.findByRole("button", { name: "درخواست کارشناس" }),
  );
  await screen.findByRole("alert");
  fireEvent.click(screen.getByRole("button", { name: "درخواست کارشناس" }));
  await screen.findByText(/سارا/);
  expect(keys[0]).toBeTruthy();
  expect(keys[1]).toBe(keys[0]);
  expect(screen.queryByRole("button", { name: "درخواست کارشناس" })).toBeNull();
});

it("retries the interrupted reply without posting a passenger message", async () => {
  const posts: string[] = [];
  vi.stubGlobal("fetch", async (path: string, options: RequestInit) => {
    if (options.method === "POST") {
      posts.push(path);
      return Response.json(
        {
          message_id: 11,
          attempt_no: 2,
          request_id: new Headers(options.headers).get("Idempotency-Key"),
        },
        { status: 202 },
      );
    }
    return Response.json(
      path.includes("/messages")
        ? [message]
        : {
            ...detail,
            status: "ai_active",
            operator: null,
            reply_request_id: "one",
            retry_message_id: posts.length ? null : 11,
          },
    );
  });
  render(<PassengerChat {...props} />, { wrapper: ApiProvider });
  const name = "تلاش دوباره برای دریافت پاسخ";
  fireEvent.click(await screen.findByRole("button", { name }));
  await vi.waitFor(() =>
    expect(screen.queryByRole("button", { name })).toBeNull(),
  );
  expect(posts).toEqual(["/api/v1/cases/9/messages/11/retry"]);
  expect(screen.getByText("متن ناقص")).toBeTruthy();
});
