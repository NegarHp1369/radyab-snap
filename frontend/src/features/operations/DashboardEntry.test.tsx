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
import { App } from "../../App";
import { ApiProvider } from "../../api/ApiProvider";
import { apiPaths } from "../../api/paths";

afterEach(() => {
  cleanup();
  window.history.replaceState(null, "", "/");
  vi.unstubAllGlobals();
});

function login(role: "passenger" | "operator") {
  render(<App />, { wrapper: ApiProvider });
  return signIn(role, 7);
}

function signIn(
  role: "passenger" | "operator",
  id: number,
  request = vi.fn<typeof fetch>(),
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
  vi.stubGlobal("fetch", request);
  fireEvent.change(screen.getByLabelText("نام کاربری"), {
    target: { value: "test" },
  });
  fireEvent.change(screen.getByLabelText("رمز عبور"), {
    target: { value: "synthetic" },
  });
  fireEvent.click(screen.getByRole("button", { name: "ورود" }));
  return request;
}

const waitingCase = {
  id: 1,
  tracking_code: "C-01",
  status: "waiting",
  kind: "bag",
  assignee: null,
};
const note = {
  id: 11,
  case_id: waitingCase.id,
  author_id: 8,
  author_name: "همکار",
  client_note_id: crypto.randomUUID(),
  body: "یادداشت پرونده اول",
  created_at: "2026-01-10T10:00:00Z",
};

async function openQueue() {
  const request = login("operator").mockResolvedValueOnce(
    Response.json([
      waitingCase,
      { ...waitingCase, id: 2, tracking_code: "C-02" },
    ]),
  );
  fireEvent.click(await screen.findByRole("button", { name: "پرونده‌ها" }));
  await screen.findByText("C-01");
  return request;
}

const notesPanel = () =>
  screen.queryByRole("region", { name: "یادداشت‌های داخلی" });

it("shows confidential notes only after the operator selects a case", async () => {
  const request = await openQueue();
  expect(notesPanel()).toBeNull();
  expect(request).toHaveBeenCalledTimes(3);

  request.mockResolvedValueOnce(Response.json([note]));
  fireEvent.click(screen.getByText("C-01"));
  await screen.findByRole("region", { name: "یادداشت‌های داخلی" });
  await screen.findByText(note.body);
  expect(screen.getByLabelText("یادداشت داخلی")).toBeTruthy();
  expect(request.mock.calls[3][0]).toBe(apiPaths.notes(1));
  const row = screen.getByRole("button", { name: /^C-01/ });
  expect(row.getAttribute("aria-expanded")).toBe("true");
  expect(
    screen.getByRole("button", { name: "پذیرش پرونده C-01" }),
  ).toBeTruthy();
  fireEvent.click(row);
  expect(row.getAttribute("aria-expanded")).toBe("false");
  expect(
    screen.queryByRole("button", { name: "پذیرش پرونده C-01" }),
  ).toBeNull();
  expect(notesPanel()).toBeNull();
  expect(request).toHaveBeenCalledTimes(4);
});

it("saves and refreshes only the selected unassigned case with the operator session", async () => {
  const request = await openQueue();
  request.mockResolvedValueOnce(Response.json([]));
  fireEvent.click(screen.getByText("C-02"));
  const box =
    await screen.findByLabelText<HTMLTextAreaElement>("یادداشت داخلی");
  fireEvent.change(box, { target: { value: "پیگیری دوم" } });
  request.mockImplementationOnce(async (_, init) => {
    const submitted: { body: string; client_note_id: string } = JSON.parse(
      String(init?.body),
    );
    const saved = { ...note, ...submitted, case_id: 2, author_id: 7 };
    request.mockResolvedValueOnce(Response.json([saved]));
    return Response.json(saved);
  });
  fireEvent.click(screen.getByRole("button", { name: "ثبت یادداشت" }));
  await screen.findByText("پیگیری دوم", { selector: "p" });
  expect(box.value).toBe("");
  const calls = request.mock.calls.slice(3);
  expect(calls.map(([url, init]) => [url, init?.method])).toEqual([
    [apiPaths.notes(2), "GET"],
    [apiPaths.notes(2), "POST"],
    [apiPaths.notes(2), "GET"],
  ]);
  for (const [, init] of calls) {
    expect(new Headers(init?.headers).get("Authorization")).toBe(
      "Bearer test-session-7",
    );
  }
});

