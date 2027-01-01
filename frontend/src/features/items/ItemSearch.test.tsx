// @vitest-environment jsdom
import {
  cleanup,
  fireEvent,
  render,
  screen,
  within,
} from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { useState } from "react";
import { ApiProvider } from "../../api/ApiProvider";
import { CurrentAccount } from "../accounts/CurrentAccount";
import { createDraftStore } from "../accounts/drafts";
import { ItemSearch } from "./ItemSearch";

afterEach(() => {
  cleanup();
  window.history.replaceState(null, "", "/");
  vi.unstubAllGlobals();
});

const vehicles = [
  { id: 1, plate: "DEMO-01", model: "پژو ۲۰۶", color: "سفید" },
  { id: 2, plate: "DEMO-02", model: "تیبا", color: "نقره‌ای" },
];

function report(id: number, code: string, itemId: number, vehicle = 0) {
  return {
    id,
    tracking_code: code,
    item_id: itemId,
    kind: "earbud_case",
    description: "کیس سفید هندزفری",
    found_location: "صندلی عقب",
    found_at: "2026-01-10T11:10:00Z",
    created_at: "2026-01-10T11:20:00Z",
    vehicle: vehicles[vehicle],
  };
}

const merged = {
  id: 10,
  status: "reserved",
  item_ids: [10, 11],
  reports: [report(1, "F-71", 10), report(2, "F-82", 11)],
};
const mergedDetail = {
  ...merged,
  reports: [
    { ...report(1, "F-71", 10), private_mark: "خراش کوچک کنار لولا" },
    { ...report(2, "F-82", 11), private_mark: "خط باریک روی لولا" },
  ],
};
const independent = {
  id: 12,
  status: "available",
  item_ids: [12],
  reports: [report(3, "F-93", 12, 1)],
};

function defaultFetch(url: string): Response {
  if (url === "/api/v1/vehicles") return Response.json(vehicles);
  if (url === "/api/v1/items/10") return Response.json(mergedDetail);
  if (url === "/api/v1/items/10/matches") return Response.json([]);
  return Response.json([merged, independent]);
}

it("restores the item URL with a fresh account session and reads the active ID again", async () => {
  window.history.replaceState(null, "", "/items");
  const user = { id: 3, role: "operator", display_name: "آزمایشی" } as const;
  let reservationId = 81;
  vi.stubGlobal(
    "fetch",
    vi.fn<typeof fetch>(async (input) => {
      const url = String(input);
      if (url === "/api/v1/me") return Response.json(user);
      if (url === "/api/v1/items/10")
        return Response.json({
          ...mergedDetail,
          active_reservation: {
            reservation_id: reservationId,
            case_id: 5,
            tracking_code: "C-05",
          },
        });
      return defaultFetch(url);
    }),
  );
  function mount() {
    return render(
      <CurrentAccount
        session={{
          user,
          access_token: "test",
          token_type: "bearer",
          expires_in: 1800,
        }}
        drafts={createDraftStore()}
        sessionSignal={new AbortController().signal}
        onReauthenticate={vi.fn()}
      />,
      { wrapper: ApiProvider },
    );
  }
  const first = mount();
  fireEvent.click(
    (await screen.findAllByRole("button", { name: "مشاهدهٔ جزئیات" }))[0],
  );
  await screen.findByText(/شمارهٔ رزرو ۸۱/);
  expect(location.pathname).toBe("/items/10");
  first.unmount();
  reservationId = 82;
  mount();
  await screen.findByText(/شمارهٔ رزرو ۸۲/);
  expect(screen.queryByText(/شمارهٔ رزرو ۸۱/)).toBeNull();
  expect(screen.getByRole("button", { name: "لغو رزرو" })).toBeTruthy();
  fireEvent.click(screen.getByRole("button", { name: "بازگشت به نتایج" }));
  expect(location.pathname).toBe("/items");
});

function setup(handler: (url: string) => Response = defaultFetch) {
  const request = vi.fn<typeof fetch>(async (input) => handler(String(input)));
  vi.stubGlobal("fetch", request);
  const onReauthenticate = vi.fn();
  function SearchWithSelection() {
    const [selected, select] = useState<number | null>(null);
    return (
      <ItemSearch
        selectedItemId={selected}
        onSelectItem={select}
        accountId={3}
        token="test-token"
        sessionSignal={new AbortController().signal}
        onReauthenticate={onReauthenticate}
      />
    );
  }
  render(<SearchWithSelection />, { wrapper: ApiProvider });
  const itemUrls = () =>
    request.mock.calls
      .map(([url]) => String(url))
      .filter((url) => url.startsWith("/api/v1/items"));
  return { request, onReauthenticate, itemUrls };
}

