// @vitest-environment jsdom
import { onlineManager } from "@tanstack/react-query";
import {
  act,
  cleanup,
  fireEvent,
  render,
  screen,
  waitFor,
} from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { ApiProvider } from "../../api/ApiProvider";
import { apiPaths } from "../../api/paths";
import { createDraftStore, DraftContext } from "../accounts/drafts";
import { OperatorPanel } from "../operations/OperatorPanel";

afterEach(() => {
  cleanup();
  onlineManager.setOnline(true);
  vi.unstubAllGlobals();
});

const user = { id: 3, role: "operator" as const, display_name: "کارشناس" };
const row = {
  id: 5,
  tracking_code: "C-05",
  status: "in_progress",
  kind: "keys",
  assignee: user.display_name,
};
const mine = apiPaths.cases + "?status=in_progress&mine=true";
const reason = "مسافر کلیدش را پیدا کرد";
const action = "بستن پرونده بدون تحویل";
const label = "دلیل داخلی بستن پرونده";
const confirm = "تأیید بستن پرونده";
const receipt = (cancelled: number | null) =>
  Response.json({
    case_id: row.id,
    status: "closed",
    cancelled_reservation_id: cancelled,
  });
const detail = (status: string, operator = user.id) =>
  Response.json({
    case_id: row.id,
    status,
    operator: { id: operator, role: "operator" },
    version: 1,
    chat_version: 1,
  });
const button = (name: string) =>
  screen.getByRole<HTMLButtonElement>("button", { name });
const edit = (value: string) =>
  fireEvent.change(screen.getByLabelText(label), { target: { value } });

async function setup() {
  const post = vi.fn<() => Promise<Response>>();
  const read = vi.fn<() => Promise<Response>>(() =>
    Promise.resolve(detail("in_progress")),
  );
  let removed = false;
  const request = vi.fn<typeof fetch>(async (path, init) => {
    if (path === apiPaths.closeCase(row.id) && init?.method === "POST")
      return post();
    if (path === apiPaths.caseDetail(row.id)) return read();
    if (path === apiPaths.messages(row.id) + "?after=0")
      return Response.json([]);
    if (path === mine)
      return Response.json([
        ...(removed ? [] : [row]),
        { ...row, id: 6, tracking_code: "C-06" },
      ]);
    if (path === apiPaths.cases + "?status=waiting")
      return Response.json([{ ...row, status: "waiting", assignee: null }]);
    if (path === apiPaths.cases + "?status=closed")
      return Response.json([{ ...row, status: "closed" }]);
    throw new Error("Unexpected request " + path);
  });
  vi.stubGlobal("fetch", request);
  const store = createDraftStore();
  const session = new AbortController();
  const reauthenticate = vi.fn();
  render(
    <DraftContext.Provider
      value={{ user, store, signal: session.signal, reauthenticate }}
    >
      <OperatorPanel
        accountId={user.id}
        token="test-token"
        sessionSignal={session.signal}
        onReauthenticate={reauthenticate}
      />
    </DraftContext.Provider>,
    { wrapper: ApiProvider },
  );
  fireEvent.click(await screen.findByText("C-05"));
  expect(screen.queryByText(action)).toBeNull();
  fireEvent.click(button("پرونده‌های من"));
  fireEvent.click(await screen.findByText("C-05"));
  fireEvent.click(button(action));
  await screen.findByLabelText("پیام");
  read.mockClear();
  request.mockClear();
  const posts = () =>
    request.mock.calls
      .filter(([, init]) => init?.method === "POST")
      .map(([, init]) => init!);
  return {
    read,
    post,
    posts,
    request,
    session,
    reauthenticate,
    remove: () => {
      removed = true;
    },
  };
}

it.each([null, 17])(
  "requires a private reason and confirms closure after the row disappears (cancelled %s)",
  async (cancelled) => {
    const { post, posts, remove } = await setup();
    expect(button(confirm).disabled).toBe(true);
    edit("  \n ");
    expect(button(confirm).disabled).toBe(true);
    edit("  " + reason + "  ");
    expect(screen.getByText(/رزرو فعال/)).toBeTruthy();
    expect(posts()).toHaveLength(0);
    post.mockImplementationOnce(async () => {
      remove();
      return receipt(cancelled);
    });
    const submit = button(confirm);
    fireEvent.click(submit);
    fireEvent.click(submit);
    await waitFor(() =>
      expect(screen.queryByRole("button", { name: /C-05/ })).toBeNull(),
    );
    const feedback = await screen.findByRole("status");
    expect(feedback.textContent).toContain("C-05");
    expect(feedback.textContent).toContain("پرونده بدون تحویل بسته شد");
    expect(screen.queryByText(/امکان ارسال پیام/)).toBeNull();
    expect(feedback.textContent?.includes("رزرو لغو شد")).toBe(
      cancelled !== null,
    );
    expect(posts()).toHaveLength(1);
    const headers = new Headers(posts()[0].headers);
    expect(headers.get("Authorization")).toBe("Bearer test-token");
    expect(headers.get("Idempotency-Key")).toMatch(/^[0-9a-f-]{36}$/);
    expect(JSON.parse(String(posts()[0].body))).toEqual({ reason });
    expect(document.body.textContent).not.toContain(reason);
    expect(JSON.stringify([localStorage, sessionStorage])).not.toContain(
      reason,
    );
    fireEvent.click(button("بسته‌شده"));
    fireEvent.click(await screen.findByText("C-05"));
    expect(screen.queryByText(action)).toBeNull();
  },
);

