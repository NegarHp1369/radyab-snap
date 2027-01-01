import { ApiError } from "../../api/client";

export const dashboardRefreshMs = 850;
const requestDeadlineMs = 4000;

export function dashboardAccessDenied(error: unknown): error is ApiError {
  return error instanceof ApiError && [401, 403, 404].includes(error.status);
}

export async function readDashboard<T>(
  scope: AbortSignal,
  read: (signal: AbortSignal) => Promise<T>,
  hedge = true,
): Promise<T> {
  scope.throwIfAborted();
  const controller = new AbortController();
  const signal = AbortSignal.any([scope, controller.signal]);
  let startSecond: ReturnType<typeof setTimeout> | undefined;
  let deadline: ReturnType<typeof setTimeout> | undefined;
  let onAbort: () => void = () => {};

  try {
    const data = await new Promise<T>((resolve, reject) => {
      let pending = 0;
      onAbort = () => reject(signal.reason);
      signal.addEventListener("abort", onAbort, { once: true });
      deadline = setTimeout(
        () =>
          controller.abort(
            new DOMException("Dashboard read timed out", "TimeoutError"),
          ),
        requestDeadlineMs,
      );
      async function attempt() {
        signal.throwIfAborted();
        return read(signal);
      }
      function start() {
        pending += 1;
        void attempt().then(resolve, (error: unknown) => {
          pending -= 1;
          // An access denial is authoritative. A transient failure only
          // ends the read when there is no other request in flight.
          if (dashboardAccessDenied(error) || pending === 0) reject(error);
        });
      }

      // React Query shares one fetch promise. Only hedge a pending read.
      if (hedge) startSecond = setTimeout(start, dashboardRefreshMs);
      start();
    });
    signal.throwIfAborted();
    return data;
  } finally {
    clearTimeout(startSecond);
    clearTimeout(deadline);
    signal.removeEventListener("abort", onAbort);
    // The result of either losing read cannot write query data, even if its
    // transport ignores cancellation and later delivers a response.
    controller.abort();
  }
}
