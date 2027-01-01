// @vitest-environment jsdom
import { useQueryClient, type QueryClient } from "@tanstack/react-query";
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
import { ApiProvider } from "../../api/ApiProvider";
import { apiPaths } from "../../api/paths";
import { createDraftStore, DraftContext } from "../accounts/drafts";
import { OperatorPanel } from "./OperatorPanel";

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

const user = { id: 7, display_name: "الف", role: "operator" as const };
const target = { id: 8, display_name: "بهرام" };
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
  chat_version: 2,
};
const receipt = { case_id: row.id, status: row.status, operator_id: target.id };
const mine = apiPaths.cases + "?status=in_progress&mine=true";
const button = (name: string) => screen.getByRole("button", { name });
const click = (name: string) => fireEvent.click(button(name));
const select = async () => {
  const box = await screen.findByRole("combobox", { name: "کارشناس مقصد" });
  fireEvent.change(box, { target: { value: String(target.id) } });
};
function deferred() {
  let resolve!: (value: Response) => void;
  const promise = new Promise<Response>((done) => {
    resolve = done;
  });
  return { resolve, promise };
}

async function openPanel({ open = true } = {}) {
  const signal = new AbortController().signal;
  const reauthenticate = vi.fn();
  const post = vi.fn<(options: RequestInit) => Promise<Response>>();
  const list = vi.fn(async () => Response.json([row]));
  const readDetail = vi.fn(async () => Response.json(detail));
  const targets = vi.fn(async () => Response.json([target]));
  vi.stubGlobal(
    "fetch",
    vi.fn<typeof fetch>(async (url, init) => {
      if (url === mine) return list();
      if (url === apiPaths.caseDetail(row.id)) return readDetail();
      if (url === apiPaths.messages(row.id) + "?after=0")
        return Response.json([]);
      if (url === apiPaths.operators && init?.method === "GET")
        return targets();
      if (url === apiPaths.transfer(row.id) && init?.method === "POST")
        return post(init);
      if (String(url).startsWith(apiPaths.cases + "?"))
        return Response.json([]);
      throw new Error("Unexpected request");
    }),
  );
  let cache!: QueryClient;
  function Observe() {
    const client = useQueryClient();
    useEffect(() => {
      cache = client;
    }, [client]);
    return null;
  }
  render(
    <DraftContext.Provider
      value={{ user, signal, store: createDraftStore(), reauthenticate }}
    >
      <Observe />
      <OperatorPanel
        accountId={user.id}
        token="synthetic"
        sessionSignal={signal}
        onReauthenticate={reauthenticate}
        renderSelectedCase={() => <p>یادداشت داخلی</p>}
      />
    </DraftContext.Provider>,
    { wrapper: ApiProvider },
  );
  expect(screen.queryByRole("button", { name: "انتقال پرونده" })).toBeNull();
  click("پرونده‌های من");
  fireEvent.click(await screen.findByText(row.tracking_code));
  await screen.findByLabelText("پیام");
  expect(targets).not.toHaveBeenCalled();
  if (open) click("انتقال پرونده");
  return { cache, post, list, readDetail, targets, reauthenticate };
}

it("confirms once, revokes locally before list refresh and keeps feedback after removal", async () => {
  const { cache, post, list } = await openPanel();
  const other = [target.id, apiPaths.cases, "status=in_progress&mine=true"];
  const events = [user.id, apiPaths.events(row.id)];
  const review = [user.id, apiPaths.reserveItem(9), "review", row.id];
  const item = [user.id, apiPaths.item(9)];
  cache.setQueryData(other, [row]);
  cache.setQueryData(events, []);
  cache.setQueryData(review, { version: 2 });
  cache.setQueryData(item, { active_reservation: { case_id: row.id } });
  const write = deferred(),
    refresh = deferred();
  post.mockReturnValueOnce(write.promise);
  list.mockReturnValueOnce(refresh.promise);
  await screen.findByRole("option", { name: target.display_name });
  expect(button("تأیید انتقال").hasAttribute("disabled")).toBe(true);
  await select();
  expect(post).not.toHaveBeenCalled();
  const confirm = button("تأیید انتقال");
  fireEvent.click(confirm);
  fireEvent.click(confirm);
  await screen.findByText(/در حال انتقال/);
  expect(post).toHaveBeenCalledTimes(1);
  const options = post.mock.calls[0][0];
  expect(JSON.parse(String(options.body))).toEqual({
    operator_id: 8,
    version: 6,
  });
  const headers = new Headers(options.headers);
  expect(headers.get("Authorization")).toBe("Bearer synthetic");
  expect(headers.get("Idempotency-Key")).toMatch(/^[a-f0-9-]{36}$/);
  write.resolve(Response.json(receipt));
  await screen.findByText(/پرونده منتقل شد/);
  expect(screen.queryByLabelText("پیام")).toBeNull();
  expect(screen.getByText("یادداشت داخلی")).toBeTruthy();
  expect(list).toHaveBeenCalledTimes(2);
  expect(cache.getQueryState(other)?.isInvalidated).toBe(false);
  for (const key of [events, review, item])
    expect(cache.getQueryState(key)?.isInvalidated).toBe(true);
  refresh.resolve(Response.json([]));
  await screen.findByText("پرونده‌ای پیدا نشد.");
  expect(screen.getByText(/پرونده منتقل شد/)).toBeTruthy();
  expect(screen.queryByText(/امکان ارسال پیام/)).toBeNull();
  expect(screen.getByText("یادداشت داخلی")).toBeTruthy();
});