it("requires confirmation, explains conflicting reservations and refreshes after retry", async () => {
  const first = { ...merged, item_ids: [10], reports: [merged.reports[0]] };
  const second = {
    id: 11,
    status: "reserved",
    item_ids: [11],
    reports: [merged.reports[1]],
  };
  let attempts = 0;
  const { request } = setup((url) => {
    if (url === "/api/v1/items/10/merge") {
      attempts++;
      return attempts === 1
        ? Response.json(
            { detail: "Both items have active reservations" },
            { status: 409 },
          )
        : Response.json({ root_item_id: 10, merged_item_id: 11 });
    }
    if (url === "/api/v1/items/10" && attempts < 2)
      return Response.json({ ...first, reports: [mergedDetail.reports[0]] });
    if (url.startsWith("/api/v1/items?") || url === "/api/v1/items")
      return Response.json(attempts === 2 ? [merged] : [first, second]);
    return defaultFetch(url);
  });
  fireEvent.click(
    (await screen.findAllByRole("button", { name: "مشاهدهٔ جزئیات" }))[0],
  );
  fireEvent.click(
    await screen.findByRole("button", { name: "ادغام گزارش تکراری" }),
  );
  const option = await screen.findByRole("option", { name: /F-82/ });
  expect(screen.queryByRole("option", { name: /F-71/ })).toBeNull();
  fireEvent.change(screen.getByLabelText("گزارش مقصد"), {
    target: { value: (option as HTMLOptionElement).value },
  });
  const confirm = screen.getByRole("button", { name: "تأیید ادغام" });
  expect(confirm.hasAttribute("disabled")).toBe(true);
  fireEvent.change(screen.getByLabelText("دلیل ادغام"), {
    target: { value: " تأیید راننده " },
  });
  expect(attempts).toBe(0);
  fireEvent.click(confirm);
  await screen.findByText(/هر دو وسیله رزرو فعال دارند/);
  expect(attempts).toBe(1);
  const sent = request.mock.calls.find(([url]) =>
    String(url).endsWith("/merge"),
  )?.[1];
  expect(sent?.method).toBe("POST");
  expect(JSON.parse(String(sent?.body))).toEqual({
    target_item_id: 11,
    reason: "تأیید راننده",
  });
  expect(new Headers(sent?.headers).has("Idempotency-Key")).toBe(true);
  const firstKey = new Headers(sent?.headers).get("Idempotency-Key");
  fireEvent.click(confirm);
  await screen.findByText(/گزارش‌ها ادغام شدند/);
  const retried = request.mock.calls.filter(([url]) =>
    String(url).endsWith("/merge"),
  )[1]?.[1];
  expect(new Headers(retried?.headers).get("Idempotency-Key")).toBe(firstKey);
  await screen.findByText(/۲ گزارش ادغام‌شده|2 گزارش ادغام‌شده/);
});

