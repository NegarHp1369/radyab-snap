// @vitest-environment jsdom
import {
  useQuery,
  useQueryClient,
  type QueryClient,
} from "@tanstack/react-query";
import {
  act,
  cleanup,
  fireEvent,
  render,
  screen,
  waitFor,
} from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { ApiProvider } from "../../api/ApiProvider";
import { apiPaths } from "../../api/paths";
import { AcceptCaseAction } from "./AcceptCaseAction";

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

function props() {
  return {
    accountId: 3,
    token: "synthetic",
    caseId: 7,
    sessionSignal: new AbortController().signal,
    onReauthenticate: vi.fn(),
  };
}

function accepted(caseId = 7) {
  return Response.json({
    case_id: caseId,
    status: "in_progress",
    operator_id: 3,
  });
}

function accept() {
  fireEvent.click(screen.getByRole("button", { name: "پذیرش پرونده" }));
}

function pendingResponse() {
  let resolve!: (response: Response) => void;
  const promise = new Promise<Response>((done) => {
    resolve = done;
  });
  return { promise, resolve };
}

it("blocks duplicate clicks and retries the same intent after a lost response", async () => {
  const retry = pendingResponse();
  const fetcher = vi
    .fn<typeof fetch>()
    .mockRejectedValueOnce(new TypeError("disconnected"))
    .mockReturnValueOnce(retry.promise);
  vi.stubGlobal("fetch", fetcher);
  const input = props();
  render(<AcceptCaseAction {...input} />, { wrapper: ApiProvider });
  accept();
  fireEvent.click(await screen.findByRole("button", { name: "تلاش دوباره" }));
  const busy = await screen.findByRole("button", { name: "در حال پذیرش…" });
  expect(busy.hasAttribute("disabled")).toBe(true);
  fireEvent.click(busy);
  await waitFor(() => expect(fetcher).toHaveBeenCalledTimes(2));
  const keys = fetcher.mock.calls.map(([url, options]) => {
    expect(url).toBe(apiPaths.accept(7));
    expect(options?.method).toBe("POST");
    expect(options?.body).toBeUndefined();
    expect(options?.signal).toBe(input.sessionSignal);
    const headers = new Headers(options?.headers);
    expect(headers.get("Authorization")).toBe("Bearer synthetic");
    return headers.get("Idempotency-Key");
  });
  expect(keys[0]).toMatch(/^[a-f0-9]{8}(-[a-f0-9]{4}){3}-[a-f0-9]{12}$/i);
  expect(keys[1]).toBe(keys[0]);
  retry.resolve(accepted());
  expect(await screen.findByRole("status")).toBeTruthy();
  expect(screen.queryByRole("button")).toBeNull();
  expect(fetcher).toHaveBeenCalledTimes(2);
});

function Watch({
  queryKey,
  onRead,
}: {
  queryKey: readonly unknown[];
  onRead: () => void;
}) {
  useQuery({
    queryKey,
    initialData: [],
    staleTime: Infinity,
    queryFn: async () => {
      onRead();
      return [];
    },
  });
  return null;
}

it.each([200, 409])(
  "refreshes only the operator's queues, case and events on %i",
  async (status) => {
    const response =
      status === 200
        ? accepted()
        : Response.json({ detail: "Conflict" }, { status });
    vi.stubGlobal("fetch", vi.fn().mockResolvedValueOnce(response));
    const relevant = vi.fn();
    const unrelated = vi.fn();
    render(
      <>
        <AcceptCaseAction {...props()} />
        <Watch
          queryKey={[3, apiPaths.cases, "status=waiting"]}
          onRead={relevant}
        />
        <Watch
          queryKey={[3, apiPaths.cases, "status=in_progress&mine=true"]}
          onRead={relevant}
        />
        <Watch queryKey={[3, apiPaths.caseDetail(7)]} onRead={relevant} />
        <Watch queryKey={[3, apiPaths.events(7)]} onRead={relevant} />
        <Watch queryKey={[3, apiPaths.caseDetail(8)]} onRead={unrelated} />
        <Watch
          queryKey={[4, apiPaths.cases, "status=waiting"]}
          onRead={unrelated}
        />
      </>,
      { wrapper: ApiProvider },
    );
    accept();
    if (status === 409) {
      expect((await screen.findByRole("alert")).textContent).toContain(
        "کارشناس دیگری",
      );
    } else {
      expect((await screen.findByRole("status")).textContent).toContain(
        "پذیرفتید",
      );
    }
    await waitFor(() => expect(relevant).toHaveBeenCalledTimes(4));
    expect(unrelated).not.toHaveBeenCalled();
    expect(screen.queryByRole("button")).toBeNull();
  },
);

