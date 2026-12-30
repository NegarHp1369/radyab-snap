// @vitest-environment jsdom
import {
  act,
  cleanup,
  fireEvent,
  render,
  screen,
  waitFor,
} from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { useQueryClient } from "@tanstack/react-query";
import { ApiProvider } from "../../api/ApiProvider";
import { OperatorPanel } from "./OperatorPanel";

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

function setup() {
  const request = vi.fn<typeof fetch>();
  vi.stubGlobal("fetch", request);
  const onSelect = vi.fn();
  const onReauthenticate = vi.fn();
  const panel = (accountId = 1) => (
    <OperatorPanel
      accountId={accountId}
      token={"test-" + accountId}
      sessionSignal={new AbortController().signal}
      onReauthenticate={onReauthenticate}
      onSelect={onSelect}
    />
  );
  return { request, onSelect, onReauthenticate, panel };
}
function row(id: number, status = "waiting") {
  return {
    id,
    status,
    tracking_code: "C-" + id,
    kind: id === 2 ? "phone" : "wallet",
    assignee: status === "waiting" ? null : "آزمایشی",
  };
}
function click(name: string) {
  fireEvent.click(screen.getByRole("button", { name }));
}
function search(value: string) {
  fireEvent.change(screen.getByRole("searchbox"), { target: { value } });
}

it("lists each queue and passes selected IDs to the consumer", async () => {
  const { request, onSelect, panel } = setup();
  request
    .mockResolvedValueOnce(Response.json([row(1)]))
    .mockResolvedValueOnce(Response.json([row(2, "in_progress")]))
    .mockResolvedValueOnce(Response.json([row(3, "closed")]));
  render(panel(), { wrapper: ApiProvider });
  expect(screen.getByRole("status").textContent).toContain("در حال دریافت");
  fireEvent.click(await screen.findByText("C-1"));
  expect(onSelect).toHaveBeenLastCalledWith(1);
  click("پرونده‌های من");
  expect(onSelect).toHaveBeenLastCalledWith(null);
  await screen.findByText("C-2");
  expect(screen.getByText("آزمایشی")).toBeTruthy();
  click("بسته‌شده");
  await screen.findByText("C-3");
  expect(request.mock.calls.map(([url]) => url)).toEqual([
    "/api/v1/cases?status=waiting",
    "/api/v1/cases?status=in_progress&mine=true",
    "/api/v1/cases?status=closed",
  ]);
});

it("combines encoded search and local type filtering and clears both", async () => {
  const { request, panel } = setup();
  request.mockImplementation(async () => Response.json([row(1), row(2)]));
  render(panel(), { wrapper: ApiProvider });
  await screen.findByText("C-1");
  fireEvent.change(screen.getByRole("combobox"), {
    target: { value: "phone" },
  });
  expect(screen.queryByText("C-1")).toBeNull();
  expect(request).toHaveBeenCalledTimes(1);
  search(" A&B ");
  await screen.findByText("C-2");
  expect(request.mock.calls[1][0]).toBe("/api/v1/cases?status=waiting&q=A%26B");
  expect(screen.queryByText("C-1")).toBeNull();
  click("پاک کردن فیلترها");
  await screen.findByText("C-1");
  expect(request.mock.calls[2][0]).toBe("/api/v1/cases?status=waiting");
});

it("retries a failed request and shows empty results", async () => {
  const { request, panel } = setup();
  request
    .mockRejectedValueOnce(new TypeError("offline"))
    .mockResolvedValueOnce(Response.json([]));
  render(panel(), { wrapper: ApiProvider });
  await screen.findByRole("alert");
  click("تلاش دوباره");
  await screen.findByText("پرونده‌ای پیدا نشد.");
});

it.each(["account", "tab", "search"])(
  "ignores a late response after changing %s",
  async (change) => {
    const { request, panel } = setup();
    let resolve!: (value: Response) => void;
    request
      .mockReturnValueOnce(
        new Promise<Response>((done) => {
          resolve = done;
        }),
      )
      .mockResolvedValueOnce(Response.json([row(2)]));
    const view = render(panel(), { wrapper: ApiProvider });
    if (change === "account") view.rerender(panel(2));
    if (change === "tab") click("پرونده‌های من");
    if (change === "search") search("C-2");
    await screen.findByText("C-2");
    expect(request.mock.calls[0][1]?.signal?.aborted).toBe(true);
    await act(async () => resolve(Response.json([row(1)])));
    expect(screen.queryByText("C-1")).toBeNull();
    expect(screen.getByText("C-2")).toBeTruthy();
  },
);

