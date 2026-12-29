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
import { ApiError } from "../../api/client";
import { DraftComposer } from "./DraftComposer";

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

const first = { id: 1, display_name: "ندا", role: "operator" };
const second = { id: 2, display_name: "آرمان", role: "operator" };

function signIn(user: typeof first, expiresIn = 1800) {
  vi.stubGlobal(
    "fetch",
    vi
      .fn()
      .mockResolvedValueOnce(
        Response.json({
          user,
          access_token: "synthetic",
          token_type: "bearer",
          expires_in: expiresIn,
        }),
      )
      .mockResolvedValueOnce(Response.json(user))
      .mockResolvedValueOnce(Response.json([])),
  );
  fireEvent.change(screen.getByLabelText("نام کاربری"), {
    target: { value: "demo" },
  });
  fireEvent.change(screen.getByLabelText("رمز عبور"), {
    target: { value: "synthetic" },
  });
  fireEvent.click(screen.getByRole("button", { name: "ورود" }));
}

it("restores a rejected message only for the same verified account", async () => {
  const send = vi
    .fn()
    .mockRejectedValueOnce(new ApiError(401, "expired"))
    .mockResolvedValueOnce(undefined);
  render(
    <App>
      <DraftComposer caseId={7} kind="message" onSend={send} />
    </App>,
    { wrapper: ApiProvider },
  );
  signIn(first);
  fireEvent.change(await screen.findByRole("textbox", { name: "پیام" }), {
    target: { value: "متن ناتمام" },
  });
  fireEvent.click(screen.getByRole("button", { name: "ارسال پیام" }));
  await screen.findByLabelText("نام کاربری");
  expect(screen.getByText(/نشست شما پایان یافت/)).toBeTruthy();
  expect(screen.queryByDisplayValue("متن ناتمام")).toBeNull();
  signIn(second);
  const box = await screen.findByRole("textbox", { name: "پیام" });
  expect((box as HTMLTextAreaElement).value).toBe("");
  vi.stubGlobal(
    "fetch",
    vi.fn().mockResolvedValue(Response.json({ status: "ok" })),
  );
  fireEvent.click(screen.getByRole("button", { name: "خروج از حساب" }));
  await screen.findByLabelText("نام کاربری");
  signIn(first);
  expect(await screen.findByDisplayValue("متن ناتمام")).toBeTruthy();
  expect(send).toHaveBeenCalledTimes(1);
  fireEvent.click(screen.getByRole("button", { name: "ارسال پیام" }));
  await screen.findByDisplayValue("");
  expect(send.mock.calls[1][0].clientId).toBe(send.mock.calls[0][0].clientId);
});

it("keeps case and composer drafts separate through timer expiry", async () => {
  const send = vi.fn();
  const view = (caseId: number) => (
    <App>
      <DraftComposer caseId={caseId} kind="message" onSend={send} />
      <DraftComposer caseId={caseId} kind="note" onSend={send} />
    </App>
  );
  const { rerender } = render(view(7), { wrapper: ApiProvider });
  signIn(first, 1);
  fireEvent.change(await screen.findByLabelText("پیام"), {
    target: { value: "پیام هفت" },
  });
  fireEvent.change(screen.getByLabelText("یادداشت داخلی"), {
    target: { value: "خصوصی هفت" },
  });
  rerender(view(8));
  expect(screen.queryByDisplayValue("پیام هفت")).toBeNull();
  expect(screen.queryByDisplayValue("خصوصی هفت")).toBeNull();
  fireEvent.change(screen.getByLabelText("پیام"), {
    target: { value: "پیام هشت" },
  });
  await screen.findByLabelText("نام کاربری", {}, { timeout: 3000 });
  expect(screen.queryByDisplayValue("پیام هشت")).toBeNull();
  signIn(first);
  expect(await screen.findByDisplayValue("پیام هشت")).toBeTruthy();
  rerender(view(7));
  expect(screen.getByDisplayValue("پیام هفت")).toBe(
    screen.getByLabelText("پیام"),
  );
  expect(screen.getByDisplayValue("خصوصی هفت")).toBe(
    screen.getByLabelText("یادداشت داخلی"),
  );
  expect(send).not.toHaveBeenCalled();
});

it("does not mount an internal note for passengers", async () => {
  render(
    <App>
      <DraftComposer caseId={7} kind="message" onSend={vi.fn()} />
      <DraftComposer caseId={7} kind="note" onSend={vi.fn()} />
    </App>,
    { wrapper: ApiProvider },
  );
  signIn({ ...first, role: "passenger" });
  expect(await screen.findByLabelText("پیام")).toBeTruthy();
  expect(screen.queryByLabelText("یادداشت داخلی")).toBeNull();
});

it("discards the account drafts on explicit logout", async () => {
  render(
    <App>
      <DraftComposer caseId={7} kind="note" onSend={vi.fn()} />
    </App>,
    { wrapper: ApiProvider },
  );
  signIn(first);
  fireEvent.change(await screen.findByLabelText("یادداشت داخلی"), {
    target: { value: "متن خصوصی" },
  });
  vi.stubGlobal(
    "fetch",
    vi.fn().mockResolvedValue(Response.json({ status: "ok" })),
  );
  fireEvent.click(screen.getByRole("button", { name: "خروج از حساب" }));
  await screen.findByLabelText("نام کاربری");
  signIn(first);
  expect(
    ((await screen.findByLabelText("یادداشت داخلی")) as HTMLTextAreaElement)
      .value,
  ).toBe("");
});

it("keeps newer edits after a late acknowledgement", async () => {
  let resolve!: () => void;
  const pending = new Promise<void>((done) => {
    resolve = done;
  });
  const send = vi.fn().mockReturnValueOnce(pending);
  render(
    <App>
      <DraftComposer caseId={7} kind="note" onSend={send} />
    </App>,
    { wrapper: ApiProvider },
  );
  signIn(first);
  const note = await screen.findByLabelText("یادداشت داخلی");
  fireEvent.change(note, { target: { value: "اول" } });
  fireEvent.click(screen.getByRole("button", { name: "ثبت یادداشت" }));
  await screen.findByText("در حال ارسال…");
  expect(send).toHaveBeenCalledWith(
    expect.objectContaining({ caseId: 7, kind: "note", text: "اول" }),
  );
  fireEvent.change(note, { target: { value: "دوم" } });
  await act(async () => {
    resolve();
    await pending;
  });
  await screen.findByText("ثبت یادداشت");
  expect(screen.getByDisplayValue("دوم")).toBeTruthy();
});
