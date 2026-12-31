// @vitest-environment jsdom
import {
  act,
  cleanup,
  fireEvent,
  render,
  screen,
  waitFor,
} from "@testing-library/react";
import { afterEach, expect, it, vi, type Mock } from "vitest";
import { App } from "../../App";
import { ApiProvider } from "../../api/ApiProvider";
import { apiPaths } from "../../api/paths";

afterEach(() => {
  cleanup();
  window.history.replaceState(null, "", "/");
  vi.unstubAllGlobals();
});

function signIn(
  request: Mock<typeof fetch>,
  role: "passenger" | "operator",
  id = 7,
) {
  const user = { role, id, display_name: "آزمایشی" };
  request
    .mockResolvedValueOnce(
      Response.json({
        user,
        access_token: "test-session-" + id,
        token_type: "bearer",
        expires_in: 1800,
      }),
    )
    .mockResolvedValueOnce(Response.json(user));
  fireEvent.change(screen.getByLabelText("نام کاربری"), {
    target: { value: "test" },
  });
  fireEvent.change(screen.getByLabelText("رمز عبور"), {
    target: { value: "synthetic" },
  });
  fireEvent.click(screen.getByRole("button", { name: "ورود" }));
}

function login(role: "passenger" | "operator") {
  const request = vi.fn<typeof fetch>();
  vi.stubGlobal("fetch", request);
  render(<App />, { wrapper: ApiProvider });
  signIn(request, role);
  return request;
}

it("opens the waiting queue from the verified operator account and returns to driver reports", async () => {
  const request = login("operator");
  const entry = await screen.findByRole("button", { name: "پرونده‌ها" });
  expect(screen.getByRole("button", { name: "ثبت گزارش راننده" })).toBeTruthy();
  request.mockResolvedValueOnce(
    Response.json([
      {
        id: 1,
        tracking_code: "C-01",
        status: "waiting",
        kind: "bag",
        assignee: null,
      },
    ]),
  );
  fireEvent.click(entry);
  expect(location.pathname).toBe("/cases");
  await screen.findByText("C-01");
  expect(request.mock.calls.map(([url]) => url)).toEqual([
    apiPaths.login,
    apiPaths.me,
    apiPaths.cases + "?status=waiting",
  ]);
  fireEvent.click(screen.getByRole("button", { name: "بازگشت به حساب" }));
  expect(location.pathname).toBe("/");
  expect(screen.queryByText("C-01")).toBeNull();
  expect(screen.getByRole("button", { name: "ثبت گزارش راننده" })).toBeTruthy();
});

const waiting = {
  id: 42,
  tracking_code: "C-42",
  status: "waiting",
  kind: "keys",
  assignee: null,
};

async function openWaitingCase() {
  const request = login("operator");
  const entry = await screen.findByRole("button", { name: "پرونده‌ها" });
  request.mockResolvedValueOnce(Response.json([waiting]));
  fireEvent.click(entry);
  const row = await screen.findByRole("button", { name: /C-42/ });
  expect(screen.queryByRole("button", { name: /^پذیرش پرونده/ })).toBeNull();
  fireEvent.click(row);
  expect(row.getAttribute("aria-pressed")).toBe("true");
  const action = screen.getByRole("button", { name: "پذیرش پرونده C-42" });
  expect(row.contains(action)).toBe(false);
  return { request, action };
}

function pendingResponse() {
  let resolve!: (response: Response) => void;
  const promise = new Promise<Response>((done) => {
    resolve = done;
  });
  return { promise, resolve };
}

