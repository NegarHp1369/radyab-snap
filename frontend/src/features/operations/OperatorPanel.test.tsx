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
import { apiPaths } from "../../api/paths";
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

it("only offers acceptance for an explicitly unassigned waiting case", async () => {
  const { request, panel } = setup();
  const ineligible = [
    { ...row(1, "ai_active"), assignee: null },
    row(2, "in_progress"),
    row(3, "closed"),
    { ...row(4), assignee: "کارشناس دیگر" },
    { ...row(5), assignee: undefined },
    { ...row(6), status: undefined },
    row(0),
  ];
  request.mockResolvedValueOnce(Response.json([...ineligible, row(7)]));
  render(panel(), { wrapper: ApiProvider });
  for (const item of ineligible) {
    fireEvent.click(await screen.findByText(item.tracking_code));
    expect(screen.queryByText("پذیرش پرونده")).toBeNull();
  }
  fireEvent.click(screen.getByText("C-7"));
  expect(screen.getByRole("button", { name: "پذیرش پرونده C-7" })).toBeTruthy();
  expect(request).toHaveBeenCalledOnce();
});

it("names the separate acceptance control after the selected tracking code", async () => {
  const { request, panel } = setup();
  request.mockResolvedValueOnce(Response.json([row(1), row(2)]));
  render(panel(), { wrapper: ApiProvider });
  for (const id of [1, 2]) {
    const target = await screen.findByRole("button", {
      name: new RegExp("C-" + id),
    });
    fireEvent.click(target);
    const action = screen.getByRole("button", { name: "پذیرش پرونده C-" + id });
    expect(target.contains(action)).toBe(false);
    expect(action.getAttribute("type")).toBe("button");
    expect(
      screen.getAllByRole("button", { name: /^پذیرش پرونده/ }),
    ).toHaveLength(1);
  }
  expect(request).toHaveBeenCalledOnce();
});

it.each(["network", "timeout", "server"])(
  "keeps a stable acceptance key across reselection after a %s failure",
  async (failure) => {
    const { request, panel, onSelect } = setup();
    request.mockResolvedValueOnce(Response.json([row(1), row(2)]));
    if (failure === "network") {
      request.mockRejectedValueOnce(new TypeError("offline"));
    } else if (failure === "timeout") {
      request.mockRejectedValueOnce(
        new DOMException("timeout", "TimeoutError"),
      );
    } else {
      request.mockResolvedValueOnce(Response.json({}, { status: 503 }));
    }
    request
      .mockResolvedValueOnce(
        Response.json({ case_id: 1, operator_id: 1, status: "in_progress" }),
      )
      .mockResolvedValueOnce(Response.json([row(2)]));
    render(panel(), { wrapper: ApiProvider });
    fireEvent.click(await screen.findByText("C-1"));
    click("پذیرش پرونده C-1");
    expect((await screen.findByRole("alert")).textContent).toContain(
      "مشخص نیست",
    );
    fireEvent.click(screen.getByText("C-2"));
    expect(screen.queryByRole("alert")).toBeNull();
    fireEvent.click(screen.getByText("C-1"));
    click("تلاش دوباره C-1");
    await waitFor(() => expect(screen.queryByText("C-1")).toBeNull());
    expect(onSelect.mock.calls).toEqual([[1], [2], [1], [null]]);
    const attempts = request.mock.calls.filter(
      ([url]) => url === apiPaths.accept(1),
    );
    expect(attempts).toHaveLength(2);
    const keys = attempts.map(([, options]) =>
      new Headers(options?.headers).get("Idempotency-Key"),
    );
    expect(keys[0]).toBeTruthy();
    expect(keys[1]).toBe(keys[0]);
  },
);

