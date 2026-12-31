// @vitest-environment jsdom
import {
  act,
  cleanup,
  fireEvent,
  render,
  screen,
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

function signIn(role: "passenger" | "operator", id: number) {
  const user = { role, id, display_name: "آزمایشی" };
  const request = vi
    .fn<typeof fetch>()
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
  fireEvent.click(screen.getByText("C-01"));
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
    expect(request.mock.calls.map(([url]) => url)).toEqual([
      apiPaths.login,
      apiPaths.me,
      apiPaths.trips,
    ]);
  },
);