it("shows only the receipt when chat learns of closure before the queue updates", async () => {
  const { post, read } = await setup();
  post.mockResolvedValueOnce(receipt(null));
  read.mockImplementation(async () => detail("closed"));
  edit(reason);
  fireEvent.click(button(confirm));
  await screen.findByText(/پرونده بدون تحویل بسته شد/);
  await waitFor(() => expect(screen.queryByLabelText("پیام")).toBeNull());
  expect(screen.getByRole("button", { name: /C-05/ })).toBeTruthy();
  expect(screen.queryByText(/امکان ارسال پیام/)).toBeNull();
  expect(post).toHaveBeenCalledTimes(1);
});

it("recovers a closed case without assuming delivery or resending a lost write", async () => {
  const { post, read, remove } = await setup();
  post.mockRejectedValueOnce(new TypeError("lost response"));
  read.mockImplementationOnce(async () => {
    remove();
    return detail("closed");
  });
  edit(reason);
  fireEvent.click(button(confirm));
  await screen.findByText(/طبق آخرین وضعیت سرور، پرونده بسته است/);
  await waitFor(() =>
    expect(screen.queryByRole("button", { name: /C-05/ })).toBeNull(),
  );
  expect(screen.queryByText(/رزرو لغو شد|تحویل ثبت شد/)).toBeNull();
  expect(screen.queryByText(/امکان ارسال پیام/)).toBeNull();
  expect(screen.queryByText(confirm)).toBeNull();
  expect(post).toHaveBeenCalledTimes(1);
  // The recovery read is followed by the conversation's detail refresh.
  expect(read).toHaveBeenCalledTimes(2);
});

it("checks again after reconnect and only retries the exact original write on request", async () => {
  const { post, read, posts, remove } = await setup();
  post
    .mockRejectedValueOnce(new TypeError("offline"))
    .mockImplementationOnce(async () => {
      remove();
      return receipt(null);
    });
  read
    .mockRejectedValueOnce(new TypeError("offline"))
    .mockImplementation(async () => detail("in_progress"));
  onlineManager.setOnline(false);
  edit(reason);
  fireEvent.click(button(confirm));
  await screen.findByRole("button", { name: "بررسی دوبارهٔ وضعیت" });
  expect(screen.queryByText("تلاش دوباره")).toBeNull();
  await act(async () => onlineManager.setOnline(true));
  await screen.findByRole("button", { name: "تلاش دوباره" });
  fireEvent.click(screen.getByText("C-06"));
  fireEvent.click(button(action));
  expect(screen.getByLabelText<HTMLTextAreaElement>(label).value).toBe("");
  fireEvent.click(screen.getByText("C-05"));
  const retry = await screen.findByRole("button", { name: "تلاش دوباره" });
  expect(posts()).toHaveLength(1);
  fireEvent.click(retry);
  await screen.findByText(/پرونده بدون تحویل بسته شد/);
  expect(posts()).toHaveLength(2);
  expect(posts()[0].body).toBe(posts()[1].body);
  const keys = posts().map((p) =>
    new Headers(p.headers).get("Idempotency-Key"),
  );
  expect(keys[0]).toBeTruthy();
  expect(keys[1]).toBe(keys[0]);
});

it("only rechecks status manually and blocks retry after reassignment", async () => {
  const { post, read, remove } = await setup();
  post.mockResolvedValueOnce(new Response(null, { status: 503 }));
  read
    .mockRejectedValueOnce(new TypeError("offline"))
    .mockImplementationOnce(async () => {
      remove();
      return detail("in_progress", 8);
    });
  edit(reason);
  fireEvent.click(button(confirm));
  fireEvent.click(
    await screen.findByRole("button", { name: "بررسی دوبارهٔ وضعیت" }),
  );
  await screen.findByText(/دیگر در دسترس شما نیست/);
  expect(screen.queryByLabelText(label)).toBeNull();
  expect(screen.queryByText("تلاش دوباره")).toBeNull();
  expect(post).toHaveBeenCalledTimes(1);
  // Two recovery reads, plus the conversation detail refresh after denial.
  expect(read).toHaveBeenCalledTimes(3);
});

