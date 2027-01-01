// @vitest-environment jsdom
import { useQueryClient } from "@tanstack/react-query";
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
import { OperatorPanel } from "../operations/OperatorPanel";

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

const event = {
  id: 11,
  case_id: 1,
  kind: "reserved",
  occurred_at: "2026-01-10T10:00:00Z",
  actor: { id: 7, role: "operator", display_name: "مینا" },
  new_operator: null,
  reservation_id: 42,
  reason: "تطابق مشخصات کیف",
};
const toggle = () => screen.getByRole("button", { name: "تاریخچهٔ عملیات" });

async function setup() {
  const read = vi.fn<typeof fetch>();
  const session = new AbortController();
  const reauthenticate = vi.fn();
  vi.stubGlobal("fetch", (path: string, init: RequestInit) => {
    if (path === apiPaths.cases + "?status=waiting") {
      return Promise.resolve(
        Response.json(
          [1, 2].map((id) => ({
            id,
            tracking_code: "C-0" + id,
            status: "waiting",
            kind: "bag",
            assignee: null,
          })),
        ),
      );
    }
    return read(path, init);
  });
  function Panel({ accountId }: { accountId: number }) {
    const client = useQueryClient();
    return (
      <>
        <OperatorPanel
          accountId={accountId}
          token={"session-" + accountId}
          sessionSignal={session.signal}
          onReauthenticate={reauthenticate}
        />
        <button
          onClick={() =>
            void client.invalidateQueries({
              queryKey: [accountId, apiPaths.events(1)],
              exact: true,
            })
          }
        >
          Refresh
        </button>
      </>
    );
  }
  const { rerender } = render(<Panel accountId={7} />, {
    wrapper: ApiProvider,
  });
  fireEvent.click(await screen.findByText("C-01"));
  return {
    read,
    session,
    reauthenticate,
    switchAccount: () => rerender(<Panel accountId={8} />),
  };
}

it("aborts the previous case read and ignores late responses when switching cases", async () => {
  const { read } = await setup();
  let finish!: (response: Response) => void;
  read
    .mockReturnValueOnce(
      new Promise((resolve) => {
        finish = resolve;
      }),
    )
    .mockResolvedValueOnce(Response.json([]));
  fireEvent.click(toggle());
  await screen.findByText("در حال دریافت تاریخچه…");
  fireEvent.click(screen.getByText("C-02"));
  expect(read.mock.calls[0][1]?.signal?.aborted).toBe(true);
  expect(toggle().getAttribute("aria-expanded")).toBe("false");
  fireEvent.click(toggle());
  await screen.findByText("هنوز عملیاتی ثبت نشده است.");
  await act(async () => finish(Response.json([event])));
  expect(screen.queryByText(event.reason)).toBeNull();
  expect(read.mock.calls.map(([url]) => url)).toEqual([
    apiPaths.events(1),
    apiPaths.events(2),
  ]);
});

it("ignores even a late 401 after the operator session ends", async () => {
  const { read, session, reauthenticate } = await setup();
  let finish!: (response: Response) => void;
  read.mockReturnValueOnce(
    new Promise((resolve) => {
      finish = resolve;
    }),
  );
  fireEvent.click(toggle());
  await screen.findByText("در حال دریافت تاریخچه…");
  session.abort();
  expect(read.mock.calls[0][1]?.signal?.aborted).toBe(true);
  await act(async () => finish(Response.json({}, { status: 401 })));
  expect(reauthenticate).not.toHaveBeenCalled();
});

