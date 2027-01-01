// @vitest-environment jsdom
import { type QueryClient, useQueryClient } from "@tanstack/react-query";
import {
  act,
  cleanup,
  fireEvent,
  render,
  screen,
  waitFor,
} from "@testing-library/react";
import { useEffect } from "react";
import { afterEach, expect, it, vi } from "vitest";
import { App } from "../../App";
import { ApiProvider } from "../../api/ApiProvider";
import { apiPaths } from "../../api/paths";

afterEach(() => {
  cleanup();
  window.history.replaceState(null, "", "/");
  vi.unstubAllGlobals();
});

const user = { id: 7, role: "operator", display_name: "کارشناس" };
const row = {
  id: 42,
  tracking_code: "C-42",
  status: "in_progress",
  kind: "keys",
  assignee: user.display_name,
};
const detail = {
  case_id: row.id,
  status: row.status,
  operator: user,
  version: 6,
  chat_version: 1,
};
const mine = apiPaths.cases + "?status=in_progress&mine=true";
const messages = apiPaths.messages(row.id);
const details = apiPaths.caseDetail(row.id);
const history = messages + "?after=0";
const second = { ...row, id: 43, tracking_code: "C-43" };
const reply = {
  id: 21,
  seq_no: 2,
  body: "پاسخ آزمایشی",
  sender: "operator",
  status: "complete",
  created_at: "2026-01-10T10:00:00Z",
  finished_at: "2026-01-10T10:00:00Z",
};
const question = {
  ...reply,
  id: 20,
  seq_no: 1,
  sender: "passenger",
  body: "پیام مسافر",
};

function deferred() {
  let resolve!: (value: Response) => void;
  const promise = new Promise<Response>((done) => {
    resolve = done;
  });
  return { promise, resolve };
}

function signIn() {
  fireEvent.change(screen.getByLabelText("نام کاربری"), {
    target: { value: "operator" },
  });
  fireEvent.change(screen.getByLabelText("رمز عبور"), {
    target: { value: "synthetic" },
  });
  fireEvent.click(screen.getByRole("button", { name: "ورود" }));
}

async function selectCase() {
  fireEvent.click(await screen.findByRole("button", { name: "پرونده‌های من" }));
  fireEvent.click(await screen.findByText(row.tracking_code));
}

async function openCase(initial = detail, firstRead?: Promise<Response>) {
  let cache!: QueryClient;
  function ObserveCache() {
    const client = useQueryClient();
    useEffect(() => {
      cache = client;
    }, [client]);
    return null;
  }
  const post = vi.fn<(init: RequestInit) => Promise<Response>>();
  const readDetail = vi.fn(async () => Response.json(initial));
  const readHistory = vi.fn(async () => Response.json([question]));
  const list = vi.fn(async () => Response.json([row, second]));
  const request = vi.fn<typeof fetch>(async (url, init) => {
    switch (url) {
      case apiPaths.login:
        return Response.json({
          user,
          access_token: "session",
          expires_in: 1800,
        });
      case apiPaths.me:
        return Response.json(user);
      case apiPaths.cases + "?status=waiting":
      case apiPaths.notes(row.id):
      case apiPaths.notes(second.id):
      case apiPaths.messages(second.id) + "?after=0":
        return Response.json([]);
      case mine:
        return list();
      case details:
        return readDetail();
      case apiPaths.caseDetail(second.id):
        return Response.json({ ...detail, case_id: second.id });
      case history:
        return readHistory();
      case messages:
        if (init?.method !== "POST") throw new Error("Expected POST");
        return post(init);
      default:
        throw new Error("Unexpected request");
    }
  });
  vi.stubGlobal("fetch", request);
  render(
    <App>
      <ObserveCache />
    </App>,
    { wrapper: ApiProvider },
  );
  signIn();
  fireEvent.click(await screen.findByRole("button", { name: "پرونده‌ها" }));
  if (firstRead) {
    cache.setQueryData([user.id, details], detail);
    cache.setQueryData([user.id, messages, 0], [question]);
    readDetail.mockReturnValueOnce(firstRead);
  }
  await selectCase();
  return { cache, request, post, readDetail, readHistory, list };
}