it.each([200, 409])(
  "targets filtered and inactive queues without touching Closed on %i",
  async (status) => {
    const pending = pendingResponse();
    vi.stubGlobal("fetch", vi.fn().mockReturnValueOnce(pending.promise));
    const waiting = vi.fn();
    const mine = vi.fn();
    const unrelated = vi.fn();
    let client!: QueryClient;
    function CaptureClient() {
      client = useQueryClient();
      return null;
    }
    const inactive = [3, apiPaths.cases, "status=waiting&q=hidden"];
    const inactiveMine = [
      3,
      apiPaths.cases,
      "status=in_progress&mine=true&q=hidden",
    ];
    const inactiveClosed = [3, apiPaths.cases, "status=closed&q=hidden"];
    render(
      <>
        <CaptureClient />
        <AcceptCaseAction {...props()} />
        <Watch
          queryKey={[3, apiPaths.cases, "status=waiting&q=status%3Dclosed"]}
          onRead={waiting}
        />
        <Watch
          queryKey={[3, apiPaths.cases, "status=in_progress&mine=true&q=C-1"]}
          onRead={mine}
        />
        <Watch
          queryKey={[3, apiPaths.cases, "q=waiting&status=closed"]}
          onRead={unrelated}
        />
        <Watch
          queryKey={[4, apiPaths.cases, "status=in_progress&mine=true&q=C-1"]}
          onRead={unrelated}
        />
      </>,
      { wrapper: ApiProvider },
    );
    for (const key of [inactive, inactiveMine, inactiveClosed])
      client.setQueryData(key, []);
    accept();
    await waitFor(() => expect(fetch).toHaveBeenCalledOnce());
    pending.resolve(
      status === 200
        ? accepted()
        : Response.json({ detail: "Case is no longer available" }, { status }),
    );
    await waitFor(() => expect(mine).toHaveBeenCalledOnce());
    expect(waiting).toHaveBeenCalledOnce();
    expect(unrelated).not.toHaveBeenCalled();
    for (const key of [inactive, inactiveMine]) {
      expect(client.getQueryState(key)?.isInvalidated).toBe(true);
      expect(client.getQueryState(key)?.fetchStatus).toBe("idle");
    }
    expect(client.getQueryState(inactiveClosed)?.isInvalidated).toBe(false);
    expect(fetch).toHaveBeenCalledOnce();
  },
);

it("keeps a late response out of the next case and uses a new key", async () => {
  const first = pendingResponse();
  const fetcher = vi
    .fn<typeof fetch>()
    .mockReturnValueOnce(first.promise)
    .mockResolvedValueOnce(accepted(8));
  vi.stubGlobal("fetch", fetcher);
  const input = props();
  const { rerender } = render(<AcceptCaseAction {...input} />, {
    wrapper: ApiProvider,
  });
  accept();
  await waitFor(() => expect(fetcher).toHaveBeenCalledOnce());
  rerender(<AcceptCaseAction {...input} caseId={8} />);
  await act(async () =>
    first.resolve(Response.json({ detail: "Conflict" }, { status: 409 })),
  );
  expect(screen.queryByRole("alert")).toBeNull();
  accept();
  await screen.findByRole("status");
  const [a, b] = fetcher.mock.calls;
  expect(b[0]).toBe(apiPaths.accept(8));
  expect(new Headers(b[1]?.headers).get("Idempotency-Key")).not.toBe(
    new Headers(a[1]?.headers).get("Idempotency-Key"),
  );
});

it("ignores the previous session's late rejection on the same case", async () => {
  const first = pendingResponse();
  const fetcher = vi
    .fn<typeof fetch>()
    .mockReturnValueOnce(first.promise)
    .mockResolvedValueOnce(
      Response.json({ case_id: 7, status: "in_progress", operator_id: 4 }),
    );
  vi.stubGlobal("fetch", fetcher);
  const previous = props();
  const controller = new AbortController();
  const { rerender } = render(
    <AcceptCaseAction {...previous} sessionSignal={controller.signal} />,
    { wrapper: ApiProvider },
  );
  accept();
  await waitFor(() => expect(fetcher).toHaveBeenCalledOnce());
  controller.abort();
  const next = props();
  rerender(<AcceptCaseAction {...next} accountId={4} token="next-session" />);
  await act(async () =>
    first.resolve(Response.json({ detail: "Expired" }, { status: 401 })),
  );
  expect(previous.onReauthenticate).not.toHaveBeenCalled();
  expect(next.onReauthenticate).not.toHaveBeenCalled();
  expect(screen.queryByRole("alert")).toBeNull();
  accept();
  await screen.findByRole("status");
  const [a, b] = fetcher.mock.calls.map(
    ([, options]) => new Headers(options?.headers),
  );
  expect(b.get("Authorization")).toBe("Bearer next-session");
  expect(b.get("Idempotency-Key")).not.toBe(a.get("Idempotency-Key"));
});

it.each([401, 403, 404, 422])(
  "handles HTTP %i without resubmitting",
  async (status) => {
    const input = props();
    const detail = status === 422 ? [{ msg: "ورودی نامعتبر است" }] : "Rejected";
    vi.stubGlobal(
      "fetch",
      vi.fn().mockResolvedValueOnce(Response.json({ detail }, { status })),
    );
    render(<AcceptCaseAction {...input} />, { wrapper: ApiProvider });
    accept();
    const message = (await screen.findByRole("alert")).textContent;
    expect(message).toMatch(/[آ-ی]/);
    if (status === 422) expect(message).toContain("ورودی نامعتبر است");
    expect(input.onReauthenticate).toHaveBeenCalledTimes(
      status === 401 ? 1 : 0,
    );
    expect(fetch).toHaveBeenCalledOnce();
    expect(screen.queryByRole("button")).toBeNull();
  },
);
