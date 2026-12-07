"use client";

import { useEffect, useState } from "react";

import {
  loadRuntimeSettings,
  SETTINGS_CHANGED_EVENT,
  type RuntimeSettings,
  DEFAULT_SETTINGS,
} from "@/lib/settings";

/** Current browser-local settings, kept in sync across tabs and components. */
export function useRuntimeSettings(): RuntimeSettings {
  const [settings, setSettings] = useState<RuntimeSettings>(DEFAULT_SETTINGS);

  useEffect(() => {
    const sync = () => setSettings(loadRuntimeSettings());
    sync();
    window.addEventListener(SETTINGS_CHANGED_EVENT, sync);
    window.addEventListener("storage", sync);
    return () => {
      window.removeEventListener(SETTINGS_CHANGED_EVENT, sync);
      window.removeEventListener("storage", sync);
    };
  }, []);

  return settings;
}
