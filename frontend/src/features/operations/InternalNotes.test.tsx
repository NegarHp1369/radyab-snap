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
import { DraftComposer } from "../accounts/DraftComposer";
import { createDraftStore, DraftContext } from "../accounts/drafts";
import type { Session } from "../accounts/Login";
import { InternalNotes } from "./InternalNotes";

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

function session(
  id: number,
  role: Session["user"]["role"] = "operator",
): Session {
  return {
    user: { id, role, display_name: "آزمایشی" },
    access_token: "synthetic-" + id,
    token_type: "bearer",
    expires_in: 1800,
  };
}

const note = {
  id: 12,
  case_id: 7,
  author_id: 1,
  author_name: "کارشناس اول",
  client_note_id: crypto.randomUUID(),
  body: "یادداشت آزمایشی",
  created_at: "2026-01-10T10:00:00Z",
};

function setup(account = session(1)) {
  const request = vi.fn<typeof fetch>();
  vi.stubGlobal("fetch", request);
  const store = createDraftStore();
  const controller = new AbortController();
  const reauthenticate = vi.fn();
  let client: QueryClient;
  function ObserveCache() {
    const cache = useQueryClient();
    useEffect(() => {
      client = cache;
    }, [cache]);
    return null;
  }
  function panel(
    caseId = 7,
    current = account,
    supplied = current,
    withMessage = false,
  ) {
    return (
      <DraftContext.Provider
        value={{
          store,
          user: current.user,
          signal: controller.signal,
          reauthenticate,
        }}
      >
        <ObserveCache />
        <InternalNotes caseId={caseId} session={supplied} />
        {withMessage && (
          <DraftComposer caseId={caseId} kind="message" onSend={vi.fn()} />
        )}
      </DraftContext.Provider>
    );
  }
  return { panel, request, controller, reauthenticate, cache: () => client };
}

function deferred() {
  let resolve!: (result: Response) => void;
  const promise = new Promise<Response>((done) => {
    resolve = done;
  });
  return { promise, resolve };
}

type Submission = { client_note_id: string; body: string };
function submitted(init?: RequestInit): Submission {
  return JSON.parse(String(init?.body));
}

const edit = (text: string) =>
  fireEvent.change(screen.getByLabelText("یادداشت داخلی"), {
    target: { value: text },
  });
const submit = () =>
  fireEvent.click(screen.getByRole("button", { name: "ثبت یادداشت" }));

it.each([1, 2])(
  "operator %i reads and writes to the private endpoint only",
  async (id) => {
    const { panel, request } = setup(session(id));
    request.mockResolvedValueOnce(Response.json([note]));
    render(panel(), { wrapper: ApiProvider });
    expect(await screen.findByText(note.body)).toBeTruthy();
    expect(screen.getByText(note.author_name)).toBeTruthy();
    expect(screen.getByText("محرمانه").closest("section")?.dir).toBe("rtl");
    expect(document.querySelector("time")?.dateTime).toBe(note.created_at);
    edit("یادداشت جدید");
    request.mockImplementationOnce(async (_, init) => {
      const body = submitted(init);
      const saved = { ...note, ...body, id: 13, author_id: id };
      request.mockResolvedValueOnce(Response.json([note, saved]));
      return Response.json(saved);
    });
    submit();
    await screen.findByText("یادداشت ثبت شد.");
    expect(await screen.findByText("یادداشت جدید")).toBeTruthy();
    expect(screen.getByDisplayValue("")).toBeTruthy();
    expect(
      request.mock.calls.map(([url, init]) => [url, init?.method]),
    ).toEqual([
      [apiPaths.notes(7), "GET"],
      [apiPaths.notes(7), "POST"],
      [apiPaths.notes(7), "GET"],
    ]);
    for (const [, init] of request.mock.calls) {
      expect(init?.signal).toBeInstanceOf(AbortSignal);
      expect(new Headers(init?.headers).get("Authorization")).toBe(
        "Bearer synthetic-" + id,
      );
    }
  },
);

it("does not fetch or cache notes without a matching verified operator", () => {
  const { panel, request, cache } = setup();
  const { rerender } = render(panel(7, session(3, "passenger")), {
    wrapper: ApiProvider,
  });
  rerender(panel(7, session(1), session(2)));
  rerender(<InternalNotes caseId={7} session={session(1)} />);
  expect(request).not.toHaveBeenCalled();
  expect(screen.queryByText("محرمانه")).toBeNull();
  expect(cache().getQueryCache().getAll()).toHaveLength(0);
});