it("restores a draft rejected with 401 only for its operator after reselecting the case", async () => {
  const request = await openQueue();
  request
    .mockResolvedValueOnce(Response.json([]))
    .mockResolvedValueOnce(Response.json({}, { status: 401 }));
  fireEvent.click(screen.getByText("C-01"));
  fireEvent.change(await screen.findByLabelText("یادداشت داخلی"), {
    target: { value: "پیش‌نویس خصوصی" },
  });
  fireEvent.click(screen.getByRole("button", { name: "ثبت یادداشت" }));
  await screen.findByText(/نشست شما پایان یافت/);
  expect(notesPanel()).toBeNull();

  async function reopen(id: number, expectedDraft: string) {
    const next = signIn("operator", id)
      .mockResolvedValueOnce(Response.json([waitingCase]))
      .mockResolvedValueOnce(Response.json([]));
    const row = await screen.findByText("C-01");
    expect(notesPanel()).toBeNull();
    fireEvent.click(row);
    const box =
      await screen.findByLabelText<HTMLTextAreaElement>("یادداشت داخلی");
    expect(box.value).toBe(expectedDraft);
    expect(next).toHaveBeenCalledTimes(4);
    return next;
  }

  const other = await reopen(8, "");
  other.mockResolvedValueOnce(Response.json({ status: "ok" }));
  fireEvent.click(screen.getByRole("button", { name: "خروج از حساب" }));
  await screen.findByLabelText("نام کاربری");
  await reopen(7, "پیش‌نویس خصوصی");
});

it("hides the previous notes and draft immediately and cancels reads on leaving the dashboard", async () => {
  const request = await openQueue();
  let finish!: (response: Response) => void;
  request.mockResolvedValueOnce(Response.json([note])).mockReturnValueOnce(
    new Promise<Response>((resolve) => {
      finish = resolve;
    }),
  );
  fireEvent.click(screen.getByText("C-01"));
  await screen.findByText(note.body);
  fireEvent.change(screen.getByLabelText("یادداشت داخلی"), {
    target: { value: "پیش‌نویس اول" },
  });
  fireEvent.click(screen.getByText("C-02"));
  expect(screen.queryByText(note.body)).toBeNull();
  expect(screen.queryByDisplayValue("پیش‌نویس اول")).toBeNull();
  expect(request.mock.calls[4][0]).toBe(apiPaths.notes(2));
  fireEvent.click(screen.getByRole("button", { name: "بازگشت به حساب" }));
  expect(request.mock.calls[4][1]?.signal?.aborted).toBe(true);
  await act(async () => finish(Response.json([{ ...note, case_id: 2 }])));
  expect(notesPanel()).toBeNull();
  expect(screen.queryByText(note.body)).toBeNull();
});

it.each(["tab", "search", "kind", "clear"])(
  "removes the notes panel when selection clears via %s",
  async (action) => {
    const request = await openQueue();
    request
      .mockResolvedValueOnce(Response.json([note]))
      .mockResolvedValueOnce(Response.json([]));
    fireEvent.click(screen.getByText("C-01"));
    await screen.findByText(note.body);
    if (action === "tab")
      fireEvent.click(screen.getByRole("button", { name: "پرونده‌های من" }));
    if (action === "search")
      fireEvent.change(screen.getByRole("searchbox"), {
        target: { value: "C-02" },
      });
    if (action === "kind")
      fireEvent.change(screen.getByRole("combobox"), {
        target: { value: "bag" },
      });
    if (action === "clear")
      fireEvent.click(screen.getByRole("button", { name: "پاک کردن فیلترها" }));
    expect(notesPanel()).toBeNull();
    expect(screen.queryByText(note.body)).toBeNull();
  },
);