it("refreshes search, both item details and matches after a merge conflict", async () => {
  const source = {
    id: 11,
    status: "available",
    item_ids: [11],
    reports: [merged.reports[1]],
  };
  const target = {
    id: 10,
    status: "available",
    item_ids: [10],
    reports: [merged.reports[0]],
  };
  let mergeRequested = false;
  let itemReads = 0;
  let matchReads = 0;
  let listReads = 0;
  const { request } = setup((url) => {
    if (url === "/api/v1/items/11/merge") {
      mergeRequested = true;
      return Response.json({ detail: "Item state changed" }, { status: 409 });
    }
    if (url === "/api/v1/items/11") {
      itemReads++;
      return Response.json(
        mergeRequested
          ? { ...mergedDetail, active_reservation: null }
          : {
              ...source,
              reports: [{ ...source.reports[0], private_mark: "نشان" }],
              active_reservation: null,
            },
      );
    }
    if (url === "/api/v1/items/10")
      return Response.json({ ...mergedDetail, active_reservation: null });
    if (url === "/api/v1/items/11/matches") {
      matchReads++;
      return Response.json(mergeRequested ? [] : []);
    }
    if (url === "/api/v1/items/10/matches") {
      matchReads++;
      return Response.json([]);
    }
    if (url === "/api/v1/items")
      return Response.json(mergeRequested ? [merged, independent] : [source]);
    if (url.startsWith("/api/v1/items?")) {
      listReads++;
      return Response.json(
        mergeRequested ? [merged, independent] : [target, source, independent],
      );
    }
    return defaultFetch(url);
  });

  fireEvent.click(
    (await screen.findAllByRole("button", { name: "مشاهدهٔ جزئیات" }))[0],
  );
  fireEvent.click(
    await screen.findByRole("button", { name: "ادغام گزارش تکراری" }),
  );
  const option = await screen.findByRole("option", { name: /F-71/ });
  fireEvent.change(screen.getByLabelText("گزارش مقصد"), {
    target: { value: (option as HTMLOptionElement).value },
  });
  fireEvent.change(screen.getByLabelText("دلیل ادغام"), {
    target: { value: "تأیید هم‌زمانی" },
  });
  fireEvent.click(screen.getByRole("button", { name: "تأیید ادغام" }));

  await screen.findByText("گزارش‌ها ادغام شدند.");
  expect(itemReads).toBeGreaterThan(1);
  expect(matchReads).toBeGreaterThan(1);
  expect(listReads).toBeGreaterThan(1);
  const requestedUrls = request.mock.calls.map(([url]) => String(url));
  expect(requestedUrls).toContain("/api/v1/items/10");
  expect(requestedUrls).toContain("/api/v1/items/10/matches");
  expect(requestedUrls).toContain("/api/v1/items/11/matches");
  const mergeRequest = request.mock.calls.find(([url]) =>
    String(url).endsWith("/merge"),
  );
  expect(
    new Headers(mergeRequest?.[1]?.headers).get("Idempotency-Key"),
  ).toBeTruthy();
});

it("recovers a lost merge response from shared server membership when the source remains root", async () => {
  const source = {
    id: 11,
    status: "reserved",
    item_ids: [11],
    reports: [merged.reports[1]],
  };
  const target = {
    id: 10,
    status: "available",
    item_ids: [10],
    reports: [merged.reports[0]],
  };
  let mergeRequested = false;
  const { request } = setup((url) => {
    if (url === "/api/v1/items/11/merge") {
      mergeRequested = true;
      throw new TypeError("network disconnected after server commit");
    }
    if (url === "/api/v1/items/11")
      return Response.json(
        mergeRequested
          ? {
              ...mergedDetail,
              id: 11,
              item_ids: [11, 10],
              active_reservation: null,
            }
          : { ...source, active_reservation: null },
      );
    if (url === "/api/v1/items/10")
      return Response.json({ ...mergedDetail, active_reservation: null });
    if (url.endsWith("/matches")) return Response.json([]);
    if (url === "/api/v1/items") return Response.json([source]);
    if (url.startsWith("/api/v1/items?"))
      return Response.json(
        mergeRequested
          ? [{ ...merged, id: 11, item_ids: [11, 10] }, independent]
          : [target, source, independent],
      );
    return defaultFetch(url);
  });

  fireEvent.click(
    (await screen.findAllByRole("button", { name: "مشاهدهٔ جزئیات" }))[0],
  );
  fireEvent.click(
    await screen.findByRole("button", { name: "ادغام گزارش تکراری" }),
  );
  const option = await screen.findByRole("option", { name: /F-71/ });
  fireEvent.change(screen.getByLabelText("گزارش مقصد"), {
    target: { value: (option as HTMLOptionElement).value },
  });
  fireEvent.change(screen.getByLabelText("دلیل ادغام"), {
    target: { value: "رزرو مبدأ باید مرجع بماند" },
  });
  fireEvent.click(screen.getByRole("button", { name: "تأیید ادغام" }));

  await screen.findByText("گزارش‌ها ادغام شدند.");
  expect(
    screen.queryByText(
      "نتیجهٔ ادغام مشخص نیست. همان درخواست را دوباره بفرستید.",
    ),
  ).toBeNull();
  expect(
    request.mock.calls.filter(([url]) => String(url).endsWith("/merge")),
  ).toHaveLength(1);
});

