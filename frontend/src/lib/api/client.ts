/**
 * Typed fetch wrapper — the only place the frontend calls the backend.
 *
 * Responsibilities: URL building from the runtime settings, JSON encoding,
 * timeouts, optional API-key header, and mapping every failure (HTTP error,
 * timeout, network) onto a single `ApiError` so UI components never branch on
 * fetch internals.
 */

import { loadRuntimeSettings } from "@/lib/settings";
import type { ErrorEnvelope } from "@/types/api";

const DEFAULT_TIMEOUT_MS = 15_000;

export function apiBaseUrl(): string {
  return loadRuntimeSettings().apiBaseUrl;
}

/**
 * In development the backend lives on a different port. Route API calls
 * through the same-origin Next.js proxy (see next.config.ts rewrites) so the
 * browser never makes a cross-origin request and we don't depend on the
 * backend emitting CORS headers. Any other base URL is used as-is.
 */
function proxyBase(base: string): string {
  try {
    const u = new URL(base);
    if (u.hostname === "127.0.0.1" || u.hostname === "localhost") {
      return "";
    }
  } catch {
    // Not a URL: use as-is below.
  }
  return base;
}

export class ApiError extends Error {
  readonly status: number;
  readonly code: string;
  readonly details?: unknown;
  readonly requestId?: string;

  constructor(params: {
    message: string;
    status: number;
    code: string;
    details?: unknown;
    requestId?: string;
  }) {
    super(params.message);
    this.name = "ApiError";
    this.status = params.status;
    this.code = params.code;
    this.details = params.details;
    this.requestId = params.requestId;
  }

  /** True when the backend could not be reached at all (status 0). */
  get isNetworkError(): boolean {
    return this.status === 0;
  }
}

export interface ApiRequestOptions {
  method?: "GET" | "POST" | "PATCH" | "PUT" | "DELETE";
  body?: unknown;
  signal?: AbortSignal;
  timeoutMs?: number;
  cache?: RequestCache;
  headers?: Record<string, string>;
  /** Status codes whose JSON body should be returned instead of thrown. */
  allowStatus?: readonly number[];
}

export async function apiFetch<T>(path: string, options: ApiRequestOptions = {}): Promise<T> {
  const {
    method = "GET",
    body,
    timeoutMs = DEFAULT_TIMEOUT_MS,
    cache = "no-store",
    headers = {},
    allowStatus = [],
  } = options;

  const settings = loadRuntimeSettings();
  const base = proxyBase(settings.apiBaseUrl);
  let urlPath = path.startsWith("/") ? path : `/${path}`;
  if (!base) {
    // Same-origin proxy: Next.js rewrite /backend-api/:path* → :8010/api/:path*
    urlPath = `/backend-api${urlPath.replace(/^\/api/, "")}`;
  }
  const url = `${base}${urlPath}`;
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), timeoutMs);
  const forwardAbort = () => controller.abort();
  options.signal?.addEventListener("abort", forwardAbort);

  try {
    const response = await fetch(url, {
      method,
      cache,
      headers: {
        Accept: "application/json",
        ...(body !== undefined ? { "Content-Type": "application/json" } : {}),
        ...(settings.apiKey ? { "X-API-Key": settings.apiKey } : {}),
        ...headers,
      },
      body: body !== undefined ? JSON.stringify(body) : undefined,
      signal: controller.signal,
    });

    if (!response.ok && !allowStatus.includes(response.status)) {
      throw await toApiError(response, url);
    }

    if (response.status === 204) {
      return undefined as T;
    }

    return (await response.json()) as T;
  } catch (error) {
    if (error instanceof ApiError) {
      throw error;
    }

    if (error instanceof DOMException && error.name === "AbortError") {
      throw new ApiError({
        message: `Request to ${url} timed out after ${timeoutMs} ms.`,
        status: 0,
        code: "timeout",
      });
    }

    throw new ApiError({
      message: `Could not reach the API at ${settings.apiBaseUrl}. Is the backend running?`,
      status: 0,
      code: "network_error",
      details: error instanceof Error ? error.message : String(error),
    });
  } finally {
    clearTimeout(timer);
    options.signal?.removeEventListener("abort", forwardAbort);
  }
}

export async function toApiError(response: Response, url = ""): Promise<ApiError> {
  try {
    const payload = (await response.json()) as Partial<ErrorEnvelope>;
    const detail = payload.error;

    if (detail && typeof detail.message === "string") {
      return new ApiError({
        message: detail.message,
        status: response.status,
        code: detail.code ?? `http_${response.status}`,
        details: detail.details,
        requestId: detail.request_id ?? undefined,
      });
    }
  } catch {
    // Non-JSON error body: fall through to the generic message.
  }

  return new ApiError({
    message: `API responded with ${response.status} ${response.statusText}${url ? ` for ${url}` : ""}.`,
    status: response.status,
    code: `http_${response.status}`,
  });
}