it("lets a verified operator accept a selected waiting case from the dashboard", async () => {
  const { request, action } = await openWaitingCase();
  const pending = pendingResponse();
  request
    .mockReturnValueOnce(pending.promise)
    .mockResolvedValueOnce(Response.json([]))
    .mockResolvedValueOnce(
      Response.json([
        { ...waiting, status: "in_progress", assignee: "آزمایشی" },
      ]),
    );
  fireEvent.click(action);
  fireEvent.click(action);
  const busy = await screen.findByRole("button", {
    name: "در حال پذیرش… C-42",
  });
  expect(busy.hasAttribute("disabled")).toBe(true);
  fireEvent.click(busy);
  await waitFor(() => expect(request).toHaveBeenCalledTimes(4));
  const [path, options] = request.mock.calls[3];
  expect(path).toBe(apiPaths.accept(42));
  expect(options?.method).toBe("POST");
  expect(options?.body).toBeUndefined();
  const headers = new Headers(options?.headers);
  expect(headers.get("Authorization")).toBe("Bearer test-session-7");
  expect(headers.get("Idempotency-Key")).toMatch(
    /^[a-f0-9]{8}-[a-f0-9]{4}-4[a-f0-9]{3}-[89ab][a-f0-9]{3}-[a-f0-9]{12}$/i,
  );
  expect(screen.getByText("C-42")).toBeTruthy();
  pending.resolve(
    Response.json({ case_id: 42, operator_id: 7, status: "in_progress" }),
  );
  await screen.findByText("پرونده‌ای پیدا نشد.");
  expect(screen.queryByRole("button", { name: /C-42/ })).toBeNull();
  expect(screen.getByText(/پرونده را پذیرفتید/)).toBeTruthy();
  fireEvent.click(screen.getByRole("button", { name: "پرونده‌های من" }));
  await screen.findByRole("button", { name: /C-42.*آزمایشی/ });
  expect(screen.queryByText("پذیرش پرونده")).toBeNull();
  expect(request.mock.calls.map(([url]) => url)).toEqual([
    apiPaths.login,
    apiPaths.me,
    apiPaths.cases + "?status=waiting",
    apiPaths.accept(42),
    apiPaths.cases + "?status=waiting",
    apiPaths.cases + "?status=in_progress&mine=true",
  ]);
});

it("keeps conflict feedback after refresh and never assigns the case to the loser", async () => {
  const { request, action } = await openWaitingCase();
  request
    .mockResolvedValueOnce(
      Response.json({ detail: "Case is no longer available" }, { status: 409 }),
    )
    .mockResolvedValueOnce(Response.json([]))
    .mockResolvedValueOnce(Response.json([]));
  fireEvent.click(action);
  await screen.findByText("پرونده‌ای پیدا نشد.");
  expect(screen.getByRole("alert").textContent).toContain("کارشناس دیگری");
  expect(screen.queryByText("C-42")).toBeNull();
  expect(screen.queryByText(/پذیرفتید/)).toBeNull();
  fireEvent.click(screen.getByRole("button", { name: "پرونده‌های من" }));
  await screen.findByText("پرونده‌ای پیدا نشد.");
  expect(screen.queryByText("C-42")).toBeNull();
  expect(request.mock.calls.slice(3).map(([url]) => url)).toEqual([
    apiPaths.accept(42),
    apiPaths.cases + "?status=waiting",
    apiPaths.cases + "?status=in_progress&mine=true",
  ]);
});

it("replaces a first My Cases read that started before the acceptance committed", async () => {
  const { request, action } = await openWaitingCase();
  const acceptance = pendingResponse();
  const stale = pendingResponse();
  request
    .mockReturnValueOnce(acceptance.promise)
    .mockReturnValueOnce(stale.promise)
    .mockResolvedValueOnce(
      Response.json([
        { ...waiting, status: "in_progress", assignee: "آزمایشی" },
      ]),
    );
  fireEvent.click(action);
  await waitFor(() => expect(request).toHaveBeenCalledTimes(4));
  fireEvent.click(screen.getByRole("button", { name: "پرونده‌های من" }));
  await waitFor(() => expect(request).toHaveBeenCalledTimes(5));
  expect(screen.queryByRole("button", { name: /C-42/ })).toBeNull();
  acceptance.resolve(
    Response.json({ case_id: 42, operator_id: 7, status: "in_progress" }),
  );
  await waitFor(() =>
    expect(request.mock.calls[4][1]?.signal?.aborted).toBe(true),
  );
  await screen.findByRole("button", { name: /C-42.*آزمایشی/ });
  await act(async () => stale.resolve(Response.json([])));
  expect(screen.getByRole("button", { name: /C-42/ })).toBeTruthy();
  const mine = apiPaths.cases + "?status=in_progress&mine=true";
  expect(request.mock.calls.slice(4).map(([url]) => url)).toEqual([mine, mine]);
});

it("leaves the unrelated Closed tab alone when a late acceptance succeeds", async () => {
  const { request, action } = await openWaitingCase();
  const acceptance = pendingResponse();
  request
    .mockReturnValueOnce(acceptance.promise)
    .mockResolvedValueOnce(Response.json([]));
  fireEvent.click(action);
  await waitFor(() => expect(request).toHaveBeenCalledTimes(4));
  fireEvent.click(screen.getByRole("button", { name: "بسته‌شده" }));
  await screen.findByText("پرونده‌ای پیدا نشد.");
  await act(async () =>
    acceptance.resolve(
      Response.json({ case_id: 42, operator_id: 7, status: "in_progress" }),
    ),
  );
  expect(request.mock.calls.slice(4).map(([url]) => url)).toEqual([
    apiPaths.cases + "?status=closed",
  ]);
  expect(screen.queryByText(/پذیرفتید/)).toBeNull();
});

