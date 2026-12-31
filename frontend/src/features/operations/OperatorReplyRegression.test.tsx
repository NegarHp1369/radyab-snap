// @vitest-environment jsdom
import { useQueryClient, type QueryClient } from "@tanstack/react-query";
import {
  act,
  cleanup,
  fireEvent,
  render,
  screen,
  waitFor,
  within,
} from "@testing-library/react";
import { useEffect } from "react";
import { afterEach, expect, it, vi } from "vitest";
import { ApiProvider } from "../../api/ApiProvider";
import { apiPaths } from "../../api/paths";
import { createDraftStore, DraftContext } from "../accounts/drafts";
import { OperatorPanel } from "./OperatorPanel";

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

const user = { id: 7, role: "operator" as const, display_name: "کارشناس" };
const row = {
  id: 42,
  tracking_code: "C-42",
  kind: "keys",
  status: "in_progress",
  assignee: user.display_name,
};
const detail = {
  case_id: row.id,
  operator: user,
  status: row.status,
  version: 6,
  chat_version: 4,
};
const detailPath = apiPaths.caseDetail(row.id);
const messages = apiPaths.messages(row.id);
const mine = apiPaths.cases + "?status=in_progress&mine=true";
const reply = {
  id: 12,
  seq_no: 2,
  body: "پاسخ من",
  sender: "operator",
  status: "complete",
  created_at: "2026-01-01T10:00:00Z",
};
const question = {
  ...reply,
  id: 11,
  seq_no: 1,
  sender: "passenger",
  body: "سؤال مسافر",
};
const unavailable = /امکان ارسال پیام/;
const newMessage = /ارسال به‌عنوان پیام جدید/;
const box = () => screen.getByLabelText<HTMLTextAreaElement>("پیام");
const edit = (value: string) => fireEvent.change(box(), { target: { value } });
const click = (name: string | RegExp) =>
  fireEvent.click(screen.getByRole("button", { name }));
const send = () => click("ارسال پیام");

function deferred() {
  let resolve!: (r: Response) => void;
  const promise = new Promise<Response>((done) => {
    resolve = done;
  });
  return { promise, resolve };
}

async function openPanel() {
  const signal = new AbortController().signal;
  const store = createDraftStore();
  const reauthenticate = vi.fn();
  const post = vi.fn<(init: RequestInit) => Promise<Response>>();
  const readDetail = vi.fn<(signal?: AbortSignal | null) => Promise<Response>>(
    async () => Response.json(detail),
  );
  const list = vi.fn(async () => Response.json([row]));
  const history = vi.fn(async () => Response.json([question]));
  vi.stubGlobal(
    "fetch",
    vi.fn<typeof fetch>(async (url, init) => {
      if (url === mine) return list();
      if (url === detailPath) return readDetail(init?.signal);
      if (url === messages + "?after=0") return history();
      if (url === messages && init?.method === "POST") return post(init);
      if (String(url).startsWith(apiPaths.cases + "?"))
        return Response.json([]);
      throw new Error("Unexpected request");
    }),
  );
  let cache!: QueryClient;
  function ObserveCache() {
    const client = useQueryClient();
    useEffect(() => {
      cache = client;
    }, [client]);
    return null;
  }
  render(
    <DraftContext.Provider value={{ user, signal, store, reauthenticate }}>
      <ObserveCache />
      <OperatorPanel
        accountId={user.id}
        token="synthetic"
        sessionSignal={signal}
        onReauthenticate={reauthenticate}
      />
    </DraftContext.Provider>,
    { wrapper: ApiProvider },
  );
  click("پرونده‌های من");
  fireEvent.click(await screen.findByText(row.tracking_code));
  await screen.findByLabelText("پیام");
  const refresh = (path: string) =>
    act(async () => {
      await cache.invalidateQueries({ queryKey: [user.id, path] });
    });
  const sent = (index: number) =>
    JSON.parse(String(post.mock.calls[index][0].body)) as {
      client_message_id: string;
      body: string;
    };
  return { cache, refresh, post, sent, readDetail, list, history };
}

it("reuses the uncertain ID after cosmetic edits and starts fresh after acknowledgment", async () => {
  const { post, sent } = await openPanel();
  post
    .mockRejectedValueOnce(new TypeError("Lost response"))
    .mockResolvedValueOnce(Response.json(reply))
    .mockResolvedValueOnce(Response.json({ ...reply, id: 13, seq_no: 3 }));
  edit(reply.body);
  send();
  await screen.findByText(/ارسال تأیید نشد/);
  expect(screen.queryByRole("button", { name: newMessage })).toBeNull();
  edit("  " + reply.body + "\n");
  send();
  await waitFor(() => expect(box().value).toBe(""));
  expect(sent(0).body).toBe(reply.body);
  expect(sent(1)).toEqual(sent(0));
  edit(reply.body);
  send();
  await waitFor(() => expect(box().value).toBe(""));
  expect(sent(2).client_message_id).not.toBe(sent(0).client_message_id);
});

