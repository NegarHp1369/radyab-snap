// @vitest-environment jsdom
import {
  cleanup,
  fireEvent,
  render,
  screen,
  waitFor,
} from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { ApiProvider } from "../../api/ApiProvider";
import { ItemDetailPanel } from "../items/ItemDetailPanel";

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

const mine = "/api/v1/cases?status=in_progress&mine=true";
const item = { id: 10, status: "available", item_ids: [10], reports: [] };
const cases = [
  { id: 5, tracking_code: "C-05", kind: "keys", status: "in_progress" },
  { id: 6, tracking_code: "C-06", kind: "wallet", status: "in_progress" },
];

function setup(
  respond: (url: string) => Response | Promise<Response> | undefined = () =>
    undefined,
) {
  const posts: RequestInit[] = [];
  const request = vi.fn<typeof fetch>(async (input, init) => {
    const url = String(input);
    if (init?.method === "POST") posts.push(init);
    const response = respond(url);
    if (response) return response;
    if (url === "/api/v1/items/10") return Response.json(item);
    if (url.endsWith("/matches")) return Response.json([]);
    if (url === mine) return Response.json(cases);
    for (const row of cases) {
      const path = "/api/v1/cases/" + row.id;
      if (url === path)
        return Response.json({
          ...row,
          case_id: row.id,
          chat_version: 12,
          operator: { id: 3 },
        });
      if (url === path + "/messages?after=0")
        return Response.json([
          { body: "پیام " + row.tracking_code, sender: "passenger" },
        ]);
    }
    throw new Error("Unexpected request " + url);
  });
  vi.stubGlobal("fetch", request);
  const onReauthenticate = vi.fn();
  render(
    <ItemDetailPanel
      accountId={3}
      token="test-token"
      sessionSignal={new AbortController().signal}
      itemId={10}
      onBack={vi.fn()}
      onReauthenticate={onReauthenticate}
    />,
    { wrapper: ApiProvider },
  );
  return { posts, request, onReauthenticate };
}

async function open() {
  fireEvent.click(
    await screen.findByRole("button", { name: "رزرو برای مسافر" }),
  );
}
const submit = () =>
  screen.getByRole<HTMLButtonElement>("button", { name: "ثبت رزرو" });
const reason = () =>
  screen.getByLabelText<HTMLTextAreaElement>("دلیل داخلی رزرو");
async function choose() {
  await open();
  const select = await screen.findByRole("combobox", { name: "پرونده‌های من" });
  expect(select.textContent).toMatch(/C-05.*دسته‌کلید/);
  fireEvent.change(select, { target: { value: "5" } });
  await screen.findByText("پیام C-05");
  fireEvent.change(reason(), { target: { value: "  نشانه مطابقت دارد  " } });
}

const reservePath = "/api/v1/items/10/reservations";
it("posts the reviewed version once, then updates the item and shows the receipt", async () => {
  let finish!: (response: Response) => void;
  const response = new Promise<Response>((resolve) => {
    finish = resolve;
  });
  let reserved = false;
  const { posts } = setup((url) => {
    if (url === reservePath) return response;
    if (url === "/api/v1/items/10" && reserved)
      return Response.json({ ...item, status: "reserved" });
  });
  await choose();
  fireEvent.change(reason(), { target: { value: "  " } });
  expect(submit().disabled).toBe(true);
  fireEvent.change(reason(), { target: { value: "  نشانه مطابقت دارد  " } });
  fireEvent.click(submit());
  const sending = await screen.findByRole<HTMLButtonElement>("button", {
    name: "در حال ثبت رزرو…",
  });
  expect(sending.disabled).toBe(true);
  fireEvent.click(sending);
  expect(posts).toHaveLength(1);
  expect(JSON.parse(String(posts[0].body))).toEqual({
    case_id: 5,
    chat_version: 12,
    reason: "نشانه مطابقت دارد",
  });
  const headers = new Headers(posts[0].headers);
  expect(headers.get("Authorization")).toBe("Bearer test-token");
  expect(headers.get("Idempotency-Key")).toMatch(/^[0-9a-f-]{36}$/);
  reserved = true;
  finish(Response.json({ reservation_id: 81 }, { status: 201 }));
  await screen.findByText("رزروشده");
  expect(await screen.findByText(/شمارهٔ رزرو ۸۱/)).toBeTruthy();
  expect(screen.queryByRole("textbox")).toBeNull();
});