it("handles loading, read failure, retry, empty results and blank drafts", async () => {
  const { panel, request } = setup();
  request
    .mockRejectedValueOnce(new TypeError("offline"))
    .mockResolvedValueOnce(Response.json([]));
  render(panel(), { wrapper: ApiProvider });
  expect(screen.getByText(/در حال دریافت یادداشت/)).toBeTruthy();
  await screen.findByText(/دریافت یادداشت‌ها انجام نشد/);
  expect(screen.queryByRole("textbox")).toBeNull();
  fireEvent.click(screen.getByRole("button", { name: "تلاش دوباره" }));
  await screen.findByText(/هنوز یادداشتی ثبت نشده/);
  edit("   \n ");
  submit();
  expect(request).toHaveBeenCalledTimes(2);
});

it.each([401, 403, 404])(
  "hides notes when reading returns %i",
  async (status) => {
    const { panel, request, reauthenticate } = setup();
    request.mockResolvedValueOnce(
      Response.json({ detail: "Denied" }, { status }),
    );
    render(panel(), { wrapper: ApiProvider });
    await screen.findByRole("alert");
    expect(screen.queryByRole("textbox")).toBeNull();
    expect(reauthenticate).toHaveBeenCalledTimes(status === 401 ? 1 : 0);
  },
);

it("retries a lost acknowledgement with one UUID and clears only the confirmed draft", async () => {
  const { panel, request } = setup();
  request
    .mockResolvedValueOnce(Response.json([]))
    .mockRejectedValueOnce(new TypeError("response lost"))
    .mockImplementationOnce(async (_, init) => {
      const saved = { ...note, ...submitted(init) };
      request.mockResolvedValueOnce(Response.json([saved]));
      return Response.json(saved);
    });
  render(panel(), { wrapper: ApiProvider });
  await screen.findByLabelText("یادداشت داخلی");
  edit("تلاش دوباره");
  submit();
  await screen.findByRole("alert");
  expect(screen.getByDisplayValue("تلاش دوباره")).toBeTruthy();
  submit();
  await screen.findByText("یادداشت ثبت شد.");
  const first = submitted(request.mock.calls[1][1]);
  expect(first).toEqual({
    client_note_id: expect.stringMatching(
      /^[0-9a-f]{8}(-[0-9a-f]{4}){3}-[0-9a-f]{12}$/i,
    ),
    body: "تلاش دوباره",
  });
  expect(submitted(request.mock.calls[2][1])).toEqual(first);
  expect(screen.getByDisplayValue("")).toBeTruthy();
});

it("blocks duplicate clicks and retains newer text when the first response arrives", async () => {
  const { panel, request } = setup();
  const pending = deferred();
  request
    .mockResolvedValueOnce(Response.json([]))
    .mockReturnValueOnce(pending.promise);
  render(panel(), { wrapper: ApiProvider });
  await screen.findByLabelText("یادداشت داخلی");
  edit("اول");
  submit();
  const sending = await screen.findByRole("button", { name: "در حال ارسال…" });
  expect(sending.hasAttribute("disabled")).toBe(true);
  fireEvent.click(sending);
  expect(request).toHaveBeenCalledTimes(2);
  edit("دوم");
  const saved = { ...note, ...submitted(request.mock.calls[1][1]) };
  request.mockResolvedValueOnce(Response.json([saved]));
  pending.resolve(Response.json(saved));
  await screen.findByText("اول");
  expect(screen.getByDisplayValue("دوم")).toBeTruthy();
  request.mockResolvedValueOnce(Response.json(saved));
  submit();
  await screen.findByRole("alert");
  expect(screen.getByDisplayValue("دوم")).toBeTruthy();
  expect(submitted(request.mock.calls[3][1]).client_note_id).not.toBe(
    saved.client_note_id,
  );
});