it.each(["account", "tab", "search"])(
  "hides previously displayed private data while switching %s",
  async (change) => {
    const { request, panel } = setup();
    let finish!: (response: Response) => void;
    const first = { ...row(1, "in_progress"), assignee: "کارشناس اول" };
    request
      .mockResolvedValueOnce(Response.json([]))
      .mockResolvedValueOnce(Response.json([first]))
      .mockResolvedValueOnce(Response.json([first]))
      .mockReturnValueOnce(
        new Promise((done) => {
          finish = done;
        }),
      );
    const view = render(panel(), { wrapper: ApiProvider });
    await screen.findByText("پرونده‌ای پیدا نشد.");
    click("پرونده‌های من");
    await screen.findByText("C-1");
    search("C-1");
    await waitFor(() => expect(request).toHaveBeenCalledTimes(3));
    fireEvent.change(screen.getByRole("combobox"), {
      target: { value: "wallet" },
    });
    fireEvent.click(await screen.findByText("C-1"));
    expect(screen.getByText("کارشناس اول")).toBeTruthy();
    if (change === "account") view.rerender(panel(2));
    if (change === "tab") click("بسته‌شده");
    if (change === "search") search("C-");
    expect(screen.getByRole("status").textContent).toContain("در حال دریافت");
    expect(screen.queryByText("C-1")).toBeNull();
    expect(screen.queryByText("کارشناس اول")).toBeNull();
    expect(screen.queryByRole("list")).toBeNull();
    if (change === "account") {
      expect(screen.getByRole<HTMLInputElement>("searchbox").value).toBe("");
      expect(screen.getByRole<HTMLSelectElement>("combobox").value).toBe("");
      expect(
        screen
          .getByRole("button", { name: "در انتظار" })
          .getAttribute("aria-pressed"),
      ).toBe("true");
    }
    await waitFor(() => expect(request).toHaveBeenCalledTimes(4));
    if (change === "account")
      expect(
        new Headers(request.mock.calls[3][1]?.headers).get("Authorization"),
      ).toBe("Bearer test-2");
    finish(
      Response.json([
        {
          ...row(
            3,
            change === "account"
              ? "waiting"
              : change === "tab"
                ? "closed"
                : "in_progress",
          ),
          tracking_code: change === "tab" ? "C-10" : "C-3",
        },
      ]),
    );
    const current = await screen.findByText(change === "tab" ? "C-10" : "C-3");
    expect(current.closest("button")?.getAttribute("aria-pressed")).toBe(
      "false",
    );
    expect(screen.queryByText("C-1")).toBeNull();
    expect(screen.queryByText("کارشناس اول")).toBeNull();
  },
);

it.each(["type", "clear", "tab", "account"])(
  "debounces rapid searches and cancels obsolete work: %s",
  async (change) => {
    const { request, panel } = setup();
    request.mockImplementation(async () => Response.json([row(1)]));
    const view = render(panel(), { wrapper: ApiProvider });
    await screen.findByText("C-1");
    vi.useFakeTimers();
    try {
      search("C");
      search("C-");
      search("C-1");
      expect(screen.queryByText("C-1")).toBeNull();
      await act(() => vi.advanceTimersByTimeAsync(200));
      expect(request).toHaveBeenCalledTimes(1);
      if (change === "clear") search("");
      if (change === "tab") click("پرونده‌های من");
      if (change === "account") view.rerender(panel(2));
      await act(() => vi.advanceTimersByTimeAsync(300));
      const urls = request.mock.calls.map(([url]) => url);
      const waiting = "/api/v1/cases?status=waiting";
      expect(urls).toEqual([
        waiting,
        change === "tab"
          ? "/api/v1/cases?status=in_progress&mine=true&q=C-1"
          : change === "type"
            ? waiting + "&q=C-1"
            : waiting,
      ]);
    } finally {
      vi.useRealTimers();
    }
  },
);

