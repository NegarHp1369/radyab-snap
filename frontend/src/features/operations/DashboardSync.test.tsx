// @vitest-environment jsdom
import {
  act,
  cleanup,
  fireEvent,
  render,
  screen,
  within,
} from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { ApiProvider } from "../../api/ApiProvider";
import { apiPaths } from "../../api/paths";
import { createDraftStore, DraftContext } from "../accounts/drafts";
import { OperatorPanel } from "./OperatorPanel";

afterEach(() => {
  cleanup();
  vi.useRealTimers();
  vi.unstubAllGlobals();
});

const assigned = {
  id: 12,
  tracking_code: "C-SYNC",
  kind: "wallet",
  status: "in_progress",
  assignee: "کارشناس دوم",
  operator_id: 2,
  version: 7,
};
const mine = apiPaths.cases + "?status=in_progress&mine=true";

function dashboard(accountId = 2) {
  const session = new AbortController();
  const store = createDraftStore();
  const reauthenticate = vi.fn();
  const view = render(
    <DraftContext.Provider
      value={{
        user: {
          id: accountId,
          role: "operator",
          display_name: String(accountId),
        },
        store,
        signal: session.signal,
        reauthenticate,
      }}
    >
      <OperatorPanel
        accountId={accountId}
        token={"synthetic-" + accountId}
        sessionSignal={session.signal}
        onReauthenticate={reauthenticate}
      />
    </DraftContext.Provider>,
    { wrapper: ApiProvider },
  );
  return { ...view, session, store, panel: within(view.container) };
}

function advance(milliseconds: number) {
  return act(() => vi.advanceTimersByTimeAsync(milliseconds));
}

it("renders a newly assigned row while the first My Cases read is held and ignores its old omission", async () => {
  vi.useFakeTimers();
  let deliverOld!: (response: Response) => void;
  const held = new Promise<Response>((resolve) => {
    deliverOld = resolve;
  });
  let mineReads = 0;
  const request = vi.fn<typeof fetch>(async (path) => {
    if (String(path) !== mine) return Response.json([]);
    mineReads += 1;
    if (mineReads === 1) return held;
    return Response.json([assigned]);
  });
  vi.stubGlobal("fetch", request);
  const view = dashboard();
  await advance(10);
  fireEvent.click(screen.getByRole("button", { name: "پرونده‌های من" }));
  await advance(10);
  expect(mineReads).toBe(1);

  await advance(1200);
  expect(screen.getByText(assigned.tracking_code)).toBeTruthy();
  expect(mineReads).toBeGreaterThanOrEqual(2);

  await advance(1790);
  await act(async () => deliverOld(Response.json([])));
  await advance(10);
  expect(screen.getByText(assigned.tracking_code)).toBeTruthy();
  expect(mineReads).toBeLessThanOrEqual(5);

  view.unmount();
  const before = request.mock.calls.length;
  await advance(4000);
  expect(request).toHaveBeenCalledTimes(before);
});

it("keeps the known assignee through a delivered lower or conflicting equal version and accepts a fresh empty list", async () => {
  vi.useFakeTimers();
  let snapshot = [assigned];
  let snapshotHeader = "31:31:";
  vi.stubGlobal(
    "fetch",
    vi.fn<typeof fetch>(async (path) =>
      Response.json(path === mine ? snapshot : [], {
        headers: { "Case-Snapshot": snapshotHeader },
      }),
    ),
  );
  dashboard();
  fireEvent.click(screen.getByRole("button", { name: "پرونده‌های من" }));
  await advance(20);
  expect(screen.getByText(assigned.assignee)).toBeTruthy();

  for (const version of [6, 7]) {
    snapshot = [
      { ...assigned, version, operator_id: 1, assignee: "مسئول قدیمی" },
    ];
    await advance(900);
    expect(screen.getByText(assigned.assignee)).toBeTruthy();
    expect(screen.queryByText("مسئول قدیمی")).toBeNull();
  }

  snapshot = [];
  snapshotHeader = "32:32:";
  await advance(900);
  expect(screen.queryByText(assigned.tracking_code)).toBeNull();
  expect(screen.getByText("پرونده‌ای پیدا نشد.")).toBeTruthy();

  snapshot = [assigned];
  await advance(900);
  expect(screen.queryByText(assigned.tracking_code)).toBeNull();

  snapshotHeader = "33:33:";
  await advance(900);
  expect(screen.getByText(assigned.tracking_code)).toBeTruthy();
});