it("leaves a pending Closed read intact after a late conflict", async () => {
  const { request, action } = await openWaitingCase();
  const acceptance = pendingResponse();
  const closed = pendingResponse();
  request
    .mockReturnValueOnce(acceptance.promise)
    .mockReturnValueOnce(closed.promise);
  fireEvent.click(action);
  await waitFor(() => expect(request).toHaveBeenCalledTimes(4));
  fireEvent.click(screen.getByRole("button", { name: "بسته‌شده" }));
  await waitFor(() => expect(request).toHaveBeenCalledTimes(5));
  await act(async () =>
    acceptance.resolve(
      Response.json({ detail: "Case is no longer available" }, { status: 409 }),
    ),
  );
  expect(request.mock.calls[4][1]?.signal?.aborted).toBe(false);
  closed.resolve(Response.json([]));
  await screen.findByText("پرونده‌ای پیدا نشد.");
  expect(request).toHaveBeenCalledTimes(5);
  expect(screen.queryByRole("alert")).toBeNull();
});

it("does not load cases or offer acceptance before signing in", () => {
  window.history.replaceState(null, "", "/cases");
  const request = vi.fn<typeof fetch>();
  vi.stubGlobal("fetch", request);
  render(<App />, { wrapper: ApiProvider });
  expect(screen.getByRole("button", { name: "ورود" })).toBeTruthy();
  expect(screen.queryByText("پذیرش پرونده")).toBeNull();
  expect(request).not.toHaveBeenCalled();
});

it("returns to login after an expired acceptance session", async () => {
  const { request, action } = await openWaitingCase();
  request.mockResolvedValueOnce(Response.json({}, { status: 401 }));
  fireEvent.click(action);
  await screen.findByLabelText("نام کاربری");
  expect(screen.getByRole("status").textContent).toContain(
    "نشست شما پایان یافت",
  );
  expect(screen.queryByText("C-42")).toBeNull();
  expect(request).toHaveBeenCalledTimes(4);
});

it.each([200, 401, 409])(
  "isolates an outstanding acceptance from the next login on the same case (HTTP %i)",
  async (status) => {
    const { request, action } = await openWaitingCase();
    const pending = pendingResponse();
    request
      .mockReturnValueOnce(pending.promise)
      .mockResolvedValueOnce(Response.json({ status: "ok" }));
    fireEvent.click(action);
    await waitFor(() => expect(request).toHaveBeenCalledTimes(4));
    const first = request.mock.calls[3][1];
    fireEvent.click(screen.getByRole("button", { name: "خروج از حساب" }));
    await screen.findByLabelText("نام کاربری");
    expect(first?.signal?.aborted).toBe(true);
    signIn(request, "operator", 8);
    request.mockResolvedValueOnce(Response.json([waiting]));
    fireEvent.click(await screen.findByText("C-42"));
    await act(async () =>
      pending.resolve(
        status === 200
          ? Response.json({
              case_id: 42,
              operator_id: 7,
              status: "in_progress",
            })
          : Response.json(
              {
                detail:
                  status === 409 ? "Case is no longer available" : "Expired",
              },
              { status },
            ),
      ),
    );
    expect(screen.queryByRole("alert")).toBeNull();
    expect(screen.queryByText(/پذیرفتید/)).toBeNull();
    expect(request).toHaveBeenCalledTimes(8);
    request.mockResolvedValueOnce(Response.json({}, { status: 403 }));
    fireEvent.click(screen.getByRole("button", { name: "پذیرش پرونده C-42" }));
    expect((await screen.findByRole("alert")).textContent).toContain("اجازه");
    const last = new Headers(request.mock.calls.at(-1)?.[1]?.headers);
    expect(last.get("Authorization")).toBe("Bearer test-session-8");
    expect(last.get("Idempotency-Key")).not.toBe(
      new Headers(first?.headers).get("Idempotency-Key"),
    );
  },
);

it.each(["/", "/cases"])(
  "only renders passenger trips at %s for a passenger",
  async (path) => {
    window.history.replaceState(null, "", path);
    const request = login("passenger").mockResolvedValueOnce(Response.json([]));
    await screen.findByText("هنوز سفری برای شما ثبت نشده است.");
    expect(screen.queryByText("پرونده‌ها")).toBeNull();
    expect(screen.queryByRole("searchbox")).toBeNull();
    expect(screen.queryByText("پذیرش پرونده")).toBeNull();
    expect(request.mock.calls.map(([url]) => url)).toEqual([
      apiPaths.login,
      apiPaths.me,
      apiPaths.trips,
    ]);
  },
);