it("replays exactly the same request after a lost response", async () => {
  let lost = true;
  const { posts } = setup((url) => {
    if (url !== reservePath) return;
    if (lost) {
      lost = false;
      throw new TypeError("connection lost");
    }
    return Response.json({ reservation_id: 81 }, { status: 201 });
  });
  await choose();
  fireEvent.click(submit());
  const retry = await screen.findByRole("button", { name: "تلاش دوباره" });
  expect(screen.queryByRole("textbox")).toBeNull();
  fireEvent.click(retry);
  await screen.findByText(/رزرو ثبت شد/);
  expect(posts).toHaveLength(2);
  expect(posts[0].body).toBe(posts[1].body);
  expect(new Headers(posts[0].headers).get("Idempotency-Key")).toEqual(
    new Headers(posts[1].headers).get("Idempotency-Key"),
  );
});

it("separates private drafts by case and ignores late chat responses", async () => {
  let finish!: (response: Response) => void;
  const delayed = new Promise<Response>((resolve) => {
    finish = resolve;
  });
  const { request } = setup((url) =>
    url === "/api/v1/cases/6/messages?after=0" ? delayed : undefined,
  );
  await choose();
  const select = screen.getByRole("combobox");
  fireEvent.change(select, { target: { value: "6" } });
  expect(reason().value).toBe("");
  expect(submit().disabled).toBe(true);
  fireEvent.change(reason(), { target: { value: "پیش‌نویس دوم" } });
  await waitFor(() =>
    expect(request).toHaveBeenCalledWith(
      "/api/v1/cases/6/messages?after=0",
      expect.anything(),
    ),
  );
  fireEvent.change(select, { target: { value: "5" } });
  finish(Response.json([{ body: "پاسخ دیررس", sender: "passenger" }]));
  await screen.findByText("پیام C-05");
  expect(screen.queryByText("پاسخ دیررس")).toBeNull();
  expect(reason().value.trim()).toBe("نشانه مطابقت دارد");
});

it("does not read the chat when the case has moved to another operator", async () => {
  const { request } = setup((url) =>
    url === "/api/v1/cases/5"
      ? Response.json({
          case_id: 5,
          status: "in_progress",
          operator: { id: 23 },
          chat_version: 12,
        })
      : undefined,
  );
  await open();
  fireEvent.change(await screen.findByRole("combobox"), {
    target: { value: "5" },
  });
  await screen.findByText(/دسترسی ندارید/);
  expect(submit().disabled).toBe(true);
  expect(
    request.mock.calls.some(([url]) => String(url).includes("/messages")),
  ).toBe(false);
});

it("keeps the receipt even when the subsequent item refresh fails", async () => {
  let posted = false;
  const { posts } = setup((url) => {
    if (url === reservePath) {
      posted = true;
      return Response.json({ reservation_id: 81 }, { status: 201 });
    }
    if (posted && url === "/api/v1/items/10")
      return new Response(null, { status: 503 });
  });
  await choose();
  fireEvent.click(submit());
  await screen.findByRole("alert");
  expect(screen.getByText(/شمارهٔ رزرو ۸۱/)).toBeTruthy();
  expect(posts).toHaveLength(1);
});

it("does not offer a write when no assigned case is in progress", async () => {
  setup((url) => (url === mine ? Response.json([]) : undefined));
  await open();
  await screen.findByText(/پرونده‌ای در حال پیگیری ندارید/);
  expect(screen.queryByRole("button", { name: "ثبت رزرو" })).toBeNull();
});