it("shows merged codes as one item and the second car's code separately", async () => {
  setup();
  expect(await screen.findByText("F-71")).toBeTruthy();
  const results = screen.getByRole("list", { name: "نتایج جست‌وجو" });
  expect(results.children).toHaveLength(2);
  expect(within(results).getByText("F-71")).toBeTruthy();
  expect(within(results).getByText("F-82")).toBeTruthy();
  expect(within(results).getByText("F-93")).toBeTruthy();
  expect(
    within(results).getByText("2 گزارش ادغام‌شده در یک وسیله"),
  ).toBeTruthy();
  expect(within(results).getByText("رزروشده")).toBeTruthy();
  expect(within(results).getByText("آزاد")).toBeTruthy();
  // The search list never receives or renders the driver's private mark.
  expect(document.body.textContent).not.toContain("خراش کوچک کنار لولا");
  expect(document.body.textContent).not.toContain("private_mark");
});

it("sends encoded code, vehicle, kind and status filters and clears them", async () => {
  const { itemUrls } = setup();
  await screen.findByText("F-71");
  await screen.findByRole("option", { name: "تیبا، نقره‌ای (DEMO-02)" });

  fireEvent.change(screen.getByLabelText("کد گزارش"), {
    target: { value: " F-7&1 " },
  });
  fireEvent.change(screen.getByLabelText("خودرو"), { target: { value: "2" } });
  fireEvent.change(screen.getByLabelText("نوع وسیله"), {
    target: { value: "wallet" },
  });
  fireEvent.change(screen.getByLabelText("وضعیت"), {
    target: { value: "reserved" },
  });
  fireEvent.click(screen.getByRole("button", { name: "جست‌وجو" }));
  await vi.waitFor(() => expect(itemUrls()).toHaveLength(2));
  expect(itemUrls()[1]).toBe(
    "/api/v1/items?tracking_code=F-7%261&vehicle_id=2&kind=wallet&status=reserved",
  );

  fireEvent.click(screen.getByRole("button", { name: "پاک کردن فیلترها" }));
  await screen.findByText("F-71");
  expect(itemUrls().at(-1)).toBe("/api/v1/items");
  expect((screen.getByLabelText("کد گزارش") as HTMLInputElement).value).toBe(
    "",
  );
});

it("opens item details with private marks and keeps filters when returning", async () => {
  const { itemUrls } = setup();
  await screen.findByText("F-71");

  fireEvent.change(screen.getByLabelText("کد گزارش"), {
    target: { value: "F-71" },
  });
  fireEvent.click(screen.getByRole("button", { name: "جست‌وجو" }));
  await vi.waitFor(() => expect(itemUrls()).toHaveLength(2));

  const detailButtons = await screen.findAllByRole("button", {
    name: "مشاهدهٔ جزئیات",
  });
  fireEvent.click(detailButtons[0]);

  expect(await screen.findByText("خراش کوچک کنار لولا")).toBeTruthy();
  expect(screen.getByText("خط باریک روی لولا")).toBeTruthy();
  expect(screen.getAllByText("شرح: کیس سفید هندزفری")).toHaveLength(2);
  expect(itemUrls()).toContain("/api/v1/items/10");

  fireEvent.click(screen.getByRole("button", { name: "بازگشت به نتایج" }));
  expect(await screen.findByText("F-71")).toBeTruthy();
  expect((screen.getByLabelText("کد گزارش") as HTMLInputElement).value).toBe(
    "F-71",
  );
});