const box = () => screen.getByLabelText<HTMLTextAreaElement>("پیام");
const send = () =>
  fireEvent.click(screen.getByRole("button", { name: "ارسال پیام" }));
const edit = (value: string) => fireEvent.change(box(), { target: { value } });

it("opens public replies separately from internal notes on My Cases", async () => {
  await openCase();
  const note = await screen.findByLabelText("یادداشت داخلی");
  expect(await screen.findByLabelText("پیام")).not.toBe(note);
  expect(await screen.findByText(question.body)).toBeTruthy();
});

it("waits for current permission before showing cached conversation data", async () => {
  const current = deferred();
  const { readDetail, readHistory, post } = await openCase(
    detail,
    current.promise,
  );
  await waitFor(() => expect(readDetail).toHaveBeenCalledTimes(1));
  expect(screen.queryByLabelText("پیام")).toBeNull();
  expect(screen.queryByText(question.body)).toBeNull();
  expect(readHistory).not.toHaveBeenCalled();
  current.resolve(Response.json({ detail: "Case not found" }, { status: 404 }));
  await screen.findByText(/امکان ارسال پیام/);
  expect(screen.queryByLabelText("پیام")).toBeNull();
  expect(post).not.toHaveBeenCalled();
});

it("ignores a lower sequence number and keeps the newer conversation in order", async () => {
  const { cache, readHistory } = await openCase();
  await screen.findByLabelText("پیام");
  edit("در حال نوشتن");
  const key = [user.id, messages, 0];
  readHistory.mockResolvedValueOnce(Response.json([question, reply]));
  await act(async () => {
    await cache.invalidateQueries({ queryKey: key });
  });
  await screen.findByText(reply.body);
  readHistory.mockResolvedValueOnce(Response.json([question]));
  await act(async () => {
    await cache.invalidateQueries({ queryKey: key });
  });
  expect(cache.getQueryData(key)).toEqual([question, reply]);
  const list = screen.getByRole("list", { name: "تاریخچهٔ گفت‌وگو" });
  expect(list.children[0].textContent).toContain(question.body);
  expect(list.children[1].textContent).toContain(reply.body);
  expect(box().value).toBe("در حال نوشتن");
});

it("warns when a queue refresh removes the case without a local closure", async () => {
  const { cache, list, post } = await openCase();
  await screen.findByLabelText("پیام");
  edit(reply.body);
  list.mockImplementation(async () => Response.json([second]));
  await act(async () => {
    await cache.invalidateQueries({ queryKey: [user.id, apiPaths.cases] });
  });
  await screen.findByText(/امکان ارسال پیام/);
  expect(screen.queryByLabelText("پیام")).toBeNull();
  expect(screen.queryByText(/پرونده بدون تحویل بسته شد/)).toBeNull();
  expect(post).not.toHaveBeenCalled();
});

it("keeps a newer assignment when older case data arrives on refresh", async () => {
  const { cache, readDetail, post } = await openCase();
  await screen.findByLabelText("پیام");
  const key = [user.id, details];
  const stale = deferred();
  readDetail.mockReturnValueOnce(stale.promise);
  void cache.invalidateQueries({ queryKey: key });
  await waitFor(() => expect(readDetail).toHaveBeenCalledTimes(2));
  const changed = { ...detail, version: 7, operator: { ...user, id: 8 } };
  await act(async () => {
    cache.setQueryData(key, changed);
  });
  expect(await screen.findByText(/امکان ارسال پیام/)).toBeTruthy();
  expect(screen.queryByLabelText("پیام")).toBeNull();
  await act(async () => stale.resolve(Response.json(detail)));
  expect(screen.queryByLabelText("پیام")).toBeNull();
  expect(post).not.toHaveBeenCalled();
});