it.each([
  { ...item, status: "reserved" },
  { ...item, status: "delivered" },
  { ...item, id: 21 },
])(
  "does not offer a reservation for an unavailable item or an old alias ($status, $id)",
  async (data) => {
    const { request, posts } = setup((url) =>
      url === "/api/v1/items/10" ? Response.json(data) : undefined,
    );
    await screen.findByText(/وضعیت مرجع/);
    expect(
      screen.queryByRole("button", { name: "رزرو برای مسافر" }),
    ).toBeNull();
    expect(request).not.toHaveBeenCalledWith(mine, expect.anything());
    expect(posts).toHaveLength(0);
  },
);

it.each([
  [403, "Forbidden", /دسترسی ندارید/],
  [409, "Item or case already reserved or delivered", /قبلاً رزرو یا تحویل/],
] as const)("blocks resubmission after %i %s", async (status, detail, text) => {
  const { posts } = setup((url) =>
    url === reservePath ? Response.json({ detail }, { status }) : undefined,
  );
  await choose();
  fireEvent.click(submit());
  await screen.findByText(text);
  expect(submit().disabled).toBe(true);
  if (status === 403) {
    expect(screen.queryByText("پیام C-05")).toBeNull();
    expect(screen.queryByRole("textbox")).toBeNull();
  }
  expect(posts).toHaveLength(1);
});

it("reauthenticates after an expired session", async () => {
  const { onReauthenticate } = setup((url) =>
    url === reservePath
      ? Response.json({ detail: "Unauthorized" }, { status: 401 })
      : undefined,
  );
  await choose();
  fireEvent.click(submit());
  await waitFor(() => expect(onReauthenticate).toHaveBeenCalledOnce());
});

it("keeps the reason but requires review and a new submission after a chat conflict", async () => {
  let changed = false;
  const { posts } = setup((url) => {
    if (url === "/api/v1/items/10/reservations") {
      if (changed)
        return Response.json({ reservation_id: 81 }, { status: 201 });
      changed = true;
      return Response.json(
        { detail: "Chat version conflict" },
        { status: 409 },
      );
    }
    if (changed && url === "/api/v1/cases/5")
      return Response.json({
        case_id: 5,
        operator: { id: 3 },
        status: "in_progress",
        chat_version: 13,
      });
    if (changed && url.endsWith("/messages?after=0"))
      return Response.json([{ body: "پیام تازه", sender: "passenger" }]);
  });
  await choose();
  fireEvent.click(submit());
  const review = await screen.findByRole("button", { name: "بازبینی گفت‌وگو" });
  expect(submit().disabled).toBe(true);
  fireEvent.click(review);
  await screen.findByText("پیام تازه");
  expect(reason().value.trim()).toBe("نشانه مطابقت دارد");
  expect(posts).toHaveLength(1);
  fireEvent.click(submit());
  await screen.findByText(/رزرو ثبت شد/);
  expect(
    posts.map((post) => JSON.parse(String(post.body)).chat_version),
  ).toEqual([12, 13]);
  expect(new Headers(posts[0].headers).get("Idempotency-Key")).not.toBe(
    new Headers(posts[1].headers).get("Idempotency-Key"),
  );
});

const active = {
  ...item,
  status: "reserved",
  active_reservation: { reservation_id: 81, case_id: 5, tracking_code: "C-05" },
};
const cancelPath = "/api/v1/reservations/81/cancel";
const cancelled = { reservation_id: 81, status: "cancelled" };
const cancelButton = () => screen.findByRole("button", { name: "لغو رزرو" });
const confirmCancel = () =>
  screen.getByRole<HTMLButtonElement>("button", { name: "تأیید لغو رزرو" });
async function fillCancellation() {
  fireEvent.click(await cancelButton());
  const input = screen.getByLabelText<HTMLTextAreaElement>("دلیل داخلی لغو");
  fireEvent.change(input, { target: { value: "  بررسی دوباره  " } });
  return input;
}

