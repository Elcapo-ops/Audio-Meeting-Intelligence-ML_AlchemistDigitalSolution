/**
 * Multipart upload through XMLHttpRequest.
 *
 * `fetch` cannot report upload progress, and the dashboard shows a real progress
 * bar for large recordings. The XHR is abortable and maps failures onto the same
 * `ApiError` shape as the JSON client.
 */

import { ApiError } from "@/lib/api/client";
import { loadRuntimeSettings } from "@/lib/settings";
import type { AnalyzeResponse, ErrorEnvelope } from "@/types/api";

export interface UploadOptions {
  title?: string;
  description?: string;
  onProgress?: (percent: number) => void;
  signal?: AbortSignal;
}

export function uploadMeeting(file: File, options: UploadOptions = {}): Promise<AnalyzeResponse> {
  const settings = loadRuntimeSettings();
  const endpoint = `${settings.apiBaseUrl}/api/meetings/analyze`;
  const form = new FormData();
  form.append("file", file, file.name);
  if (options.title?.trim()) form.append("title", options.title.trim());
  if (options.description?.trim()) {
    form.append("description", options.description.trim());
  }

  return new Promise<AnalyzeResponse>((resolve, reject) => {
    const request = new XMLHttpRequest();
    request.open("POST", endpoint);
    request.responseType = "json";
    request.timeout = 10 * 60 * 1000;
    request.setRequestHeader("Accept", "application/json");
    if (settings.apiKey) request.setRequestHeader("X-API-Key", settings.apiKey);

    const onAbort = () => request.abort();
    options.signal?.addEventListener("abort", onAbort);

    const cleanup = () => {
      options.signal?.removeEventListener("abort", onAbort);
    };

    request.upload.onprogress = (event) => {
      if (!event.lengthComputable || !options.onProgress) return;
      options.onProgress(Math.min(100, Math.round((event.loaded / event.total) * 100)));
    };

    request.onload = () => {
      cleanup();
      if (request.status >= 200 && request.status < 300) {
        resolve(request.response as AnalyzeResponse);
        return;
      }

      const payload = request.response as Partial<ErrorEnvelope> | null;
      reject(
        new ApiError({
          message:
            payload?.error?.message ??
            `The upload was rejected with HTTP ${request.status}.`,
          status: request.status,
          code: payload?.error?.code ?? `http_${request.status}`,
          details: payload?.error?.details,
          requestId: payload?.error?.request_id ?? undefined,
        }),
      );
    };

    request.onerror = () => {
      cleanup();
      reject(
        new ApiError({
          message: `Could not reach the API at ${settings.apiBaseUrl}. Is the backend running?`,
          status: 0,
          code: "network_error",
        }),
      );
    };

    request.ontimeout = () => {
      cleanup();
      reject(
        new ApiError({
          message: "The upload timed out. Check the connection and try again.",
          status: 0,
          code: "timeout",
        }),
      );
    };

    request.onabort = () => {
      cleanup();
      reject(new ApiError({ message: "The upload was cancelled.", status: 0, code: "aborted" }));
    };

    request.send(form);
  });
}