it("sends one trimmed public message with Enter and refreshes the active case", async () => {
  const { post, readDetail, readHistory, list, request } = await openCase();
  await screen.findByLabelText("پیام");
  const note = screen.getByLabelText("یادداشت داخلی");
  fireEvent.change(note, { target: { value: "پیش‌نویس داخلی" } });
  edit("  \n");
  fireEvent.keyDown(box(), { key: "Enter" });
  expect(
    screen.getByRole<HTMLButtonElement>("button", { name: "ارسال پیام" })
      .disabled,
  ).toBe(true);
  edit(" " + reply.body + " ");
  expect(fireEvent.keyDown(box(), { key: "Enter", shiftKey: true })).toBe(true);
  expect(post).not.toHaveBeenCalled();
  const ack = deferred();
  post.mockReturnValueOnce(ack.promise);
  fireEvent.keyDown(box(), { key: "Enter" });
  await screen.findByText("در حال ارسال…");
  fireEvent.keyDown(box(), { key: "Enter" });
  expect(post).toHaveBeenCalledTimes(1);
  const [init] = post.mock.calls[0];
  expect(new Headers(init.headers).get("Authorization")).toBe("Bearer session");
  expect(JSON.parse(String(init.body))).toEqual({
    body: reply.body,
    client_message_id: expect.stringMatching(
      /^[\da-f]{8}(?:-[\da-f]{4}){3}-[\da-f]{12}$/i,
    ),
  });
  readHistory.mockImplementation(async () => Response.json([question, reply]));
  readDetail.mockImplementation(async () =>
    Response.json({ ...detail, chat_version: 2 }),
  );
  ack.resolve(Response.json(reply));
  await screen.findByText(reply.body);
  await waitFor(() => expect(box().value).toBe(""));
  expect(screen.getByDisplayValue("پیش‌نویس داخلی")).toBe(note);
  expect(readHistory.mock.calls.length).toBeGreaterThan(1);
  expect(readDetail.mock.calls.length).toBeGreaterThan(1);
  expect(list.mock.calls.length).toBeGreaterThan(1);
  expect(
    request.mock.calls
      .filter(([, init]) => init?.method === "POST")
      .map(([url]) => url),
  ).toEqual([apiPaths.login, messages]);
});

it("retries an uncertain send with the same UUID and keeps a newer draft", async () => {
  const { post } = await openCase();
  await screen.findByLabelText("پیام");
  const ack = deferred();
  post
    .mockRejectedValueOnce(new TypeError("Offline"))
    .mockReturnValueOnce(ack.promise);
  edit(reply.body);
  send();
  await screen.findByText(/ارسال تأیید نشد/);
  expect(box().value).toBe(reply.body);
  send();
  await screen.findByText("در حال ارسال…");
  const sent = (i: number) =>
    JSON.parse(String(post.mock.calls[i][0].body)) as {
      client_message_id: string;
      body: string;
    };
  expect(sent(1)).toEqual(sent(0));
  edit("پیام بعدی");
  ack.resolve(Response.json(reply));
  await screen.findByRole("button", { name: "ارسال پیام" });
  expect(box().value).toBe("پیام بعدی");
  post.mockResolvedValueOnce(
    Response.json({ ...reply, id: 22, seq_no: 3, body: "پیام بعدی" }),
  );
  send();
  await waitFor(() => expect(box().value).toBe(""));
  expect(sent(2).client_message_id).not.toBe(sent(1).client_message_id);
});

it("handles array validation errors safely and refuses an unrelated acknowledgment", async () => {
  const { post } = await openCase();
  await screen.findByLabelText("پیام");
  post
    .mockResolvedValueOnce(
      Response.json(
        { detail: [{ msg: "invalid", input: "private-marker" }] },
        { status: 422 },
      ),
    )
    .mockResolvedValueOnce(Response.json(question));
  edit(reply.body);
  send();
  await screen.findByText(/متن یا شناسهٔ پیام معتبر نیست/);
  expect(screen.queryByText(/private-marker/)).toBeNull();
  expect(box().value).toBe(reply.body);
  send();
  await waitFor(() => expect(post).toHaveBeenCalledTimes(2));
  await screen.findByText(/ارسال تأیید نشد/);
  expect(box().value).toBe(reply.body);
});

it.each([
  { ...detail, operator: { ...user, id: 8 } },
  { ...detail, status: "closed" },
])(
  "does not enable sending from a stale My Cases row with detail %o",
  async (state) => {
    const { post } = await openCase(state);
    await screen.findByText(/امکان ارسال پیام/);
    expect(screen.queryByLabelText("پیام")).toBeNull();
    expect(post).not.toHaveBeenCalled();
  },
);