it("refetches on conflict, keeps the draft and never echoes a validation payload", async () => {
  const { panel, request } = setup();
  const marker = crypto.randomUUID();
  request
    .mockResolvedValueOnce(Response.json([]))
    .mockResolvedValueOnce(Response.json({ detail: marker }, { status: 409 }))
    .mockResolvedValueOnce(Response.json([note]))
    .mockResolvedValueOnce(
      Response.json({ detail: [{ msg: marker }] }, { status: 422 }),
    );
  render(panel(), { wrapper: ApiProvider });
  await screen.findByLabelText("یادداشت داخلی");
  edit("پیش‌نویس");
  submit();
  await screen.findByText(/این شناسه قبلاً/);
  await screen.findByText(note.body);
  expect(screen.getByDisplayValue("پیش‌نویس")).toBeTruthy();
  edit("متن ویرایش‌شده");
  submit();
  await screen.findByText(/شناسهٔ یادداشت معتبر نیست/);
  expect(screen.getByDisplayValue("متن ویرایش‌شده")).toBeTruthy();
  expect(document.body.textContent).not.toContain(marker);
});

it("separates private data, drafts and query keys by case, account and composer", async () => {
  const { panel, request, cache } = setup();
  const a = session(1);
  const b = session(2);
  request
    .mockResolvedValueOnce(Response.json([note]))
    .mockImplementation(async () => Response.json([]));
  const { rerender } = render(panel(7, a, a, true), { wrapper: ApiProvider });
  await screen.findByText(note.body);
  expect(
    cache()
      .getQueryCache()
      .getAll()
      .map((q) => q.queryKey),
  ).toEqual([[1, apiPaths.notes(7)]]);
  fireEvent.change(screen.getByLabelText("پیام"), {
    target: { value: "پیام عمومی" },
  });
  edit("خصوصی هفت");
  rerender(panel(8));
  await screen.findByLabelText("یادداشت داخلی");
  expect(screen.queryByText(note.body)).toBeNull();
  expect(screen.getByDisplayValue("")).toBeTruthy();
  edit("خصوصی هشت");
  rerender(panel(7, b));
  await screen.findByLabelText("یادداشت داخلی");
  expect(screen.getByDisplayValue("")).toBeTruthy();
  expect(screen.queryByText(note.body)).toBeNull();
  await waitFor(() =>
    expect(
      cache()
        .getQueryCache()
        .getAll()
        .map((q) => q.queryKey),
    ).toEqual([[2, apiPaths.notes(7)]]),
  );
  rerender(panel(7, a, a, true));
  expect(await screen.findByDisplayValue("خصوصی هفت")).toBe(
    screen.getByLabelText("یادداشت داخلی"),
  );
  expect(screen.getByDisplayValue("پیام عمومی")).toBe(
    screen.getByLabelText("پیام"),
  );
  rerender(panel(8));
  await screen.findByDisplayValue("خصوصی هشت");
  expect([
    window.localStorage?.length ?? 0,
    window.sessionStorage?.length ?? 0,
  ]).toEqual([0, 0]);
});

it("aborts stale reads and drops a late response for another case", async () => {
  const { panel, request, cache } = setup();
  const pending = deferred();
  request
    .mockReturnValueOnce(pending.promise)
    .mockResolvedValueOnce(Response.json([]));
  const { rerender } = render(panel(), { wrapper: ApiProvider });
  rerender(panel(8));
  await screen.findByLabelText("یادداشت داخلی");
  expect(request.mock.calls[0][1]?.signal?.aborted).toBe(true);
  await act(async () => pending.resolve(Response.json([note])));
  expect(screen.queryByText(note.body)).toBeNull();
  expect(cache().getQueryData([1, apiPaths.notes(7)])).toBeUndefined();
});

it("aborts a write on case change and ignores even a late matching acknowledgement", async () => {
  const { panel, request } = setup();
  const pending = deferred();
  request
    .mockResolvedValueOnce(Response.json([]))
    .mockReturnValueOnce(pending.promise)
    .mockImplementation(async () => Response.json([]));
  const { rerender } = render(panel(), { wrapper: ApiProvider });
  await screen.findByLabelText("یادداشت داخلی");
  edit("در انتظار تأیید");
  submit();
  await screen.findByText("در حال ارسال…");
  const init = request.mock.calls[1][1];
  rerender(panel(8));
  await screen.findByLabelText("یادداشت داخلی");
  expect(init?.signal?.aborted).toBe(true);
  edit("پرونده دیگر");
  await act(async () =>
    pending.resolve(Response.json({ ...note, ...submitted(init) })),
  );
  expect(screen.getByDisplayValue("پرونده دیگر")).toBeTruthy();
  expect(screen.queryByText("یادداشت ثبت شد.")).toBeNull();
  rerender(panel());
  await screen.findByDisplayValue("در انتظار تأیید");
});

