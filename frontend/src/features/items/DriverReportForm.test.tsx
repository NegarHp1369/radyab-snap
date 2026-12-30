// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { ApiProvider } from "../../api/ApiProvider";
import { DriverReportForm } from "./DriverReportForm";

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

const vehicles = [
  { id: 1, plate: "DEMO-01", model: "پژو ۲۰۶", color: "سفید" },
  { id: 2, plate: "DEMO-02", model: "تیبا", color: "نقره‌ای" },
];

function renderForm(onReauthenticate = vi.fn()) {
  const controller = new AbortController();
  render(
    <DriverReportForm
      accountId={3}
      token="mock-token"
      sessionSignal={controller.signal}
      onReauthenticate={onReauthenticate}
    />,
    { wrapper: ApiProvider },
  );
  return { onReauthenticate };
}

function fillValidFields() {
  fireEvent.change(screen.getByLabelText("خودرو"), {
    target: { value: "1" },
  });
  fireEvent.change(screen.getByLabelText("نوع وسیله"), {
    target: { value: "earbud_case" },
  });
  fireEvent.change(screen.getByLabelText("شرح وسیله"), {
    target: { value: "کیس سفید هندزفری" },
  });
  fireEvent.change(screen.getByLabelText("محل پیدا شدن"), {
    target: { value: "صندلی عقب" },
  });
  fireEvent.change(screen.getByLabelText("زمان پیدا شدن"), {
    target: { value: "2026-01-10T11:10" },
  });
  fireEvent.change(screen.getByLabelText("نشانهٔ خصوصی راننده (محرمانه)"), {
    target: { value: "خراش ریز کنار لولا" },
  });
}

it("loads vehicles and submits a driver report with timezone-aware found_at", async () => {
  const request = vi
    .fn()
    .mockResolvedValueOnce(Response.json(vehicles))
    .mockResolvedValueOnce(
      Response.json(
        {
          id: 10,
          tracking_code: "F-1A2B3C4D",
          item_id: 20,
          vehicle_id: 1,
          recorded_by: 3,
          kind: "earbud_case",
          description: "کیس سفید هندزفری",
          found_location: "صندلی عقب",
          found_at: new Date("2026-01-10T11:10").toISOString(),
          private_mark: "خراش ریز کنار لولا",
          created_at: "2026-01-10T12:00:00Z",
          updated_at: "2026-01-10T12:00:00Z",
          vehicle: vehicles[0],
        },
        { status: 201 },
      ),
    );
  vi.stubGlobal("fetch", request);
  renderForm();

  await screen.findByRole("heading", { name: "ثبت گزارش راننده" });
  expect(request).toHaveBeenCalledWith(
    "/api/v1/vehicles",
    expect.objectContaining({ method: "GET", signal: expect.any(AbortSignal) }),
  );
  expect(request.mock.calls[0][1].headers.get("Authorization")).toBe(
    "Bearer mock-token",
  );

  fillValidFields();
  fireEvent.click(screen.getByRole("button", { name: "ثبت گزارش راننده" }));

  const status = await screen.findByRole("status");
  expect(status.textContent).toContain("F-1A2B3C4D");
  expect(request).toHaveBeenCalledTimes(2);
  expect(request).toHaveBeenLastCalledWith(
    "/api/v1/driver-reports",
    expect.objectContaining({
      method: "POST",
      body: JSON.stringify({
        vehicle_id: 1,
        kind: "earbud_case",
        description: "کیس سفید هندزفری",
        found_location: "صندلی عقب",
        found_at: new Date("2026-01-10T11:10").toISOString(),
        private_mark: "خراش ریز کنار لولا",
      }),
    }),
  );
  expect(
    (screen.getByLabelText("شرح وسیله") as HTMLTextAreaElement).value,
  ).toBe("");
  expect(
    (
      screen.getByLabelText(
        "نشانهٔ خصوصی راننده (محرمانه)",
      ) as HTMLTextAreaElement
    ).value,
  ).toBe("");
});

it("blocks whitespace-only private_mark before sending the request", async () => {
  const request = vi.fn().mockResolvedValueOnce(Response.json(vehicles));
  vi.stubGlobal("fetch", request);
  renderForm();

  await screen.findByRole("heading", { name: "ثبت گزارش راننده" });
  fillValidFields();
  fireEvent.change(screen.getByLabelText("نشانهٔ خصوصی راننده (محرمانه)"), {
    target: { value: "   " },
  });
  fireEvent.click(screen.getByRole("button", { name: "ثبت گزارش راننده" }));

  expect((await screen.findByRole("alert")).textContent).toContain(
    "نشانهٔ خصوصی",
  );
  expect(request).toHaveBeenCalledTimes(1);
});

it("requests reauthentication when submission returns 401", async () => {
  const request = vi
    .fn()
    .mockResolvedValueOnce(Response.json(vehicles))
    .mockResolvedValueOnce(
      Response.json(
        { detail: "Invalid authentication credentials" },
        { status: 401 },
      ),
    );
  vi.stubGlobal("fetch", request);
  const { onReauthenticate } = renderForm();

  await screen.findByRole("heading", { name: "ثبت گزارش راننده" });
  fillValidFields();
  fireEvent.click(screen.getByRole("button", { name: "ثبت گزارش راننده" }));

  await vi.waitFor(() => expect(onReauthenticate).toHaveBeenCalledTimes(1));
});

it("shows an access error and reauth action when vehicle loading returns 403", async () => {
  const request = vi
    .fn()
    .mockResolvedValueOnce(
      Response.json({ detail: "Forbidden" }, { status: 403 }),
    );
  vi.stubGlobal("fetch", request);
  const { onReauthenticate } = renderForm();

  expect((await screen.findByRole("alert")).textContent).toContain("کارشناس");
  fireEvent.click(screen.getByRole("button", { name: "ورود دوباره" }));
  expect(onReauthenticate).toHaveBeenCalledTimes(1);
});
