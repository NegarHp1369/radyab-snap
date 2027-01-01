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
  await screen.findByText("خلاصه نمونه");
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
