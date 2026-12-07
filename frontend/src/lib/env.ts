/**
 * Environment access for the browser-safe subset of configuration.
 *
 * `NEXT_PUBLIC_*` values are inlined at build time, so an invalid value must fail
 * loudly rather than produce requests to a broken URL at runtime.
 */

const FALLBACK_API_BASE_URL = "http://127.0.0.1:8010";

function resolveApiBaseUrl(raw: string | undefined): string {
  const candidate = (raw?.trim() || FALLBACK_API_BASE_URL).replace(/\/+$/, "");

  if (!/^https?:\/\/[^\s]+$/.test(candidate)) {
    throw new Error(
      `NEXT_PUBLIC_API_BASE_URL must be an absolute http(s) URL. Received: ${JSON.stringify(raw)}`,
    );
  }

  return candidate;
}

export const env = {
  apiBaseUrl: resolveApiBaseUrl(process.env.NEXT_PUBLIC_API_BASE_URL),
  nodeEnv: process.env.NODE_ENV ?? "development",
} as const;