it("preserves the note and UUID on reauthentication without sending automatically", async () => {
  const { panel, request, reauthenticate } = setup();
  request
    .mockResolvedValueOnce(Response.json([]))
    .mockResolvedValueOnce(
      Response.json({ detail: "expired" }, { status: 401 }),
    )
    .mockResolvedValueOnce(Response.json([]))
    .mockResolvedValueOnce(Response.json([]))
    .mockRejectedValueOnce(new TypeError("offline"));
  const { rerender } = render(panel(), { wrapper: ApiProvider });
  await screen.findByLabelText("یادداشت داخلی");
  edit("متن خصوصی");
  submit();
  await waitFor(() => expect(reauthenticate).toHaveBeenCalledTimes(1));
  rerender(panel(7, session(2)));
  await screen.findByLabelText("یادداشت داخلی");
  expect(screen.queryByDisplayValue("متن خصوصی")).toBeNull();
  rerender(panel());
  await screen.findByDisplayValue("متن خصوصی");
  expect(request).toHaveBeenCalledTimes(4);
  submit();
  await screen.findByRole("alert");
  expect(submitted(request.mock.calls[4][1])).toEqual(
    submitted(request.mock.calls[1][1]),
  );
});

it("cancels a pending write when the session ends", async () => {
  const { panel, request, controller } = setup();
  const pending = deferred();
  request
    .mockResolvedValueOnce(Response.json([]))
    .mockReturnValueOnce(pending.promise);
  const { unmount } = render(panel(), { wrapper: ApiProvider });
  await screen.findByLabelText("یادداشت داخلی");
  edit("پیش‌نویس");
  submit();
  await screen.findByText("در حال ارسال…");
  controller.abort();
  expect(request.mock.calls[1][1]?.signal?.aborted).toBe(true);
  unmount();
  await act(async () => pending.resolve(Response.json(note)));
  expect(request).toHaveBeenCalledTimes(2);
});

it("evicts notes and hides the composer on a denied write", async () => {
  const { panel, request, cache } = setup();
  const olderRead = deferred();
  request
    .mockResolvedValueOnce(Response.json([note]))
    .mockReturnValueOnce(olderRead.promise)
    .mockResolvedValueOnce(
      Response.json({ detail: "Forbidden" }, { status: 403 }),
    );
  render(panel(), { wrapper: ApiProvider });
  await screen.findByText(note.body);
  const queryKey = [1, apiPaths.notes(7)];
  const refetch = cache().invalidateQueries({ queryKey });
  await waitFor(() => expect(request).toHaveBeenCalledTimes(2));
  edit("یادداشت تازه");
  submit();
  await screen.findByText(/دسترسی ندارید/);
  expect(screen.queryByText(note.body)).toBeNull();
  expect(screen.queryByLabelText("یادداشت داخلی")).toBeNull();
  expect(cache().getQueryData(queryKey)).toBeNull();
  await act(async () => {
    olderRead.resolve(Response.json([note]));
    await refetch;
  });
  expect(request.mock.calls[1][1]?.signal?.aborted).toBe(true);
  expect(cache().getQueryData(queryKey)).toBeNull();
  expect(screen.queryByText(note.body)).toBeNull();
});

it("cancels a pending write when a newer read denies access", async () => {
  const { panel, request, cache } = setup();
  const olderWrite = deferred();
  request
    .mockResolvedValueOnce(Response.json([note]))
    .mockReturnValueOnce(olderWrite.promise)
    .mockResolvedValueOnce(
      Response.json({ detail: "Forbidden" }, { status: 403 }),
    );
  render(panel(), { wrapper: ApiProvider });
  await screen.findByText(note.body);
  edit("یادداشت تازه");
  submit();
  await screen.findByText("در حال ارسال…");
  const init = request.mock.calls[1][1];
  const queryKey = [1, apiPaths.notes(7)];
  await act(async () => {
    await cache().invalidateQueries({ queryKey });
  });
  await screen.findByText(/دسترسی ندارید/);
  await act(async () =>
    olderWrite.resolve(Response.json({ ...note, ...submitted(init) })),
  );
  expect(init?.signal?.aborted).toBe(true);
  expect(request).toHaveBeenCalledTimes(3);
  expect(cache().getQueryData(queryKey)).toBeNull();
});