it("recovers the exact target on page load, confirms once and refreshes availability", async () => {
  let released = false;
  let finish!: (response: Response) => void;
  const pause = new Promise<Response>((resolve) => {
    finish = resolve;
  });
  const { posts } = setup((url) => {
    if (url === "/api/v1/items/10")
      return Response.json(released ? item : active);
    if (url === cancelPath) return pause;
  });
  const button = await cancelButton();
  expect(screen.getByText("C-05")).toBeTruthy();
  expect(screen.getByText(/شمارهٔ رزرو ۸۱/)).toBeTruthy();
  fireEvent.click(button);
  expect(confirmCancel().disabled).toBe(true);
  fireEvent.change(screen.getByLabelText("دلیل داخلی لغو"), {
    target: { value: "   " },
  });
  expect(confirmCancel().disabled).toBe(true);
  fireEvent.click(screen.getByRole("button", { name: "انصراف" }));
  expect(posts).toHaveLength(0);
  await fillCancellation();
  const confirm = confirmCancel();
  fireEvent.click(confirm);
  fireEvent.click(confirm);
  await screen.findByText("در حال لغو رزرو…");
  expect(posts).toHaveLength(1);
  expect(JSON.parse(String(posts[0].body))).toEqual({ reason: "بررسی دوباره" });
  const headers = new Headers(posts[0].headers);
  expect(headers.get("Authorization")).toBe("Bearer test-token");
  expect(headers.get("Idempotency-Key")).toMatch(/^[0-9a-f-]{36}$/);
  released = true;
  finish(Response.json(cancelled));
  await screen.findByText(/رزرو شمارهٔ ۸۱ لغو شد/);
  await screen.findByText("آزاد");
  expect(
    await screen.findByRole("button", { name: "رزرو برای مسافر" }),
  ).toBeTruthy();
  expect(screen.queryByRole("button", { name: "لغو رزرو" })).toBeNull();
  expect(screen.queryByRole("textbox")).toBeNull();
});

it("retries a lost cancellation with the same key, reservation ID and private reason", async () => {
  let lost = true;
  let released = false;
  const { posts } = setup((url) => {
    if (url === "/api/v1/items/10")
      return Response.json(released ? item : active);
    if (url === cancelPath) {
      if (lost) {
        lost = false;
        throw new TypeError("lost response");
      }
      released = true;
      return Response.json(cancelled);
    }
  });
  await fillCancellation();
  fireEvent.click(confirmCancel());
  const retryCancel = await screen.findByRole("button", {
    name: "تلاش دوباره",
  });
  expect(screen.queryByRole("textbox")).toBeNull();
  fireEvent.click(retryCancel);
  await screen.findByText(/رزرو شمارهٔ ۸۱ لغو شد/);
  expect(posts).toHaveLength(2);
  expect(posts[1].body).toBe(posts[0].body);
  expect(new Headers(posts[1].headers).get("Idempotency-Key")).toEqual(
    new Headers(posts[0].headers).get("Idempotency-Key"),
  );
});

it.each([403, 409])(
  "drops the stale form after %i and never targets the next reservation",
  async (status) => {
    let changed = false;
    const { posts } = setup((url) => {
      if (url === "/api/v1/items/10")
        return Response.json(
          changed
            ? {
                ...active,
                active_reservation:
                  status === 403
                    ? null
                    : { reservation_id: 82, case_id: 6, tracking_code: "C-06" },
              }
            : active,
        );
      if (url === cancelPath) {
        changed = true;
        return Response.json({ detail: "conflict" }, { status });
      }
    });
    await fillCancellation();
    fireEvent.click(confirmCancel());
    await screen.findByRole("alert");
    await waitFor(() => expect(screen.queryByText("C-05")).toBeNull());
    if (status === 403) {
      expect(screen.queryByRole("button", { name: "لغو رزرو" })).toBeNull();
    } else {
      await screen.findByText("C-06");
      fireEvent.click(await cancelButton());
      expect(
        screen.getByLabelText<HTMLTextAreaElement>("دلیل داخلی لغو").value,
      ).toBe("");
      expect(confirmCancel().disabled).toBe(true);
    }
    expect(posts).toHaveLength(1);
  },
);

it("requires login again if the cancellation session expired", async () => {
  const { onReauthenticate } = setup((url) => {
    if (url === "/api/v1/items/10") return Response.json(active);
    if (url === cancelPath) return new Response(null, { status: 401 });
  });
  await fillCancellation();
  fireEvent.click(confirmCancel());
  await waitFor(() => expect(onReauthenticate).toHaveBeenCalledOnce());
});