it("loads on demand and renders the ordered actors, transfer, time and private reasons", async () => {
  const { read } = await setup();
  expect(read).not.toHaveBeenCalled();
  const assigned = { id: 8, role: "operator", display_name: "رضا" };
  const base = { ...event, reason: null, reservation_id: null };
  read.mockResolvedValueOnce(
    Response.json([
      {
        ...base,
        id: 1,
        kind: "opened",
        actor: { id: 3, role: "passenger", display_name: "مریم" },
      },
      { ...base, id: 2, kind: "operator_requested" },
      { ...base, id: 3, kind: "accepted", new_operator: event.actor },
      { ...base, id: 4, kind: "transferred", new_operator: assigned },
      event,
      { ...event, id: 12, kind: "cancelled", reason: "تفاوت رنگ کیف" },
      { ...base, id: 13, kind: "closed", reason: "انصراف مسافر" },
    ]),
  );
  fireEvent.click(toggle());
  const list = await screen.findByRole("list", { name: "رویدادهای پرونده" });
  const rows = within(list).getAllByRole("listitem");
  const titles = [
    "ثبت پرونده",
    "درخواست کارشناس",
    "پذیرش پرونده",
    "واگذاری پرونده",
    "رزرو وسیله",
    "لغو رزرو",
    "بستن پرونده بدون تحویل",
  ];
  expect(rows).toHaveLength(titles.length);
  rows.forEach((row, index) =>
    expect(within(row).getByText(titles[index])).toBeTruthy(),
  );
  expect(rows[0].textContent).toContain("مریم");
  expect(rows[3].textContent).toContain("از مینا به رضا");
  expect(rows[4].querySelector("time")?.dateTime).toBe(event.occurred_at);
  expect(rows[4].textContent).toContain("۴۲");
  expect(within(rows[4]).getByText(event.reason)).toBeTruthy();
  expect(within(rows[5]).getByText("تفاوت رنگ کیف")).toBeTruthy();
  expect(within(rows[6]).getByText("انصراف مسافر")).toBeTruthy();
  const [path, init] = read.mock.calls[0];
  expect(path).toBe(apiPaths.events(1));
  expect(init?.method).toBe("GET");
  expect(new Headers(init?.headers).get("Authorization")).toBe(
    "Bearer session-7",
  );
  fireEvent.click(toggle());
  expect(screen.queryByText(event.reason)).toBeNull();
});

it("refreshes the existing list on the same key used by reservation mutations", async () => {
  const { read } = await setup();
  read
    .mockResolvedValueOnce(Response.json([event]))
    .mockResolvedValueOnce(
      Response.json([
        event,
        { ...event, id: 12, kind: "delivered", reason: null },
      ]),
    );
  fireEvent.click(toggle());
  await screen.findByText(event.reason);
  fireEvent.click(screen.getByText("Refresh"));
  await screen.findByText("تحویل وسیله");
  expect(screen.getAllByText(event.reason)).toHaveLength(1);
});

it.each([403, 404])(
  "hides old reasons if a refresh returns %i",
  async (status) => {
    const { read } = await setup();
    read
      .mockResolvedValueOnce(Response.json([event]))
      .mockResolvedValueOnce(Response.json({ detail: "internal" }, { status }));
    fireEvent.click(toggle());
    await screen.findByText(event.reason);
    fireEvent.click(screen.getByText("Refresh"));
    expect((await screen.findByRole("alert")).textContent).toMatch(
      /در دسترس|دسترسی/,
    );
    expect(screen.queryByText(event.reason)).toBeNull();
    expect(screen.queryByText(/internal/)).toBeNull();
  },
);

it("rejects another case's data and allows retry after a network outage", async () => {
  const { read } = await setup();
  read
    .mockResolvedValueOnce(Response.json([{ ...event, case_id: 2 }]))
    .mockRejectedValueOnce(new TypeError("offline"))
    .mockResolvedValueOnce(Response.json([]));
  fireEvent.click(toggle());
  for (let attempt = 0; attempt < 2; attempt++) {
    const retry = await screen.findByRole("button", { name: "تلاش دوباره" });
    expect(screen.queryByText(event.reason)).toBeNull();
    fireEvent.click(retry);
  }
  await screen.findByText("هنوز عملیاتی ثبت نشده است.");
});

it("drops private data on account change and requests login for an expired session", async () => {
  const { read, switchAccount, reauthenticate } = await setup();
  read
    .mockResolvedValueOnce(Response.json([event]))
    .mockResolvedValueOnce(Response.json({}, { status: 401 }));
  fireEvent.click(toggle());
  await screen.findByText(event.reason);
  switchAccount();
  fireEvent.click(await screen.findByText("C-01"));
  expect(screen.queryByText(event.reason)).toBeNull();
  fireEvent.click(toggle());
  await screen.findByRole("alert");
  expect(reauthenticate).toHaveBeenCalledOnce();
  expect(new Headers(read.mock.calls[1][1]?.headers).get("Authorization")).toBe(
    "Bearer session-8",
  );
});