it("keeps pending acceptance and late results scoped to the selected case", async () => {
  const { request, panel, onSelect } = setup();
  let finish!: (response: Response) => void;
  request
    .mockResolvedValueOnce(Response.json([row(1), row(2)]))
    .mockReturnValueOnce(
      new Promise((done) => {
        finish = done;
      }),
    )
    .mockResolvedValueOnce(Response.json([row(2)]))
    .mockResolvedValueOnce(Response.json({}, { status: 422 }));
  render(panel(), { wrapper: ApiProvider });
  fireEvent.click(await screen.findByText("C-1"));
  click("پذیرش پرونده C-1");
  await waitFor(() => expect(request).toHaveBeenCalledTimes(2));
  fireEvent.click(screen.getByText("C-2"));
  expect(screen.getByText("پذیرش پرونده")).toBeTruthy();
  fireEvent.click(screen.getByText("C-1"));
  expect(screen.getByText("در حال پذیرش…").hasAttribute("disabled")).toBe(true);
  fireEvent.click(screen.getByText("C-2"));
  finish(
    Response.json({ detail: "Case is no longer available" }, { status: 409 }),
  );
  await waitFor(() => expect(screen.queryByText("C-1")).toBeNull());
  expect(screen.queryByRole("alert")).toBeNull();
  expect(onSelect).toHaveBeenLastCalledWith(2);
  expect(
    screen.getByText("C-2").closest("button")?.getAttribute("aria-pressed"),
  ).toBe("true");
  click("پذیرش پرونده C-2");
  expect((await screen.findByRole("alert")).textContent).toContain(
    "معتبر نیست",
  );
  const [first, second] = request.mock.calls.filter(
    ([, options]) => options?.method === "POST",
  );
  expect(first[0]).toBe(apiPaths.accept(1));
  expect(second[0]).toBe(apiPaths.accept(2));
  expect(new Headers(second[1]?.headers).get("Idempotency-Key")).not.toBe(
    new Headers(first[1]?.headers).get("Idempotency-Key"),
  );
});

it.each([
  [409, "Idempotency key conflict", "اطلاعات دیگری"],
  [404, "Case not found", "پیدا نشد"],
] as const)(
  "refreshes a stale case and distinguishes %s %s",
  async (status, detail, message) => {
    const { request, panel } = setup();
    request
      .mockResolvedValueOnce(Response.json([row(1)]))
      .mockResolvedValueOnce(Response.json({ detail }, { status }))
      .mockResolvedValueOnce(Response.json(status === 409 ? [row(1)] : []));
    render(panel(), { wrapper: ApiProvider });
    fireEvent.click(await screen.findByText("C-1"));
    click("پذیرش پرونده C-1");
    await waitFor(() => expect(request).toHaveBeenCalledTimes(3));
    if (status === 404) await screen.findByText("پرونده‌ای پیدا نشد.");
    const alert = await screen.findByRole("alert");
    expect(alert.textContent).toContain(message);
    expect(alert.textContent).not.toContain("کارشناس دیگری");
    expect(screen.queryByText("پذیرش پرونده")).toBeNull();
    expect(screen.queryByText("تلاش دوباره")).toBeNull();
  },
);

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

function deferredResponse() {
  let resolve!: (response: Response) => void;
  const promise = new Promise<Response>((done) => {
    resolve = done;
  });
  return { promise, resolve };
}

it.each([408, 429])(
  "manually retries the same acceptance after HTTP %i across reselection and refresh",
  async (status) => {
    const { request, panel } = setup();
    const retry = deferredResponse();
    request
      .mockResolvedValueOnce(Response.json([row(1), row(2)]))
      .mockResolvedValueOnce(Response.json({}, { status }))
      .mockResolvedValueOnce(Response.json([row(1), row(2), row(3)]))
      .mockReturnValueOnce(retry.promise)
      .mockResolvedValueOnce(Response.json([row(2), row(3)]));
    const dashboard = () => (
      <>
        {panel()}
        <Refresh />
      </>
    );
    const retryButton = () =>
      screen.getByRole<HTMLButtonElement>("button", {
        name: "تلاش دوباره C-1",
      });
    const view = render(dashboard(), { wrapper: ApiProvider });
    fireEvent.click(await screen.findByText("C-1"));
    click("پذیرش پرونده C-1");
    const alert = await screen.findByRole("alert");
    expect(retryButton().disabled).toBe(false);
    expect(alert.textContent).toContain(
      status === 429 ? "تعداد درخواست‌ها" : "مشخص نیست",
    );
    view.rerender(dashboard());
    expect(retryButton().disabled).toBe(false);
    fireEvent.click(screen.getByText("C-2"));
    expect(screen.queryByRole("alert")).toBeNull();
    fireEvent.click(screen.getByText("C-1"));
    expect(retryButton().disabled).toBe(false);
    click("refresh");
    await screen.findByText("C-3");
    expect(request).toHaveBeenCalledTimes(3);

    const button = retryButton();
    fireEvent.click(button);
    fireEvent.click(button);
    await waitFor(() => expect(request).toHaveBeenCalledTimes(4));
    expect(button.disabled).toBe(true);
    retry.resolve(
      Response.json({ case_id: 1, operator_id: 1, status: "in_progress" }),
    );
    await screen.findByText(/پذیرفتید/);
    await waitFor(() => expect(screen.queryByText("C-1")).toBeNull());
    expect(screen.queryByRole("alert")).toBeNull();
    const posts = request.mock.calls.filter(
      ([, options]) => options?.method === "POST",
    );
    expect(posts).toHaveLength(2);
    const keys = posts.map(([url, options]) => {
      expect(url).toBe(apiPaths.accept(1));
      expect(options?.body).toBeUndefined();
      return new Headers(options?.headers).get("Idempotency-Key");
    });
    expect(keys[0]).toMatch(/^[a-f0-9]{8}(-[a-f0-9]{4}){3}-[a-f0-9]{12}$/i);
    expect(keys[1]).toBe(keys[0]);
  },
);

