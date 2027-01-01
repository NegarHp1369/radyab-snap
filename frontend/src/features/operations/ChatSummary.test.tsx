// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { ApiProvider } from "../../api/ApiProvider";
import { ChatSummary } from "./ChatSummary";

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

it("creates a summary for the selected case and displays stale state", async () => {
  const result = {
    id: 1,
    case_id: 23,
    source_chat_version: 4,
    model_text: "خلاصه نمونه",
    stale: true,
    edited_text: null,
    status: "draft",
    revision: 0,
    reviewed_by: null,
    reviewed_at: null,
  };
  let created = false;
  const fetcher = vi.fn<typeof fetch>(async (_url, options) => {
    if (options?.method === "POST") {
      created = true;
      return Response.json(result);
    }
    return Response.json(created ? [result] : []);
  });
  vi.stubGlobal("fetch", fetcher);
  render(
    <ChatSummary
      caseId={23}
      accountId={1}
      token="test"
      sessionSignal={new AbortController().signal}
      onReauthenticate={() => {}}
    />,
    { wrapper: ApiProvider },
  );
  fireEvent.click(screen.getByRole("button", { name: "خلاصهٔ گفت‌وگو" }));
  await screen.findByText("هنوز خلاصه‌ای ثبت نشده است.");
  fireEvent.click(screen.getByRole("button", { name: "ساخت خلاصه" }));
  await screen.findAllByText("خلاصه نمونه");
  expect(
    screen.getByText("خلاصه قدیمی است؛ گفت‌وگو تغییر کرده است."),
  ).toBeTruthy();
  expect(
    fetcher.mock.calls.some(
      ([url, opts]) =>
        String(url).endsWith("/cases/23/summaries") && opts?.method === "POST",
    ),
  ).toBe(true);
});

it("keeps the original and saves the operator edit with a revision", async () => {
  let summary = {
    id: 8,
    case_id: 23,
    source_chat_version: 3,
    model_text: "متن مدل",
    stale: false,
    edited_text: null as string | null,
    status: "draft",
    revision: 0,
    reviewed_by: null as number | null,
    reviewed_at: null as string | null,
  };
  const fetcher = vi.fn<typeof fetch>(async (_url, options) => {
    if (options?.method === "PATCH") {
      expect(JSON.parse(String(options.body))).toEqual({
        action: "edited",
        edited_text: "اصلاح کارشناس",
        revision: 0,
      });
      summary = {
        ...summary,
        edited_text: "اصلاح کارشناس",
        status: "edited",
        revision: 1,
        reviewed_by: 1,
        reviewed_at: "2026-01-01T10:00:00Z",
      };
      return Response.json(summary);
    }
    return Response.json([summary]);
  });
  vi.stubGlobal("fetch", fetcher);
  render(
    <ChatSummary
      caseId={23}
      accountId={1}
      token="test"
      sessionSignal={new AbortController().signal}
      onReauthenticate={() => {}}
    />,
    { wrapper: ApiProvider },
  );
  fireEvent.click(screen.getByRole("button", { name: "خلاصهٔ گفت‌وگو" }));
  await screen.findAllByText("متن مدل");
  fireEvent.change(screen.getByLabelText("متن بازبینی"), {
    target: { value: "اصلاح کارشناس" },
  });
  fireEvent.click(screen.getByRole("button", { name: "ثبت ویرایش" }));
  await screen.findAllByText("اصلاح کارشناس");
  expect(screen.getAllByText("متن مدل").length).toBeGreaterThan(0);
  expect(await screen.findByText("وضعیت: ویرایش‌شده")).toBeTruthy();
});
