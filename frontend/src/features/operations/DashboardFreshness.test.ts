import { afterEach, expect, it, vi } from "vitest";
import { ApiError } from "../../api/client";
import { createCaseFreshness, parseCaseSnapshot } from "./caseFreshness";
import { readDashboard } from "./dashboardRead";

afterEach(() => vi.useRealTimers());

const mine = { key: "mine", status: "in_progress", mine: 2 };
const row = (id: number, version = 7) => ({
  id,
  status: "in_progress",
  operator_id: 2,
  version,
});

function list<Row>(rows: Row[], snapshot: string) {
  return { rows, snapshot: parseCaseSnapshot(snapshot) };
}

it("rejects an old omission below the same xmax and accepts an authoritative removal and same-version recovery", () => {
  const freshness = createCaseFreshness(new AbortController().signal);
  const rows = [row(12)];
  const open = freshness.reconcileList(list(rows, "30:40:"), [], 0, mine);
  expect(open).toEqual(rows);
  expect(() =>
    freshness.reconcileList(list([], "30:40:35"), open, 0, mine),
  ).toThrow();
  expect(() =>
    freshness.reconcileList(list([], "30:40:"), open, 0, mine),
  ).toThrow();
  const empty = freshness.reconcileList(list([], "40:41:"), open, 0, mine);
  expect(empty).toEqual([]);
  expect(freshness.reconcileList(list(rows, "41:42:"), empty, 0, mine)).toEqual(
    rows,
  );
});

it("rejects 513 stale rows after removal, including after a filter change", () => {
  const freshness = createCaseFreshness(new AbortController().signal);
  const rows = Array.from({ length: 513 }, (_, index) => row(index + 1));
  const previous = freshness.reconcileList(list(rows, "50:50:"), [], 0, mine);
  expect(previous).toHaveLength(513);
  expect(
    freshness.reconcileList(list([], "51:51:"), previous, 0, mine),
  ).toEqual([]);
  expect(() =>
    freshness.reconcileList(list(rows, "50:50:"), [], 0, {
      ...mine,
      key: "mine?q=C",
    }),
  ).toThrow();
});

it("rejects lower versions, equal conflicts and rows missing the assignee in a versioned list", () => {
  const freshness = createCaseFreshness(new AbortController().signal);
  freshness.observe(12, { version: 7, status: "in_progress", operatorId: 2 });
  for (const candidate of [
    row(12, 5),
    { ...row(12), operator_id: 4 },
    { ...row(12), operator_id: undefined },
  ]) {
    expect(() =>
      freshness.checkList(list([candidate], "60:60:"), mine),
    ).toThrow();
  }
  expect(
    freshness.reconcileList(list([row(12)], "60:60:"), [], 0, mine),
  ).toEqual([row(12)]);
  expect(() => freshness.checkList({ rows: [] }, mine)).toThrow();
});

it("keeps a healthy 950 ms primary when the 850 ms alternate fails with 503", async () => {
  vi.useFakeTimers();
  let calls = 0;
  const read = vi.fn(async (signal: AbortSignal) => {
    if (++calls === 2) throw new ApiError(503, "offline");
    await new Promise<void>((resolve) => setTimeout(resolve, 950));
    signal.throwIfAborted();
    return "fresh";
  });
  const result = readDashboard(new AbortController().signal, read);
  const verified = expect(result).resolves.toBe("fresh");
  await vi.advanceTimersByTimeAsync(850);
  expect(read).toHaveBeenCalledTimes(2);
  expect(read.mock.calls[0][0].aborted).toBe(false);
  await vi.advanceTimersByTimeAsync(100);
  await verified;
  expect(read.mock.calls[0][0].aborted).toBe(true);
});

it("cancels a pending read on definitive authorization denial or session cancellation", async () => {
  vi.useFakeTimers();
  const session = new AbortController();
  const pending = new Promise<never>(() => {});
  const read = vi
    .fn<(signal: AbortSignal) => Promise<never>>()
    .mockReturnValueOnce(pending)
    .mockRejectedValueOnce(new ApiError(404, "Case not found"))
    .mockReturnValue(pending);
  const denied = expect(
    readDashboard(session.signal, read),
  ).rejects.toMatchObject({ status: 404 });
  await vi.advanceTimersByTimeAsync(850);
  await denied;
  expect(read.mock.calls[0][0].aborted).toBe(true);
  const cancelled = expect(
    readDashboard(session.signal, read),
  ).rejects.toMatchObject({ name: "AbortError" });
  await vi.advanceTimersByTimeAsync(10);
  session.abort();
  await cancelled;
  expect(read.mock.calls[2][0].aborted).toBe(true);
});