it("keeps an in-flight ID through whitespace edits and case reselection", async () => {
  const { post, sent } = await openPanel();
  const lost = deferred();
  post
    .mockReturnValueOnce(lost.promise)
    .mockResolvedValueOnce(Response.json(reply));
  edit(reply.body);
  send();
  await screen.findByText("در حال ارسال…");
  edit(reply.body + " ");
  fireEvent.click(screen.getByText(row.tracking_code));
  await act(async () => lost.resolve(Response.json(reply)));
  fireEvent.click(screen.getByText(row.tracking_code));
  await screen.findByLabelText("پیام");
  expect(box().value).toBe(reply.body + " ");
  send();
  await waitFor(() => expect(box().value).toBe(""));
  expect(sent(1)).toEqual(sent(0));
});

it("uses a new ID when an uncertain reply is substantively changed", async () => {
  const { post, sent } = await openPanel();
  post
    .mockRejectedValueOnce(new TypeError("Lost response"))
    .mockResolvedValueOnce(Response.json(reply));
  edit("متن قبلی");
  send();
  await screen.findByText(/ارسال تأیید نشد/);
  edit(reply.body);
  send();
  await waitFor(() => expect(box().value).toBe(""));
  expect(sent(1).client_message_id).not.toBe(sent(0).client_message_id);
});

it.each(["post", "detail"])(
  "explains a server removal before the pending %s finishes",
  async (source) => {
    const { post, readDetail, cache, list, refresh } = await openPanel();
    const late = deferred();
    edit(reply.body);
    if (source === "post") {
      post.mockReturnValueOnce(late.promise);
      send();
      await screen.findByText("در حال ارسال…");
    } else {
      readDetail.mockReturnValueOnce(late.promise);
      void cache.invalidateQueries({ queryKey: [user.id, detailPath] });
      await waitFor(() => expect(readDetail).toHaveBeenCalledTimes(2));
    }
    list.mockResolvedValueOnce(Response.json([]));
    await refresh(apiPaths.cases);
    await screen.findByText("پرونده‌ای پیدا نشد.");
    expect(screen.queryByLabelText("پیام")).toBeNull();
    expect(await screen.findByRole("alert")).toHaveProperty(
      "textContent",
      expect.stringMatching(unavailable),
    );
    await act(async () =>
      late.resolve(
        Response.json({ detail: "Case not found" }, { status: 404 }),
      ),
    );
    expect(screen.getByText(unavailable)).toBeTruthy();
    await refresh(apiPaths.cases);
    fireEvent.click(await screen.findByText(row.tracking_code));
    await screen.findByDisplayValue(reply.body);
    expect(screen.queryByText(unavailable)).toBeNull();
  },
);

it.each(["close", "tab", "search", "kind"])(
  "does not claim permission loss after an intentional %s change",
  async (target) => {
    const { post } = await openPanel();
    const late = deferred();
    post.mockReturnValueOnce(late.promise);
    edit(reply.body);
    send();
    await screen.findByText("در حال ارسال…");
    if (target === "close")
      fireEvent.click(screen.getByText(row.tracking_code));
    if (target === "tab") click("بسته‌شده");
    if (target === "search")
      fireEvent.change(screen.getByRole("searchbox"), {
        target: { value: "C-99" },
      });
    if (target === "kind")
      fireEvent.change(screen.getByRole("combobox"), {
        target: { value: "bag" },
      });
    await act(async () =>
      late.resolve(
        Response.json({ detail: "Case not found" }, { status: 404 }),
      ),
    );
    expect(screen.queryByLabelText("پیام")).toBeNull();
    expect(screen.queryByText(unavailable)).toBeNull();
  },
);

it("offers an explicit new send only after an ID conflict and a fresh permission check", async () => {
  const { post, sent, readDetail } = await openPanel();
  const check = deferred();
  readDetail.mockReturnValueOnce(check.promise);
  post
    .mockResolvedValueOnce(
      Response.json({ detail: "Message ID conflict" }, { status: 409 }),
    )
    .mockRejectedValueOnce(new TypeError("Lost second response"))
    .mockResolvedValueOnce(Response.json(reply));
  edit(reply.body);
  send();
  await waitFor(() => expect(readDetail).toHaveBeenCalledTimes(2));
  expect(screen.queryByRole("button", { name: newMessage })).toBeNull();
  check.resolve(Response.json(detail));
  await screen.findByText(/این شناسه.*پیام دیگری/);
  expect(screen.queryByText(/در حال پردازش/)).toBeNull();
  expect(box().value).toBe(reply.body);
  expect(post).toHaveBeenCalledTimes(1);
  click(newMessage);
  await screen.findByText(/ارسال تأیید نشد/);
  expect(sent(1).client_message_id).not.toBe(sent(0).client_message_id);
  expect(sent(1).body).toBe(reply.body);
  expect(screen.queryByRole("button", { name: newMessage })).toBeNull();
  send();
  await waitFor(() => expect(box().value).toBe(""));
  expect(sent(2)).toEqual(sent(1));
});

