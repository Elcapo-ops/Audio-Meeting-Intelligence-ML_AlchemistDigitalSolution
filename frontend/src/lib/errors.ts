import { ApiError } from "@/lib/api/client";

/** One human message for any thrown API failure. */
export function errorMessage(error: unknown): string {
  if (error instanceof ApiError) return error.message;
  if (error instanceof Error) return error.message;
  return "The request failed for an unknown reason.";
}

/** Extra context worth showing below the message (never secrets). */
export function errorHint(error: unknown): string | undefined {
  if (error instanceof ApiError) {
    if (error.isNetworkError) {
      return "Start the FastAPI backend (uvicorn app.main:app) or check the API base URL in Settings.";
    }
    if (error.requestId) return `Request ID: ${error.requestId}`;
  }
  return undefined;
}
