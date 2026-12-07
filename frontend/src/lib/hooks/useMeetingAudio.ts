"use client";

import { useCallback, useEffect, useState } from "react";

import { fetchMeetingAudio } from "@/lib/api/audio";

export interface MeetingAudioState {
  url: string | null;
  loading: boolean;
  error: unknown;
  reload: () => void;
}

/**
 * Fetches the authenticated original recording and exposes a revocable object
 * URL. An empty meeting id (before the detail request resolves) disables it.
 */
export function useMeetingAudio(meetingId: string): MeetingAudioState {
  const [url, setUrl] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<unknown>(null);
  const [attempt, setAttempt] = useState(0);

  useEffect(() => {
    if (!meetingId) {
      setUrl(null);
      setLoading(false);
      setError(null);
      return;
    }

    let cancelled = false;
    let objectUrl: string | null = null;
    const controller = new AbortController();

    setUrl(null);
    setLoading(true);
    setError(null);

    void fetchMeetingAudio(meetingId, controller.signal)
      .then((blob) => {
        if (cancelled) return;
        objectUrl = URL.createObjectURL(blob);
        setUrl(objectUrl);
      })
      .catch((cause: unknown) => {
        if (cancelled) return;
        if (cause instanceof DOMException && cause.name === "AbortError") return;
        setError(cause);
      })
      .finally(() => {
        if (!cancelled) setLoading(false);
      });

    return () => {
      cancelled = true;
      controller.abort();
      if (objectUrl) URL.revokeObjectURL(objectUrl);
    };
  }, [meetingId, attempt]);

  const reload = useCallback(() => setAttempt((value) => value + 1), []);

  return { url, loading, error, reload };
}