it.each([
  { ...active, active_reservation: null },
  { ...active, status: "delivered" },
  { ...active, id: 12 },
])(
  "hides reservation actions for a missing target, delivery or merged alias ($status, $id)",
  async (data) => {
    setup((url) =>
      url === "/api/v1/items/10" ? Response.json(data) : undefined,
    );
    await screen.findByText(/وضعیت مرجع/);
    expect(screen.queryByRole("button", { name: "لغو رزرو" })).toBeNull();
    expect(screen.queryByRole("button", { name: "ثبت تحویل" })).toBeNull();
  },
);

const deliveryPath = "/api/v1/reservations/81/deliver";
const delivered = { ...item, status: "delivered", active_reservation: null };
const receipt = { reservation_id: 81, status: "delivered" };

async function openDelivery() {
  fireEvent.click(await screen.findByRole("button", { name: "ثبت تحویل" }));
  return screen.getByRole<HTMLButtonElement>("button", { name: "تأیید تحویل" });
}

it("confirms the active reservation once, closes the case and refreshes the item", async () => {
  let finish!: (response: Response) => void;
  const pause = new Promise<Response>((resolve) => {
    finish = resolve;
  });
  let done = false;
  const { posts } = setup((url) => {
    if (url === "/api/v1/items/10")
      return Response.json(done ? delivered : active);
    if (url === deliveryPath) return pause;
  });
  await openDelivery();
  expect(screen.getByText("C-05")).toBeTruthy();
  expect(screen.getByText(/پرونده بسته می‌شود/)).toBeTruthy();
  expect(screen.queryByRole("button", { name: "لغو رزرو" })).toBeNull();
  fireEvent.click(screen.getByRole("button", { name: "انصراف" }));
  expect(posts).toHaveLength(0);
  const confirm = await openDelivery();
  fireEvent.click(confirm);
  fireEvent.click(confirm);
  await screen.findByText("در حال ثبت تحویل…");
  expect(posts).toHaveLength(1);
  expect(posts[0].body).toBeUndefined();
  expect(new Headers(posts[0].headers).get("Authorization")).toBe(
    "Bearer test-token",
  );
  expect(new Headers(posts[0].headers).get("Idempotency-Key")).toMatch(
    /^[0-9a-f-]{36}$/,
  );
  done = true;
  finish(Response.json(receipt));
  await screen.findByText(/تحویل ثبت شد و پرونده بسته شد/);
  await screen.findByText("تحویل‌شده");
  expect(
    screen.queryByRole("button", {
      name: /لغو رزرو|ثبت تحویل|رزرو برای مسافر/,
    }),
  ).toBeNull();
});

it("recovers a committed delivery from a fresh read without sending a second POST", async () => {
  let done = false;
  const { posts } = setup((url) => {
    if (url === "/api/v1/items/10")
      return Response.json(done ? delivered : active);
    if (url === deliveryPath) {
      done = true;
      throw new TypeError("lost response");
    }
  });
  fireEvent.click(await openDelivery());
  await screen.findByText("تحویل‌شده");
  expect(screen.getByText(/وضعیت سرور/)).toBeTruthy();
  expect(
    screen.queryByRole("button", { name: /تلاش دوباره|لغو رزرو|ثبت تحویل/ }),
  ).toBeNull();
  expect(posts).toHaveLength(1);
});

it("waits for a fresh read before offering the same delivery key on the same reservation", async () => {
  let attempts = 0;
  let resume!: (response: Response) => void;
  const checking = new Promise<Response>((resolve) => {
    resume = resolve;
  });
  const { posts, request } = setup((url) => {
    if (url === "/api/v1/items/10") {
      if (attempts === 1) return checking;
      return Response.json(attempts === 2 ? delivered : active);
    }
    if (url === deliveryPath) {
      if (++attempts === 1) return new Response(null, { status: 502 });
      return Response.json(receipt);
    }
  });
  fireEvent.click(await openDelivery());
  await waitFor(() =>
    expect(
      request.mock.calls.filter(([url]) => url === "/api/v1/items/10"),
    ).toHaveLength(2),
  );
  expect(
    screen.queryByRole("button", { name: /تلاش دوباره|لغو رزرو/ }),
  ).toBeNull();
  resume(Response.json(active));
  fireEvent.click(await screen.findByRole("button", { name: "تلاش دوباره" }));
  await screen.findByText("تحویل‌شده");
  expect(posts).toHaveLength(2);
  const keys = posts.map((post) =>
    new Headers(post.headers).get("Idempotency-Key"),
  );
  expect(keys[0]).toBeTruthy();
  expect(keys[1]).toBe(keys[0]);
});