it("loads targets on demand and allows recovery from an unavailable list", async () => {
  const { targets, post } = await openPanel({ open: false });
  const read = deferred();
  targets
    .mockReturnValueOnce(read.promise)
    .mockResolvedValueOnce(Response.json([]));
  click("انتقال پرونده");
  await screen.findByText(/در حال دریافت کارشناسان/);
  read.resolve(Response.json({ detail: "Unavailable" }, { status: 503 }));
  await screen.findByText(/دریافت فهرست کارشناسان انجام نشد/);
  click("تلاش دوباره");
  await screen.findByText(/کارشناس دیگری برای انتقال/);
  expect(screen.queryByRole("button", { name: "تأیید انتقال" })).toBeNull();
  expect(post).not.toHaveBeenCalled();
  click("بستن فرم انتقال");
  expect(document.activeElement).toBe(button("انتقال پرونده"));
});

it("retries an ambiguous outcome with the same intent after the queue removes the case", async () => {
  const { cache, list, post } = await openPanel();
  const sent = (index: number) => post.mock.calls[index][0];
  post
    .mockRejectedValueOnce(new TypeError("Connection lost"))
    .mockResolvedValueOnce(Response.json(receipt));
  await select();
  click("تأیید انتقال");
  await screen.findByText(/نتیجهٔ انتقال مشخص نیست/);
  list.mockResolvedValue(Response.json([]));
  await act(async () => {
    await cache.invalidateQueries({ queryKey: [user.id, apiPaths.cases] });
  });
  await screen.findByText("پرونده‌ای پیدا نشد.");
  click("بررسی دوبارهٔ انتقال");
  await screen.findByText(/پرونده منتقل شد/);
  expect(post).toHaveBeenCalledTimes(2);
  expect(sent(1).body).toBe(sent(0).body);
  expect(new Headers(sent(1).headers).get("Idempotency-Key")).toBe(
    new Headers(sent(0).headers).get("Idempotency-Key"),
  );
});

it("requires a fresh confirmation after a stale version", async () => {
  const { post, list, readDetail } = await openPanel();
  const fail = deferred();
  post
    .mockReturnValueOnce(fail.promise)
    .mockResolvedValueOnce(Response.json(receipt));
  await select();
  click("تأیید انتقال");
  readDetail.mockResolvedValue(Response.json({ ...detail, version: 7 }));
  fail.resolve(
    Response.json({ detail: "Case version conflict" }, { status: 409 }),
  );
  await screen.findByText(/انتقال با اطلاعات فعلی انجام نشد/);
  expect(post).toHaveBeenCalledTimes(1);
  expect(readDetail.mock.calls.length).toBeGreaterThan(1);
  expect(list.mock.calls.length).toBeGreaterThan(1);
  await waitFor(() =>
    expect(button("تأیید انتقال").hasAttribute("disabled")).toBe(false),
  );
  click("تأیید انتقال");
  await screen.findByText(/پرونده منتقل شد/);
  const [first, second] = post.mock.calls.map(([options]) => options);
  expect(JSON.parse(String(second.body))).toEqual({
    operator_id: target.id,
    version: 7,
  });
  expect(new Headers(second.headers).get("Idempotency-Key")).not.toBe(
    new Headers(first.headers).get("Idempotency-Key"),
  );
});
