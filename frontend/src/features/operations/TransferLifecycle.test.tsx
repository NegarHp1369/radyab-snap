// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { ApiProvider } from "../../api/ApiProvider";
import { apiPaths } from "../../api/paths";
import { createDraftStore, DraftContext } from "../accounts/drafts";
import { OperatorPanel } from "./OperatorPanel";

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

const user = { id: 11, display_name: "ندا", role: "operator" as const };
const target = { id: 12, display_name: "آرمان" };
const row = {
  id: 58,
  tracking_code: "C-58",
  kind: "keys",
  status: "in_progress",
  assignee: user.display_name,
};
const detail = {
  case_id: row.id,
  operator: user,
  status: row.status,
  version: 6,
  chat_version: 1,
};
const receipt = {
  case_id: row.id,
  operator_id: target.id,
  status: "in_progress",
};

const click = (name: string) =>
  fireEvent.click(screen.getByRole("button", { name }));

function setup() {
  const signal = new AbortController().signal;
  const reauthenticate = vi.fn();
  const store = createDraftStore();
  const send = vi.fn<(options: RequestInit) => Promise<Response>>();
  vi.stubGlobal(
    "fetch",
    vi.fn<typeof fetch>(async (url, options) => {
      if (url === apiPaths.transfer(row.id)) return send(options!);
      if (url === apiPaths.operators) return Response.json([target]);
      if (url === apiPaths.caseDetail(row.id)) return Response.json(detail);
      if (url === apiPaths.messages(row.id) + "?after=0")
        return Response.json([]);
      return Response.json(String(url).includes("mine=true") ? [row] : []);
    }),
  );
  const tree = (show: boolean) => (
    <DraftContext.Provider value={{ signal, reauthenticate, user, store }}>
      {show && (
        <OperatorPanel
          accountId={user.id}
          token="synthetic"
          sessionSignal={signal}
          onReauthenticate={reauthenticate}
        />
      )}
    </DraftContext.Provider>
  );
  const app = render(tree(true), { wrapper: ApiProvider });
  return {
    send,
    reopen() {
      app.rerender(tree(false));
      app.rerender(tree(true));
    },
  };
}

async function selectCase() {
  click("پرونده‌های من");
  fireEvent.click(await screen.findByRole("button", { name: /C-58/ }));
}

async function submitTransfer() {
  await selectCase();
  await screen.findByLabelText("پیام");
  click("انتقال پرونده");
  const select = await screen.findByRole("combobox", { name: "کارشناس مقصد" });
  fireEvent.change(select, { target: { value: String(target.id) } });
  click("تأیید انتقال");
}

it("keeps a lost-response attempt through route navigation in the same session", async () => {
  const { send, reopen } = setup();
  send
    .mockRejectedValueOnce(new TypeError("response lost"))
    .mockResolvedValueOnce(Response.json(receipt));
  await submitTransfer();
  await screen.findByText(/نتیجهٔ انتقال مشخص نیست/);
  reopen();
  click("بررسی دوبارهٔ انتقال");
  await screen.findByText(/پرونده منتقل شد/);
  const [first, second] = send.mock.calls.map(([options]) => options);
  expect(second.body).toBe(first.body);
  expect(new Headers(second.headers).get("Idempotency-Key")).toBe(
    new Headers(first.headers).get("Idempotency-Key"),
  );
});

it("does not re-enable protected actions from a pre-transfer response after reopening the case", async () => {
  const { send, reopen } = setup();
  send.mockResolvedValueOnce(Response.json(receipt));
  await submitTransfer();
  await screen.findByText(/پرونده منتقل شد/);
  reopen();
  await selectCase();
  await screen.findByText(/امکان ارسال پیام/);
  expect(screen.queryByLabelText("پیام")).toBeNull();
  expect(screen.queryByRole("button", { name: "انتقال پرونده" })).toBeNull();
});
