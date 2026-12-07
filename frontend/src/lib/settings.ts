/**
 * Browser-local dashboard preferences.
 *
 * The API base URL, optional API key and display name live in localStorage so
 * the dashboard can be pointed at a local or shared backend without a rebuild.
 * Only this browser stores them; server-side secrets remain in the backend
 * environment.
 */

import { env } from "@/lib/env";

export const SETTINGS_STORAGE_KEY = "samci.dashboard.settings.v1";
export const SETTINGS_CHANGED_EVENT = "samci:settings-changed";

export interface RuntimeSettings {
  apiBaseUrl: string;
  apiKey: string;
  displayName: string;
  pageSize: number;
}

export const PAGE_SIZE_OPTIONS = [10, 20, 50] as const;

export const DEFAULT_SETTINGS: RuntimeSettings = {
  apiBaseUrl: env.apiBaseUrl,
  apiKey: "",
  displayName: "Workspace admin",
  pageSize: 10,
};

export function validateApiBaseUrl(value: string): string | null {
  const candidate = value.trim().replace(/\/+$/, "");
  if (!candidate) return "Enter the API base URL.";
  if (!/^https?:\/\/[^\s]+$/.test(candidate)) {
    return "Use an absolute http:// or https:// URL.";
  }
  return null;
}

function normalise(value: Partial<RuntimeSettings>): RuntimeSettings {
  return {
    apiBaseUrl:
      typeof value.apiBaseUrl === "string" && !validateApiBaseUrl(value.apiBaseUrl)
        ? value.apiBaseUrl.trim().replace(/\/+$/, "")
        : DEFAULT_SETTINGS.apiBaseUrl,
    apiKey: typeof value.apiKey === "string" ? value.apiKey.trim() : "",
    displayName:
      typeof value.displayName === "string" && value.displayName.trim()
        ? value.displayName.trim().slice(0, 80)
        : DEFAULT_SETTINGS.displayName,
    pageSize: PAGE_SIZE_OPTIONS.includes(
      value.pageSize as (typeof PAGE_SIZE_OPTIONS)[number],
    )
      ? (value.pageSize as number)
      : DEFAULT_SETTINGS.pageSize,
  };
}

export function loadRuntimeSettings(): RuntimeSettings {
  if (typeof window === "undefined") return DEFAULT_SETTINGS;
  try {
    const raw = window.localStorage.getItem(SETTINGS_STORAGE_KEY);
    if (!raw) return DEFAULT_SETTINGS;
    return normalise(JSON.parse(raw) as Partial<RuntimeSettings>);
  } catch {
    return DEFAULT_SETTINGS;
  }
}

export function saveRuntimeSettings(next: RuntimeSettings): RuntimeSettings {
  const normalised = normalise(next);
  if (typeof window !== "undefined") {
    window.localStorage.setItem(SETTINGS_STORAGE_KEY, JSON.stringify(normalised));
    window.dispatchEvent(new Event(SETTINGS_CHANGED_EVENT));
  }
  return normalised;
}

export function resetRuntimeSettings(): RuntimeSettings {
  if (typeof window !== "undefined") {
    window.localStorage.removeItem(SETTINGS_STORAGE_KEY);
    window.dispatchEvent(new Event(SETTINGS_CHANGED_EVENT));
  }
  return DEFAULT_SETTINGS;
}
