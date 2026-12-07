/**
 * Authenticated download of the original recording.
 *
 * An `<audio src>` cannot attach the `X-API-Key` header, so the dashboard fetches
 * the bytes with the same authenticated API client used everywhere else and
 * hands the player a local object URL. The URL is revoked by the caller.
 */

import { ApiError, toApiError } from "@/lib/api/client";
import { loadRuntimeSettings } from "@/lib/settings";

export async function fetchMeetingAudio(
  meetingId: string,
  signal?: AbortSignal,
): Promise<Blob> {
  const settings = loadRuntimeSettings();
  const url = `${settings.apiBaseUrl}/api/meetings/${encodeURIComponent(meetingId)}/audio`;

  try {
    const response = await fetch(url, {
      cache: "no-store",
      signal,
      headers: {
        Accept: "audio/*",
        ...(settings.apiKey ? { "X-API-Key": settings.apiKey } : {}),
      },
    });

    if (!response.ok) {
      throw await toApiError(response, url);
    }

    return await response.blob();
  } catch (error) {
    if (error instanceof ApiError) throw error;
    if (error instanceof DOMException && error.name === "AbortError") throw error;
    throw new ApiError({
      message: `Could not load the recording from ${settings.apiBaseUrl}.`,
      status: 0,
      code: "network_error",
      details: error instanceof Error ? error.message : String(error),
    });
  }
}
