import { apiBase } from "./paths";

type ApiOptions = {
  method?: "GET" | "POST" | "PUT" | "PATCH" | "DELETE";
  body?: unknown;
  signal?: AbortSignal;
  token?: string;
  idempotencyKey?: string;
  prefer?: string;
  onHeaders?: (headers: Headers) => void;
};

export class ApiError extends Error {
  constructor(
    readonly status: number,
    readonly detail: unknown,
  ) {
    const message = Array.isArray(detail)
      ? detail
          .map((issue) => issue?.msg)
          .filter(Boolean)
          .join(" · ")
      : detail;
    super(typeof message === "string" && message ? message : `HTTP ${status}`);
  }
}

export async function apiJson<T>(
  path: string,
  options: ApiOptions = {},
): Promise<T> {
  if (!path.startsWith(`${apiBase}/`))
    throw new Error("Expected a local API path");
  const {
    method = "GET",
    signal,
    token,
    body,
    idempotencyKey,
    prefer,
    onHeaders,
  } = options;
  const headers = new Headers({ Accept: "application/json" });
  if (token) headers.set("Authorization", `Bearer ${token}`);
  if (idempotencyKey) headers.set("Idempotency-Key", idempotencyKey);
  if (prefer) headers.set("Prefer", prefer);
  if (body !== undefined) headers.set("Content-Type", "application/json");

  const response = await fetch(path, {
    method,
    signal,
    headers,
    body: JSON.stringify(body),
    mode: "same-origin",
    cache: "no-store",
  });
  if (!response.ok) {
    let detail: unknown;
    if (response.headers.get("content-type")?.includes("application/json")) {
      detail = (await response.json())?.detail;
    }
    throw new ApiError(response.status, detail);
  }
  onHeaders?.(response.headers);
  return response.json();
}