it("keeps validation errors private and starts a new intent after editing", async () => {
  const { post, posts, read } = await setup();
  post
    .mockResolvedValueOnce(Response.json({ detail: reason }, { status: 422 }))
    .mockResolvedValueOnce(receipt(null));
  edit(reason);
  fireEvent.click(button(confirm));
  const alert = await screen.findByText(
    "دلیل بستن پرونده را بررسی و اصلاح کنید.",
  );
  expect(alert.textContent).not.toContain(reason);
  expect(button(confirm).disabled).toBe(true);
  const next = "دلیل اصلاح‌شده";
  edit(next);
  fireEvent.click(button(confirm));
  await screen.findByText(/پرونده بدون تحویل بسته شد/);
  expect(JSON.parse(String(posts()[1].body))).toEqual({ reason: next });
  expect(new Headers(posts()[0].headers).get("Idempotency-Key")).not.toBe(
    new Headers(posts()[1].headers).get("Idempotency-Key"),
  );
  // A successful close refreshes the selected conversation's detail.
  expect(read).toHaveBeenCalledTimes(1);
});

it("can dismiss without closing and does not apply a late response to a different selection", async () => {
  const { post, posts } = await setup();
  edit(reason);
  fireEvent.click(button("انصراف"));
  expect(posts()).toHaveLength(0);
  fireEvent.click(button(action));
  expect(screen.getByLabelText<HTMLTextAreaElement>(label).value).toBe("");
  let finish!: (value: Response) => void;
  post.mockReturnValueOnce(
    new Promise((resolve) => {
      finish = resolve;
    }),
  );
  edit(reason);
  fireEvent.click(button(confirm));
  await screen.findByText(/در حال بستن پرونده/);
  fireEvent.click(screen.getByText("C-06"));
  fireEvent.click(button(action));
  edit("دلیل پروندهٔ دوم");
  await act(async () => finish(receipt(17)));
  expect(screen.queryByText(/پرونده بدون تحویل بسته شد/)).toBeNull();
  expect(screen.getByLabelText<HTMLTextAreaElement>(label).value).toBe(
    "دلیل پروندهٔ دوم",
  );
});

it.each([403, 404, 409])(
  "does not retry a rejected closure (HTTP %i)",
  async (status) => {
    const { post, read } = await setup();
    post.mockResolvedValueOnce(Response.json({ detail: reason }, { status }));
    edit(reason);
    fireEvent.click(button(confirm));
    const alert = await screen.findByText(
      status === 409
        ? /درخواست بستن پرونده رد شد/
        : /این پرونده دیگر در دسترس شما نیست/,
    );
    expect(alert.textContent).not.toContain(reason);
    expect(screen.queryByLabelText(label)).toBeNull();
    expect(screen.queryByText("تلاش دوباره")).toBeNull();
    // The panel refreshes the conversation detail after a terminal response;
    // the close action itself must not start a recovery read or retry write.
    expect(read).toHaveBeenCalledTimes(1);
  },
);

it.each(["write", "read"])(
  "requests login on expiry during %s",
  async (step) => {
    const { post, read, reauthenticate } = await setup();
    const expired = new Response(null, { status: 401 });
    if (step === "write") post.mockResolvedValueOnce(expired);
    else {
      post.mockRejectedValueOnce(new TypeError("lost response"));
      read.mockResolvedValueOnce(expired);
    }
    edit(reason);
    fireEvent.click(button(confirm));
    await waitFor(() => expect(reauthenticate).toHaveBeenCalledTimes(1));
  },
);

it("aborts the recovery read on logout and ignores an expired response from the old session", async () => {
  const { post, read, request, session, reauthenticate } = await setup();
  let finish!: (value: Response) => void;
  post.mockRejectedValueOnce(new TypeError("lost response"));
  read.mockReturnValueOnce(
    new Promise((resolve) => {
      finish = resolve;
    }),
  );
  edit(reason);
  fireEvent.click(button(confirm));
  await waitFor(() => expect(read).toHaveBeenCalledTimes(1));
  const check = request.mock.calls.find(
    ([path]) => path === apiPaths.caseDetail(row.id),
  );
  session.abort();
  expect(check?.[1]?.signal?.aborted).toBe(true);
  await act(async () => finish(new Response(null, { status: 401 })));
  expect(reauthenticate).not.toHaveBeenCalled();
});

it("can start a new attempt when a rejected case returns to my queue", async () => {
  const { post, posts } = await setup();
  post
    .mockResolvedValueOnce(new Response(null, { status: 403 }))
    .mockResolvedValueOnce(receipt(null));
  edit(reason);
  fireEvent.click(button(confirm));
  await screen.findByText(/این پرونده دیگر در دسترس شما نیست/);
  fireEvent.click(button("در انتظار"));
  await screen.findByText("بدون کارشناس");
  fireEvent.click(button("پرونده‌های من"));
  fireEvent.click(await screen.findByText("C-05"));
  fireEvent.click(button(action));
  expect(screen.getByLabelText<HTMLTextAreaElement>(label).value).toBe("");
  edit(reason);
  fireEvent.click(button(confirm));
  await screen.findByText(/پرونده بدون تحویل بسته شد/);
  expect(new Headers(posts()[0].headers).get("Idempotency-Key")).not.toBe(
    new Headers(posts()[1].headers).get("Idempotency-Key"),
  );
});