function Refresh() {
  const client = useQueryClient();
  return (
    <button onClick={() => void client.refetchQueries({ type: "active" })}>
      refresh
    </button>
  );
}

it("clears a removed selection exactly once on successful refetch", async () => {
  const { request, onSelect, panel } = setup();
  request
    .mockResolvedValueOnce(Response.json([row(1)]))
    .mockResolvedValueOnce(Response.json([row(2)]))
    .mockResolvedValueOnce(Response.json([row(3)]));
  render(
    <>
      {panel()}
      <Refresh />
    </>,
    { wrapper: ApiProvider },
  );
  fireEvent.click(await screen.findByText("C-1"));
  click("refresh");
  await screen.findByText("C-2");
  expect(onSelect.mock.calls).toEqual([[1], [null]]);
  click("refresh");
  await screen.findByText("C-3");
  expect(onSelect).toHaveBeenCalledTimes(2);
});

it("keeps a valid selection through loading, failure and retry", async () => {
  const { request, onSelect, panel } = setup();
  let finish!: (response: Response) => void;
  request
    .mockResolvedValueOnce(Response.json([row(1)]))
    .mockReturnValueOnce(
      new Promise((done) => {
        finish = done;
      }),
    )
    .mockResolvedValueOnce(Response.json([row(1)]));
  render(
    <>
      {panel()}
      <Refresh />
    </>,
    { wrapper: ApiProvider },
  );
  fireEvent.click(await screen.findByText("C-1"));
  click("refresh");
  expect(
    screen.getByText("C-1").closest("button")?.getAttribute("aria-pressed"),
  ).toBe("true");
  finish(Response.json({}, { status: 503 }));
  await screen.findByRole("alert");
  click("تلاش دوباره");
  expect(
    (await screen.findByText("C-1"))
      .closest("button")
      ?.getAttribute("aria-pressed"),
  ).toBe("true");
  expect(onSelect.mock.calls).toEqual([[1]]);
});

it.each([401, 403])("preserves access handling for HTTP %i", async (status) => {
  const { request, panel, onReauthenticate } = setup();
  request
    .mockResolvedValueOnce(Response.json({}, { status }))
    .mockResolvedValueOnce(Response.json([]));
  render(panel(), { wrapper: ApiProvider });
  const alert = await screen.findByRole("alert");
  if (status === 401) {
    expect(alert.textContent).toContain("نشست شما معتبر نیست");
    click("ورود دوباره");
    expect(onReauthenticate).toHaveBeenCalledTimes(1);
    expect(request).toHaveBeenCalledTimes(1);
  } else {
    expect(alert.textContent).toContain("دسترسی ندارید");
    click("تلاش دوباره");
    await screen.findByText("پرونده‌ای پیدا نشد.");
    expect(onReauthenticate).not.toHaveBeenCalled();
  }
});

it.each(["clear", "correct"])(
  "handles array validation errors without exposing details or retrying: %s",
  async (action) => {
    const { request, panel } = setup();
    request
      .mockResolvedValueOnce(Response.json([row(1)]))
      .mockResolvedValueOnce(
        Response.json(
          {
            detail: [
              {
                loc: ["query", "q"],
                msg: "private-message",
                input: "private-input",
              },
            ],
          },
          { status: 422 },
        ),
      )
      .mockResolvedValueOnce(Response.json([row(2)]));
    render(panel(), { wrapper: ApiProvider });
    await screen.findByText("C-1");
    search("bad");
    const alert = await screen.findByRole("alert");
    expect(alert.textContent).toContain("فیلترهای جست‌وجو معتبر نیستند");
    expect(document.body.textContent).not.toContain("private-");
    expect(screen.queryByText("تلاش دوباره")).toBeNull();
    expect(request).toHaveBeenCalledTimes(2);
    if (action === "clear") click("پاک کردن فیلترها");
    else search("fixed");
    await screen.findByText("C-2");
    expect(request.mock.calls[2][0]).toBe(
      "/api/v1/cases?status=waiting" + (action === "clear" ? "" : "&q=fixed"),
    );
  },
);