it.each([403, 404, 409])(
  "keeps the draft and rejects a late read after HTTP %i",
  async (status) => {
    const { post, readDetail, list, cache, request } = await openCase();
    await screen.findByLabelText("پیام");
    edit(reply.body);
    const stale = deferred();
    readDetail
      .mockReturnValueOnce(stale.promise)
      .mockImplementation(async () =>
        Response.json({ ...detail, version: 7, operator: { ...user, id: 8 } }),
      );
    void cache.invalidateQueries({ queryKey: [user.id, details] });
    await waitFor(() => expect(readDetail).toHaveBeenCalledTimes(2));
    const signal = request.mock.calls.filter(([url]) => url === details)[1][1]
      ?.signal;
    list.mockImplementation(async () => Response.json([second]));
    post.mockResolvedValueOnce(Response.json({ detail: "denied" }, { status }));
    send();
    await screen.findByText(/امکان ارسال پیام/);
    await waitFor(() =>
      expect(screen.queryByText(row.tracking_code)).toBeNull(),
    );
    expect(signal?.aborted).toBe(true);
    expect(screen.queryByLabelText("پیام")).toBeNull();
    await act(async () => stale.resolve(Response.json(detail)));
    expect(screen.queryByLabelText("پیام")).toBeNull();
    list.mockImplementation(async () => Response.json([row, second]));
    readDetail.mockImplementation(async () =>
      Response.json({ ...detail, version: 8 }),
    );
    await act(async () => {
      await cache.invalidateQueries({ queryKey: [user.id, apiPaths.cases] });
    });
    fireEvent.click(await screen.findByText(row.tracking_code));
    await screen.findByDisplayValue(reply.body);
    expect(post).toHaveBeenCalledTimes(1);
  },
);

it("refetches on a message conflict without losing the draft or the conversation", async () => {
  const { post, readDetail, readHistory } = await openCase();
  await screen.findByLabelText("پیام");
  post.mockResolvedValueOnce(
    Response.json({ detail: "Message ID conflict" }, { status: 409 }),
  );
  edit(reply.body);
  send();
  await waitFor(() => expect(readDetail.mock.calls.length).toBeGreaterThan(1));
  await waitFor(() => expect(readHistory.mock.calls.length).toBeGreaterThan(1));
  expect(await screen.findByText(/پیش‌نویس محفوظ است/)).toBeTruthy();
  expect(box().value).toBe(reply.body);
  expect(screen.getByText(question.body)).toBeTruthy();
});

it("aborts an old send on case change and ignores its late acknowledgment", async () => {
  const { post } = await openCase();
  await screen.findByLabelText("پیام");
  const ack = deferred();
  post.mockReturnValueOnce(ack.promise);
  edit(reply.body);
  send();
  await screen.findByText("در حال ارسال…");
  fireEvent.click(screen.getByText(second.tracking_code));
  await screen.findByLabelText("پیام");
  expect(post.mock.calls[0][0].signal?.aborted).toBe(true);
  expect(box().value).toBe("");
  edit("پیام پرونده دوم");
  await act(async () => ack.resolve(Response.json(reply)));
  expect(box().value).toBe("پیام پرونده دوم");
  fireEvent.click(screen.getByText(row.tracking_code));
  expect(await screen.findByDisplayValue(reply.body)).toBeTruthy();
});

it("restores an expired draft and its UUID only after the operator signs in again", async () => {
  const { post } = await openCase();
  await screen.findByLabelText("پیام");
  post
    .mockResolvedValueOnce(
      Response.json({ detail: "expired" }, { status: 401 }),
    )
    .mockResolvedValueOnce(Response.json(reply));
  edit(reply.body);
  send();
  await screen.findByLabelText("نام کاربری");
  expect(screen.queryByDisplayValue(reply.body)).toBeNull();
  signIn();
  await selectCase();
  await screen.findByDisplayValue(reply.body);
  expect(post).toHaveBeenCalledTimes(1);
  send();
  await waitFor(() => expect(box().value).toBe(""));
  expect(post.mock.calls[1][0].body).toBe(post.mock.calls[0][0].body);
});