it("compares a passenger report against the matching driver reports without merging", async () => {
  const match = {
    case_id: 7,
    tracking_code: "C-01",
    vehicle: vehicles[0],
    kind: "earbud_case",
    trip_ended_at: "2026-01-10T11:00:00Z",
    passenger_text: "کیس سفیدم را روی صندلی جا گذاشتم.",
    report_codes: ["F-71", "F-82"],
    reason: "خودرو و نوع وسیله یکسان‌اند. فاصلهٔ زمانی: ۱۰ دقیقه.",
  };
  const { request } = setup((url) =>
    url === "/api/v1/items/10/matches"
      ? Response.json([match])
      : defaultFetch(url),
  );
  await screen.findByText("F-71");
  fireEvent.click(screen.getAllByRole("button", { name: "مشاهدهٔ جزئیات" })[0]);
  const list = await screen.findByRole("list", { name: "پرونده‌های مشابه" });
  expect(list.children).toHaveLength(1);
  expect(list.textContent).toContain("C-01");
  expect(list.textContent).toContain("DEMO-01");
  expect(list.textContent).toContain("F-71");
  expect(list.textContent).toContain("F-82");
  expect(list.textContent).toContain(match.passenger_text);
  expect(list.textContent).toContain(match.reason);
  expect(list.querySelector("time")?.dateTime).toBe(match.trip_ended_at);
  expect(list.textContent).not.toContain("لولا");
  expect(within(list).queryByRole("button", { name: /ادغام/ })).toBeNull();
  expect(screen.queryByRole("button", { name: "تأیید ادغام" })).toBeNull();
  expect(
    request.mock.calls.every(([, init]) => (init?.method ?? "GET") === "GET"),
  ).toBe(true);
});

it("retries matches independently and keeps the report when there are no matches", async () => {
  let failed = true;
  setup((url) =>
    failed && url.endsWith("/matches")
      ? Response.json({ detail: "error" }, { status: 500 })
      : defaultFetch(url),
  );
  await screen.findByText("F-71");
  fireEvent.click(screen.getAllByRole("button", { name: "مشاهدهٔ جزئیات" })[0]);
  const alert = await screen.findByRole("alert");
  failed = false;
  fireEvent.click(within(alert).getByRole("button", { name: "تلاش دوباره" }));
  expect(await screen.findByText("پروندهٔ مشابهی پیدا نشد.")).toBeTruthy();
  expect(screen.getByText("خراش کوچک کنار لولا")).toBeTruthy();
});

it("shows not found state when item detail returns 404", async () => {
  setup((url) => {
    if (url === "/api/v1/vehicles") return Response.json(vehicles);
    if (url === "/api/v1/items/10") {
      return Response.json({ detail: "Item not found" }, { status: 404 });
    }
    return Response.json([merged, independent]);
  });
  await screen.findByText("F-71");
  fireEvent.click(screen.getAllByRole("button", { name: "مشاهدهٔ جزئیات" })[0]);
  const alert = await screen.findByRole("alert");
  expect(alert.textContent).toContain("این وسیله پیدا نشد.");
});

it("shows a clear empty state", async () => {
  setup((url) =>
    url === "/api/v1/vehicles" ? Response.json(vehicles) : Response.json([]),
  );
  expect(
    await screen.findByText("وسیله‌ای با این فیلترها پیدا نشد."),
  ).toBeTruthy();
});

it.each([401, 403])("asks to sign in again on HTTP %i", async (status) => {
  const { onReauthenticate } = setup((url) =>
    url === "/api/v1/vehicles"
      ? Response.json(vehicles)
      : Response.json({ detail: "Forbidden" }, { status }),
  );
  const alert = await screen.findByRole("alert");
  expect(alert.textContent).toContain("حساب کارشناس");
  fireEvent.click(screen.getByRole("button", { name: "ورود دوباره" }));
  expect(onReauthenticate).toHaveBeenCalledTimes(1);
});

it("shows retry when vehicle list fails to load", async () => {
  let failVehicles = true;
  setup((url) => {
    if (url === "/api/v1/vehicles") {
      return failVehicles
        ? Response.json({ detail: "Server error" }, { status: 500 })
        : Response.json(vehicles);
    }
    return Response.json([merged]);
  });
  const alert = await screen.findByRole("alert");
  expect(alert.textContent).toContain("دریافت فهرست خودروها انجام نشد.");
  failVehicles = false;
  fireEvent.click(within(alert).getByRole("button", { name: "تلاش دوباره" }));
  expect(
    await screen.findByRole("option", { name: "تیبا، نقره‌ای (DEMO-02)" }),
  ).toBeTruthy();
});

it("handles validation errors without echoing details", async () => {
  setup((url) =>
    url === "/api/v1/vehicles"
      ? Response.json(vehicles)
      : Response.json(
          { detail: [{ loc: ["query", "kind"], msg: "private-message" }] },
          { status: 422 },
        ),
  );
  const alert = await screen.findByRole("alert");
  expect(alert.textContent).toContain("فیلترهای جست‌وجو معتبر نیستند");
  expect(document.body.textContent).not.toContain("private-message");
});