it("converges independent panels after transfer, keeps the former assignee draft and orders the new assignee's messages", async () => {
  vi.useFakeTimers();
  const initial = {
    ...assigned,
    operator_id: 1,
    version: 6,
    assignee: "کارشناس اول",
  };
  const detailPath = apiPaths.caseDetail(assigned.id);
  const historyPath = apiPaths.messages(assigned.id) + "?after=0";
  const detailFor = (row: typeof assigned, chatVersion: number) => ({
    case_id: row.id,
    status: row.status,
    operator: { id: row.operator_id, role: "operator" },
    version: row.version,
    chat_version: chatVersion,
  });
  const firstMessage = {
    id: 101,
    seq_no: 1,
    sender: "passenger",
    body: "پیام اول",
    status: "complete",
    created_at: "2026-12-30T08:00:00Z",
  };
  const newMessage = { ...firstMessage, id: 102, seq_no: 2, body: "پیام تازه" };
  let current = initial;
  let history = [firstMessage];
  let oldReads = 0;
  let deliverOld!: (response: Response) => void;
  const held = new Promise<Response>((resolve) => {
    deliverOld = resolve;
  });
  const request = vi.fn<typeof fetch>(async (path, options) => {
    const a =
      new Headers(options?.headers).get("Authorization") ===
      "Bearer synthetic-1";
    const ownsCase = current.operator_id === (a ? 1 : 2);
    if (path === mine) return Response.json(ownsCase ? [current] : []);
    if (path === detailPath) {
      if (a && ++oldReads === 2) return held;
      return ownsCase
        ? Response.json(detailFor(current, history.length))
        : Response.json({}, { status: 404 });
    }
    if (path === historyPath) {
      return ownsCase
        ? Response.json(history)
        : Response.json({}, { status: 404 });
    }
    return Response.json([]);
  });
  vi.stubGlobal("fetch", request);
  const a = dashboard(1);
  const b = dashboard(2);
  for (const { panel } of [a, b])
    fireEvent.click(panel.getByRole("button", { name: "پرونده‌های من" }));
  await advance(30);
  fireEvent.click(a.panel.getByText(initial.tracking_code));
  await advance(30);
  fireEvent.change(a.panel.getByLabelText("پیام"), {
    target: { value: "پیش‌نویس مسئول قبلی" },
  });
  expect(b.panel.queryByText(initial.tracking_code)).toBeNull();
  await advance(850);
  expect(oldReads).toBe(2);

  current = assigned;
  await advance(920);
  expect(a.panel.queryByText(initial.tracking_code)).toBeNull();
  expect(a.panel.queryByLabelText("پیام")).toBeNull();
  expect(a.store.read("1:operator:12:message")?.text).toBe(
    "پیش‌نویس مسئول قبلی",
  );
  fireEvent.click(b.panel.getByText(assigned.tracking_code));
  await advance(40);
  expect(b.panel.getByLabelText("پیام")).toHaveProperty("value", "");
  expect(b.panel.getByText(firstMessage.body)).toBeTruthy();

  history = [newMessage, firstMessage, newMessage];
  await advance(900);
  const messages = within(
    b.panel.getByRole("list", { name: "تاریخچهٔ گفت‌وگو" }),
  );
  expect(
    messages.getAllByRole("listitem").map((item) => item.textContent),
  ).toEqual([
    expect.stringContaining(firstMessage.body),
    expect.stringContaining(newMessage.body),
  ]);
  expect(a.panel.queryByText(newMessage.body)).toBeNull();
  history = [firstMessage];
  await advance(1190);
  await act(async () => deliverOld(Response.json(detailFor(initial, 1))));
  expect(b.panel.getByText(newMessage.body)).toBeTruthy();
  expect(a.panel.queryByLabelText("پیام")).toBeNull();
  expect(b.panel.getByText(assigned.assignee)).toBeTruthy();
});