it.each([200, 409])(
  "keeps HTTP %i feedback when refresh removes the row first",
  async (status) => {
    const { request, panel, onSelect } = setup();
    const post = deferredResponse();
    request
      .mockResolvedValueOnce(Response.json([row(1), row(2)]))
      .mockReturnValueOnce(post.promise)
      .mockResolvedValueOnce(Response.json([row(2)]))
      .mockResolvedValueOnce(Response.json([row(2)]));
    const dashboard = () => (
      <>
        {panel()}
        <Refresh />
      </>
    );
    const view = render(dashboard(), { wrapper: ApiProvider });
    fireEvent.click(await screen.findByText("C-1"));
    fireEvent.click(screen.getByText("پذیرش پرونده"));
    await waitFor(() => expect(request).toHaveBeenCalledTimes(2));
    click("refresh");
    await waitFor(() => expect(onSelect.mock.calls).toEqual([[1], [null]]));
    expect(screen.queryByText("C-1")).toBeNull();
    post.resolve(
      status === 200
        ? Response.json({ case_id: 1, operator_id: 1, status: "in_progress" })
        : Response.json({ detail: "Case is no longer available" }, { status }),
    );
    await waitFor(() => expect(request).toHaveBeenCalledTimes(4));
    view.rerender(dashboard());
    const feedback = await screen.findByRole(
      status === 200 ? "status" : "alert",
    );
    expect(feedback.textContent).toContain(
      status === 200 ? "پذیرفتید" : "کارشناس دیگری",
    );
    expect(feedback.textContent).toContain("C-1");
    fireEvent.click(screen.getByText("C-2"));
    expect(screen.queryByText(/پذیرفتید|کارشناس دیگری/)).toBeNull();
  },
);

it("does not overwrite a newer acceptance with an older conflict", async () => {
  const { request, panel } = setup();
  const first = deferredResponse();
  request
    .mockResolvedValueOnce(Response.json([row(1), row(2), row(3)]))
    .mockReturnValueOnce(first.promise)
    .mockResolvedValueOnce(
      Response.json({ case_id: 2, operator_id: 1, status: "in_progress" }),
    )
    .mockResolvedValueOnce(Response.json([row(1), row(3)]))
    .mockResolvedValueOnce(Response.json([row(3)]));
  render(panel(), { wrapper: ApiProvider });
  fireEvent.click(await screen.findByText("C-1"));
  fireEvent.click(screen.getByText("پذیرش پرونده"));
  await waitFor(() => expect(request).toHaveBeenCalledTimes(2));
  fireEvent.click(screen.getByText("C-2"));
  fireEvent.click(screen.getByText("پذیرش پرونده"));
  await screen.findByText(/پذیرفتید/);
  await waitFor(() =>
    expect(screen.queryByRole("button", { name: /C-2/ })).toBeNull(),
  );
  first.resolve(
    Response.json({ detail: "Case is no longer available" }, { status: 409 }),
  );
  await waitFor(() => expect(screen.queryByText("C-1")).toBeNull());
  expect(screen.getByRole("status").textContent).toContain("C-2");
  expect(screen.queryByRole("alert")).toBeNull();
});