it.each(["manual", "reconnect"])(
  "recovers only by reading after a full outage (%s)",
  async (mode) => {
    let offline = false;
    let done = false;
    const { posts } = setup((url) => {
      if (url === "/api/v1/items/10") {
        if (offline) throw new TypeError("offline");
        return Response.json(done ? delivered : active);
      }
      if (url === deliveryPath) {
        offline = done = true;
        throw new TypeError("offline");
      }
    });
    fireEvent.click(await openDelivery());
    const refresh = await screen.findByRole("button", {
      name: "به‌روزرسانی وضعیت",
    });
    expect(
      screen.queryByRole("button", { name: /لغو رزرو|ثبت تحویل|تلاش دوباره/ }),
    ).toBeNull();
    expect(screen.queryByText(/پرونده بسته شد/)).toBeNull();
    offline = false;
    if (mode === "manual") fireEvent.click(refresh);
    else {
      window.dispatchEvent(new Event("offline"));
      window.dispatchEvent(new Event("online"));
    }
    await screen.findByText("تحویل‌شده");
    expect(posts).toHaveLength(1);
  },
);

it("can leave the retry prompt and still reuses the key after confirming again", async () => {
  let count = 0;
  const { posts } = setup((url) => {
    if (url === "/api/v1/items/10")
      return Response.json(count < 2 ? active : delivered);
    if (url === deliveryPath) {
      if (++count === 1) throw new TypeError("connection lost");
      return Response.json(receipt);
    }
  });
  fireEvent.click(await openDelivery());
  await screen.findByRole("button", { name: "تلاش دوباره" });
  fireEvent.click(screen.getByRole("button", { name: "انصراف" }));
  expect(posts).toHaveLength(1);
  expect(await cancelButton()).toBeTruthy();
  fireEvent.click(screen.getByRole("button", { name: "ثبت تحویل" }));
  fireEvent.click(screen.getByRole("button", { name: "تلاش دوباره" }));
  await screen.findByText("تحویل‌شده");
  expect(posts).toHaveLength(2);
  expect(new Headers(posts[1].headers).get("Idempotency-Key")).toBe(
    new Headers(posts[0].headers).get("Idempotency-Key"),
  );
});

it.each([403, 409, 503])(
  "never retries delivery against a replacement after HTTP %i",
  async (status) => {
    let changed = false;
    const replacement = {
      ...active,
      active_reservation: {
        reservation_id: 82,
        case_id: 6,
        tracking_code: "C-06",
      },
    };
    const { posts } = setup((url) => {
      if (url === "/api/v1/items/10")
        return Response.json(changed ? replacement : active);
      if (url === deliveryPath) {
        changed = true;
        return new Response(null, { status });
      }
    });
    fireEvent.click(await openDelivery());
    await screen.findByText("C-06");
    expect(
      screen.queryByRole("button", { name: /تأیید تحویل|تلاش دوباره/ }),
    ).toBeNull();
    expect(screen.getByRole("button", { name: "ثبت تحویل" })).toBeTruthy();
    expect(posts).toHaveLength(1);
  },
);

it("requires a new session when delivery returns 401", async () => {
  const { onReauthenticate } = setup((url) => {
    if (url === "/api/v1/items/10") return Response.json(active);
    if (url === deliveryPath) return new Response(null, { status: 401 });
  });
  fireEvent.click(await openDelivery());
  await waitFor(() => expect(onReauthenticate).toHaveBeenCalledOnce());
});