it("never offers a new ID if the conflict recheck denies permission", async () => {
  const { post, readDetail } = await openPanel();
  post.mockResolvedValueOnce(
    Response.json({ detail: "Message ID conflict" }, { status: 409 }),
  );
  readDetail.mockResolvedValueOnce(
    Response.json({ ...detail, version: 7, operator: { ...user, id: 9 } }),
  );
  edit(reply.body);
  send();
  await screen.findByText(unavailable);
  expect(screen.queryByRole("button", { name: newMessage })).toBeNull();
  expect(post).toHaveBeenCalledTimes(1);
});

it("retains the ID and normal retry path for an unrelated 409", async () => {
  const { post, sent } = await openPanel();
  post
    .mockResolvedValueOnce(
      Response.json({ detail: "Case is not writable" }, { status: 409 }),
    )
    .mockResolvedValueOnce(Response.json(reply));
  edit(reply.body);
  send();
  await screen.findByText(/پیش‌نویس محفوظ است/);
  expect(screen.queryByRole("button", { name: newMessage })).toBeNull();
  send();
  await waitFor(() => expect(box().value).toBe(""));
  expect(sent(1)).toEqual(sent(0));
});

it.each(["version", "chat_version"] as const)(
  "rejects an older %s without relying on cancellation or unmount",
  async (field) => {
    const { readDetail, cache } = await openPanel();
    const key = [user.id, detailPath];
    const region = screen.getByRole("region", { name: "گفت‌وگو با مسافر" });
    const late = deferred();
    readDetail.mockReturnValueOnce(late.promise);
    const inFlight = cache.invalidateQueries({ queryKey: key });
    await waitFor(() => expect(readDetail).toHaveBeenCalledTimes(2));
    const signal = readDetail.mock.calls[1][0];
    const newer = { ...detail, [field]: detail[field] + 1 };
    await act(async () => {
      cache.setQueryData(key, newer);
    });
    expect(box()).toBeTruthy();
    await act(async () => {
      late.resolve(Response.json(detail));
      await inFlight;
    });
    expect(signal?.aborted).toBe(false);
    expect(screen.getByRole("region", { name: "گفت‌وگو با مسافر" })).toBe(
      region,
    );
    expect(cache.getQueryData(key)).toEqual(newer);
  },
);

it("announces a confirmed send without moving focus or clearing the next draft", async () => {
  const { post } = await openPanel();
  const ack = deferred();
  post.mockReturnValueOnce(ack.promise);
  box().focus();
  edit(reply.body);
  fireEvent.keyDown(box(), { key: "Enter" });
  await screen.findByText("در حال ارسال…");
  edit("بعدی");
  ack.resolve(Response.json(reply));
  const region = screen.getByRole("region", { name: "گفت‌وگو با مسافر" });
  await waitFor(() =>
    expect(within(region).getByRole("status").textContent).toMatch(
      /پیام.*ارسال شد/,
    ),
  );
  expect(document.activeElement).toBe(box());
  expect(box().value).toBe("بعدی");
});

it("announces only new arrivals and keeps the reader's place in the history", async () => {
  const { history, refresh } = await openPanel();
  const log = screen.getByRole("list", { name: "تاریخچهٔ گفت‌وگو" });
  log.scrollTop = 9;
  box().focus();
  expect(screen.queryByText(/پیام جدید/)).toBeNull();
  const incoming = { ...question, id: 13, seq_no: 2, body: "پیام بعدی مسافر" };
  history.mockImplementation(async () => Response.json([question, incoming]));
  await refresh(messages);
  await screen.findByText(incoming.body);
  const region = screen.getByRole("region", { name: "گفت‌وگو با مسافر" });
  const status = within(region).getByRole("status");
  expect(status.textContent).toMatch(/پیام جدید.*مسافر/);
  expect(status.textContent).not.toContain(incoming.body);
  await refresh(messages);
  expect(screen.getByRole("list", { name: "تاریخچهٔ گفت‌وگو" })).toBe(log);
  expect(log.scrollTop).toBe(9);
  expect(document.activeElement).toBe(box());
});
