import { afterEach, expect, it, vi } from "vitest";
import { apiJson, ApiError } from "./client";

afterEach(() => {
  vi.unstubAllGlobals();
});

it("sends a JSON write with explicit credentials and a stable request key", async () => {
  const request = vi.fn().mockResolvedValue(Response.json({ id: 8 }));
  vi.stubGlobal("fetch", request);
  const signal = new AbortController().signal;
  const result = await apiJson<{ id: number }>("/api/v1/cases", {
    method: "POST",
    body: { trip_id: 7 },
    token: "test-token",
    idempotencyKey: "test-key",
    signal,
  });
  expect(result.id).toBe(8);
  const [url, options] = request.mock.calls[0];
  expect(url).toBe("/api/v1/cases");
  expect(options.method).toBe("POST");
  expect(options.signal).toBe(signal);
  expect(JSON.parse(options.body)).toEqual({ trip_id: 7 });
  const headers = new Headers(options.headers);
  expect(headers.get("Content-Type")).toBe("application/json");
  expect(headers.get("Authorization")).toBe("Bearer test-token");
  expect(headers.get("Idempotency-Key")).toBe("test-key");
});

it.each([
  [422, [{ loc: ["body", "trip_id"], msg: "Required" }], "Required"],
  [501, "Not implemented", "Not implemented"],
] as const)(
  "preserves FastAPI error details for HTTP %i",
  async (status, detail, message) => {
    vi.stubGlobal(
      "fetch",
      vi.fn().mockResolvedValue(Response.json({ detail }, { status })),
    );
    const result = apiJson("/api/v1/trips");
    await expect(result).rejects.toBeInstanceOf(ApiError);
    await expect(result).rejects.toMatchObject({ status, message, detail });
  },
);

it("never sends a bearer token to another origin", async () => {
  const request = vi.fn();
  vi.stubGlobal("fetch", request);
  await expect(
    apiJson("https://example.test/api/v1/trips", { token: "test-token" }),
  ).rejects.toThrow();
  expect(request).not.toHaveBeenCalled();
});