it("cancels a stale Waiting read so it cannot restore an accepted case", async () => {
  const { request, panel } = setup();
  const old = deferredResponse();
  request
    .mockResolvedValueOnce(Response.json([row(1)]))
    .mockReturnValueOnce(old.promise)
    .mockResolvedValueOnce(
      Response.json({ case_id: 1, operator_id: 1, status: "in_progress" }),
    )
    .mockResolvedValueOnce(Response.json([]));
  render(
    <>
      {panel()}
      <Refresh />
    </>,
    { wrapper: ApiProvider },
  );
  fireEvent.click(await screen.findByText("C-1"));
  click("refresh");
  await waitFor(() => expect(request).toHaveBeenCalledTimes(2));
  fireEvent.click(screen.getByText("پذیرش پرونده"));
  await screen.findByText("پرونده‌ای پیدا نشد.");
  expect(request.mock.calls[1][1]?.signal?.aborted).toBe(true);
  await act(async () => old.resolve(Response.json([row(1)])));
  expect(screen.queryByRole("button", { name: /C-1/ })).toBeNull();
  expect(screen.getByText(/پذیرفتید/)).toBeTruthy();
  expect(request).toHaveBeenCalledTimes(4);
});

it("allows a new UUID only after an eligible refetch and an explicit new acceptance", async () => {
  const { request, panel } = setup();
  const fresh = deferredResponse();
  request
    .mockResolvedValueOnce(Response.json([row(1)]))
    .mockResolvedValueOnce(
      Response.json({ detail: "Idempotency key conflict" }, { status: 409 }),
    )
    .mockReturnValueOnce(fresh.promise)
    .mockResolvedValueOnce(
      Response.json({ case_id: 1, operator_id: 1, status: "in_progress" }),
    )
    .mockResolvedValueOnce(Response.json([]));
  render(panel(), { wrapper: ApiProvider });
  fireEvent.click(await screen.findByText("C-1"));
  fireEvent.click(screen.getByText("پذیرش پرونده"));
  await waitFor(() => expect(request).toHaveBeenCalledTimes(3));
  expect(screen.queryByRole("button", { name: /پذیرش جدید/ })).toBeNull();
  fresh.resolve(Response.json([row(1)]));
  const next = await screen.findByRole("button", {
    name: "شروع پذیرش جدید C-1",
  });
  expect(screen.getByRole("alert").textContent).toContain("اطلاعات دیگری");
  expect(request).toHaveBeenCalledTimes(3);
  fireEvent.click(next);
  fireEvent.click(next);
  await screen.findByText("پرونده‌ای پیدا نشد.");
  expect(screen.getByText(/پذیرفتید/)).toBeTruthy();
  expect(screen.queryByRole("alert")).toBeNull();
  const attempts = request.mock.calls.filter(
    ([url]) => url === apiPaths.accept(1),
  );
  expect(attempts).toHaveLength(2);
  const keys = attempts.map(([, options]) =>
    new Headers(options?.headers).get("Idempotency-Key"),
  );
  for (const key of keys) expect(key).toMatch(/^[a-f0-9-]{36}$/i);
  expect(keys[1]).not.toBe(keys[0]);
});

it.each(["assigned", "failed read", "state conflict"])(
  "denies a fresh operation after %s",
  async (reason) => {
    const { request, panel } = setup();
    const detail =
      reason === "state conflict"
        ? "Case is no longer available"
        : "Idempotency key conflict";
    request
      .mockResolvedValueOnce(Response.json([row(1)]))
      .mockResolvedValueOnce(Response.json({ detail }, { status: 409 }))
      .mockResolvedValueOnce(
        reason === "failed read"
          ? Response.json({}, { status: 503 })
          : Response.json([
              reason === "assigned"
                ? row(1, "in_progress")
                : { ...row(1), kind: "phone" },
            ]),
      );
    render(panel(), { wrapper: ApiProvider });
    fireEvent.click(await screen.findByText("C-1"));
    fireEvent.click(screen.getByText("پذیرش پرونده"));
    if (reason === "failed read")
      await screen.findByText(/دریافت پرونده‌ها انجام نشد/);
    else
      await screen.findByRole("button", {
        name: reason === "assigned" ? /آزمایشی/ : /گوشی/,
      });
    expect(
      screen.queryByRole("button", { name: /پذیرش جدید|پذیرش پرونده/ }),
    ).toBeNull();
    expect(request).toHaveBeenCalledTimes(3);
  },
);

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
