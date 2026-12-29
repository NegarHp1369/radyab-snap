// @vitest-environment jsdom
import { useQueryClient, type QueryClient } from "@tanstack/react-query";
import {
  cleanup,
  fireEvent,
  render,
  screen,
  waitFor,
} from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { App } from "../../App";
import { ApiProvider } from "../../api/ApiProvider";

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

function submit() {
  fireEvent.change(screen.getByLabelText("نام کاربری"), {
    target: { value: "demo" },
  });
  fireEvent.change(screen.getByLabelText("رمز عبور"), {
    target: { value: "synthetic" },
  });
  fireEvent.click(screen.getByRole("button", { name: "ورود" }));
}

const passenger = { id: 1, display_name: "سارا", role: "passenger" };
const operator = { id: 2, display_name: "ندا", role: "operator" };
function login(user: typeof passenger) {
  return Response.json({
    user,
    access_token: "mock-" + user.id,
    token_type: "bearer",
    expires_in: 1800,
  });
}

it("cancels reads, clears private data and isolates the next account", async () => {
  let client!: QueryClient;
  function ObserveClient() {
    client = useQueryClient();
    return null;
  }
  const request = vi
    .fn()
    .mockResolvedValueOnce(login(passenger))
    .mockResolvedValueOnce(Response.json(passenger))
    .mockImplementationOnce(() => new Promise<Response>(() => {}))
    .mockResolvedValueOnce(Response.json({ status: "ok" }))
    .mockResolvedValueOnce(login(operator))
    .mockResolvedValueOnce(Response.json(operator));
  vi.stubGlobal("fetch", request);
  render(
    <>
      <ObserveClient />
      <App />
    </>,
    { wrapper: ApiProvider },
  );
  submit();
  await screen.findByText("در حال دریافت سفرها…");
  const tripSignal = request.mock.calls[2][1].signal;
  client.setQueryData([1, "private"], "private data");
  fireEvent.click(screen.getByRole("button", { name: "خروج از حساب" }));
  await screen.findByLabelText("نام کاربری");
  expect(request).toHaveBeenLastCalledWith(
    "/api/v1/auth/logout",
    expect.objectContaining({ method: "POST" }),
  );
  expect(request.mock.calls[3][1].headers.get("Authorization")).toBe(
    "Bearer mock-1",
  );
  expect(tripSignal.aborted).toBe(true);
  expect(client.getQueryCache().getAll()).toHaveLength(0);
  submit();
  expect(await screen.findByText("ندا، خوش آمدید")).toBeTruthy();
  expect(document.body.textContent).not.toContain("سارا");
});

it("hides the account immediately and reports an unconfirmed server logout", async () => {
  let reject!: (reason: Error) => void;
  const pending = new Promise<Response>((_, fail) => {
    reject = fail;
  });
  vi.stubGlobal(
    "fetch",
    vi
      .fn()
      .mockResolvedValueOnce(login(operator))
      .mockResolvedValueOnce(Response.json(operator))
      .mockReturnValueOnce(pending),
  );
  render(<App />, { wrapper: ApiProvider });
  submit();
  await screen.findByText("ندا، خوش آمدید");
  fireEvent.click(screen.getByRole("button", { name: "خروج از حساب" }));
  await waitFor(() => expect(document.body.textContent).not.toContain("ندا"));
  reject(new TypeError("offline"));
  expect((await screen.findByRole("alert")).textContent).toContain("سرور");
  expect(screen.getByLabelText("نام کاربری")).toBeTruthy();
});
