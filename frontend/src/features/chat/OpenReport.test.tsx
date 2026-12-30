// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { it, expect, vi, afterEach } from "vitest";
import { ApiProvider } from "../../api/ApiProvider";
import { OpenReport } from "./OpenReport";
afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});
it("retries the same first message after a lost response", async () => {
  const request = vi
    .fn()
    .mockRejectedValueOnce(new Error("offline"))
    .mockResolvedValueOnce(
      Response.json({ case_id: 5, tracking_code: "C-55" }),
    );
  vi.stubGlobal("fetch", request);
  render(
    <OpenReport
      tripId={7}
      accountId={2}
      token="test"
      sessionSignal={new AbortController().signal}
      onReauthenticate={vi.fn()}
    />,
    { wrapper: ApiProvider },
  );
  fireEvent.change(screen.getByLabelText("نوع وسیله"), {
    target: { value: "keys" },
  });
  fireEvent.change(screen.getByLabelText("شرح وسیلهٔ گمشده"), {
    target: { value: "کلید" },
  });
  fireEvent.click(screen.getByRole("button"));
  await screen.findByRole("alert");
  fireEvent.click(screen.getByRole("button"));
  await screen.findByText("C-55");
  expect(request.mock.calls[0][1].body).toBe(request.mock.calls[1][1].body);
  expect(JSON.parse(request.mock.calls[1][1].body)).toEqual({
    trip_id: 7,
    kind: "keys",
    body: "کلید",
    client_message_id: request.mock.calls[0][1].headers.get("Idempotency-Key"),
  });
});
