/** Endpoint functions grouped by resource. */

import { apiFetch } from "@/lib/api/client";
import { uploadMeeting } from "@/lib/api/upload";
import type {
  AnalyzeResponse,
  HealthResponse,
  MeetingDetailResponse,
  MeetingListResponse,
  MeetingSort,
  MeetingStatus,
  MeetingStatusResponse,
  ReadinessResponse,
  ServiceMeta,
  SortOrder,
} from "@/types/api";

export const healthApi = {
  liveness: () => apiFetch<HealthResponse>("/healthz"),

  /** A not-ready backend answers 503 with a valid body, which is still useful data. */
  readiness: () => apiFetch<ReadinessResponse>("/readyz", { allowStatus: [503] }),
};

export const systemApi = {
  meta: () => apiFetch<ServiceMeta>("/api/v1/meta"),
};

export interface MeetingListParams {
  search?: string;
  statuses?: MeetingStatus[];
  sort?: MeetingSort;
  order?: SortOrder;
  limit?: number;
  offset?: number;
  signal?: AbortSignal;
}

export const meetingsApi = {
  list: ({
    search,
    statuses,
    sort = "created_at",
    order = "desc",
    limit = 10,
    offset = 0,
    signal,
  }: MeetingListParams = {}) => {
    const params = new URLSearchParams();
    if (search?.trim()) params.set("search", search.trim());
    statuses?.forEach((status) => params.append("status", status));
    params.set("sort", sort);
    params.set("order", order);
    params.set("limit", String(limit));
    params.set("offset", String(offset));

    return apiFetch<MeetingListResponse>(`/api/meetings?${params.toString()}`, { signal });
  },

  detail: (meetingId: string, signal?: AbortSignal) =>
    apiFetch<MeetingDetailResponse>(`/api/meetings/${encodeURIComponent(meetingId)}`, {
      signal,
    }),

  status: (meetingId: string, signal?: AbortSignal) =>
    apiFetch<MeetingStatusResponse>(
      `/api/meetings/${encodeURIComponent(meetingId)}/status`,
      { signal },
    ),

  analyze: (
    file: File,
    options: {
      title?: string;
      description?: string;
      onProgress?: (percent: number) => void;
      signal?: AbortSignal;
    } = {},
  ) => uploadMeeting(file, options),

  remove: (meetingId: string) =>
    apiFetch<void>(`/api/meetings/${encodeURIComponent(meetingId)}`, {
      method: "DELETE",
    }),
};