it("opens the waiting queue from the verified operator account and returns to driver reports", async () => {
  const request = login("operator");
  const entry = await screen.findByRole("button", { name: "پرونده‌ها" });
  expect(screen.getByRole("button", { name: "ثبت گزارش راننده" })).toBeTruthy();
  request.mockResolvedValueOnce(Response.json([waitingCase]));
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

const openingRequests = [
  apiPaths.login,
  apiPaths.me,
  apiPaths.cases + "?status=waiting",
  apiPaths.notes(waiting.id),
];
const acceptIndex = openingRequests.length;
const afterAccept = acceptIndex + 1;

async function openWaitingCase() {
  const request = login("operator");
  const entry = await screen.findByRole("button", { name: "پرونده‌ها" });
  request
    .mockResolvedValueOnce(Response.json([waiting]))
    .mockResolvedValueOnce(Response.json([]));
  fireEvent.click(entry);
  const row = await screen.findByRole("button", { name: /C-42/ });
  expect(screen.queryByRole("button", { name: /^پذیرش پرونده/ })).toBeNull();
  fireEvent.click(row);
  await screen.findByLabelText("یادداشت داخلی");
  expect(request.mock.calls.map(([url]) => url)).toEqual(openingRequests);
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
  await waitFor(() => expect(request).toHaveBeenCalledTimes(afterAccept));
  const [path, options] = request.mock.calls[acceptIndex];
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
  expect(notesPanel()).toBeNull();
  expect(screen.getByText(/پرونده را پذیرفتید/)).toBeTruthy();
  fireEvent.click(screen.getByRole("button", { name: "پرونده‌های من" }));
  await screen.findByRole("button", { name: /C-42.*آزمایشی/ });
  expect(screen.queryByText("پذیرش پرونده")).toBeNull();
  expect(request.mock.calls.map(([url]) => url)).toEqual([
    ...openingRequests,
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
  expect(notesPanel()).toBeNull();
  expect(screen.getByRole("alert").textContent).toContain("کارشناس دیگری");
  expect(screen.queryByText("C-42")).toBeNull();
  expect(screen.queryByText(/پذیرفتید/)).toBeNull();
  fireEvent.click(screen.getByRole("button", { name: "پرونده‌های من" }));
  await screen.findByText("پرونده‌ای پیدا نشد.");
  expect(screen.queryByText("C-42")).toBeNull();
  expect(request.mock.calls.slice(acceptIndex).map(([url]) => url)).toEqual([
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
  await waitFor(() => expect(request).toHaveBeenCalledTimes(afterAccept));
  fireEvent.click(screen.getByRole("button", { name: "پرونده‌های من" }));
  await waitFor(() => expect(request).toHaveBeenCalledTimes(afterAccept + 1));
  expect(screen.queryByRole("button", { name: /C-42/ })).toBeNull();
  acceptance.resolve(
    Response.json({ case_id: 42, operator_id: 7, status: "in_progress" }),
  );
  await waitFor(() =>
    expect(request.mock.calls[afterAccept][1]?.signal?.aborted).toBe(true),
  );
  await screen.findByRole("button", { name: /C-42.*آزمایشی/ });
  await act(async () => stale.resolve(Response.json([])));
  expect(screen.getByRole("button", { name: /C-42/ })).toBeTruthy();
  const mine = apiPaths.cases + "?status=in_progress&mine=true";
  expect(request.mock.calls.slice(afterAccept).map(([url]) => url)).toEqual([
    mine,
    mine,
  ]);
});

it("leaves the unrelated Closed tab alone when a late acceptance succeeds", async () => {
  const { request, action } = await openWaitingCase();
  const acceptance = pendingResponse();
  request
    .mockReturnValueOnce(acceptance.promise)
    .mockResolvedValueOnce(Response.json([]));
  fireEvent.click(action);
  await waitFor(() => expect(request).toHaveBeenCalledTimes(afterAccept));
  fireEvent.click(screen.getByRole("button", { name: "بسته‌شده" }));
  await screen.findByText("پرونده‌ای پیدا نشد.");
  await act(async () =>
    acceptance.resolve(
      Response.json({ case_id: 42, operator_id: 7, status: "in_progress" }),
    ),
  );
  expect(request.mock.calls.slice(afterAccept).map(([url]) => url)).toEqual([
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
  await waitFor(() => expect(request).toHaveBeenCalledTimes(afterAccept));
  fireEvent.click(screen.getByRole("button", { name: "بسته‌شده" }));
  await waitFor(() => expect(request).toHaveBeenCalledTimes(afterAccept + 1));
  await act(async () =>
    acceptance.resolve(
      Response.json({ detail: "Case is no longer available" }, { status: 409 }),
    ),
  );
  expect(request.mock.calls[afterAccept][1]?.signal?.aborted).toBe(false);
  closed.resolve(Response.json([]));
  await screen.findByText("پرونده‌ای پیدا نشد.");
  expect(request).toHaveBeenCalledTimes(afterAccept + 1);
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
  expect(request).toHaveBeenCalledTimes(afterAccept);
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
    await waitFor(() => expect(request).toHaveBeenCalledTimes(afterAccept));
    const first = request.mock.calls[acceptIndex][1];
    fireEvent.click(screen.getByRole("button", { name: "خروج از حساب" }));
    await screen.findByLabelText("نام کاربری");
    expect(first?.signal?.aborted).toBe(true);
    signIn("operator", 8, request);
    request
      .mockResolvedValueOnce(Response.json([waiting]))
      .mockResolvedValueOnce(Response.json([]));
    fireEvent.click(await screen.findByText("C-42"));
    await screen.findByLabelText("یادداشت داخلی");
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
    expect(request.mock.calls.map(([url]) => url)).toEqual([
      ...openingRequests,
      apiPaths.accept(42),
      apiPaths.logout,
      ...openingRequests,
    ]);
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
    expect(notesPanel()).toBeNull();
    expect(screen.queryByLabelText("یادداشت داخلی")).toBeNull();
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
