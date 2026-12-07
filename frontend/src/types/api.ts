/**
 * Types mirroring the FastAPI response models.
 *
 * Field names stay snake_case on purpose: they are the wire format produced by
 * Pydantic, and matching it exactly avoids a translation layer that could drift.
 * When the endpoint surface grows, regenerate this file from `/openapi.json`.
 */

// ---------------------------------------------------------------------------
// System
// ---------------------------------------------------------------------------

export type ComponentStatusValue = "ok" | "degraded" | "error" | "disabled" | "unknown";

export interface ComponentStatus {
  name: string;
  status: ComponentStatusValue;
  detail: string | null;
  latency_ms: number | null;
}

/** GET /healthz */
export interface HealthResponse {
  status: "ok";
  service: string;
  version: string;
  environment: string;
  uptime_s: number;
}

/** GET /readyz - also returned with HTTP 503 when not ready. */
export interface ReadinessResponse {
  status: "ready" | "not_ready";
  components: ComponentStatus[];
  checked_at: string;
}

/** GET /api/v1/meta */
export interface ServiceMeta {
  name: string;
  version: string;
  environment: string;
  api_version: string;
  queue_backend: string;
  queues: string[];
}

export interface ErrorDetail {
  code: string;
  message: string;
  details?: unknown;
  request_id?: string | null;
}

export interface ErrorEnvelope {
  error: ErrorDetail;
}

// ---------------------------------------------------------------------------
// Meetings
// ---------------------------------------------------------------------------

export type MeetingStatus = "pending" | "queued" | "processing" | "completed" | "failed";

export type ProcessingStage =
  | "uploaded"
  | "preprocessing"
  | "asr"
  | "diarization"
  | "alignment"
  | "intent"
  | "sentiment"
  | "mom"
  | "persistence"
  | "done";

export type MeetingSort = "created_at" | "updated_at" | "filename" | "duration" | "status";
export type SortOrder = "asc" | "desc";

export interface MeetingSummary {
  meeting_id: string;
  recording_id: string;
  filename: string;
  title: string | null;
  description: string | null;
  status: MeetingStatus;
  stage: ProcessingStage;
  progress: number;
  duration_seconds: number | null;
  size_bytes: number;
  language: string | null;
  job_id: string | null;
  attempts: number;
  error: string | null;
  storage_backend: string;
  created_at: string;
  updated_at: string;
  started_at: string | null;
  completed_at: string | null;
}

/** GET /api/meetings item */
export interface MeetingListItem extends MeetingSummary {
  speaker_count: number;
  decision_count: number;
  action_item_count: number;
}

/** GET /api/meetings */
export interface MeetingListResponse {
  items: MeetingListItem[];
  total: number;
  limit: number;
  offset: number;
  has_more: boolean;
}

/** POST /api/meetings/analyze */
export interface AnalyzeResponse {
  meeting_id: string;
  job_id: string;
  status: MeetingStatus;
  duplicate: boolean;
}

/** GET /api/meetings/{id}/status */
export interface MeetingStatusResponse {
  meeting_id: string;
  status: MeetingStatus;
  stage: ProcessingStage;
  progress: number;
  attempts: number;
  job_id: string | null;
  error: string | null;
  updated_at: string;
  started_at: string | null;
  completed_at: string | null;
}

export interface TranscriptSegment {
  segment_id: string;
  start_time: number;
  end_time: number;
  text: string;
  speaker_id: string | null;
  speaker_label: string | null;
  confidence: number | null;
  intent_label: string | null;
  intent_confidence: number | null;
  sentiment: string | null;
}

export interface SpeakerStatistics {
  speaker_id: string;
  speaker_name: string | null;
  segment_count: number;
  speaking_time_s: number;
  share_percent: number;
}

export interface SentimentPoint {
  start_ms: number;
  end_ms: number;
  speaker_id: string | null;
  sentiment: string;
  confidence: number | null;
}

export interface SentimentSummary {
  timeline: SentimentPoint[];
  counts: Record<string, number>;
  model_version: string | null;
}

export interface ProcessingMetrics {
  counts: Record<string, number>;
  stage_timings_s: Record<string, number>;
  transcription: Record<string, unknown> | null;
  diarization: Record<string, unknown> | null;
  alignment: Record<string, unknown> | null;
  intent: Record<string, unknown> | null;
  sentiment: Record<string, unknown> | null;
  mom: Record<string, unknown> | null;
  warnings: string[];
}

export interface Decision {
  decision: string;
  speaker: string | null;
  source_segment_ids: string[];
}

export interface ActionItem {
  task: string;
  owner: string | null;
  deadline: string | null;
  source_segment_ids: string[];
  confidence: number | null;
  status: "pending" | string;
}

export interface ExecutiveSummary {
  text: string;
  method: string;
  source_segment_ids: string[];
}

export interface SentimentBreakdown {
  positive: number;
  neutral: number;
  negative: number;
  analysed_segments: number;
}

export interface MeetingOverview {
  meeting_id: string;
  title: string | null;
  duration_seconds: number | null;
  participant_count: number;
  participants: string[];
  segment_count: number;
  decision_count: number;
  action_item_count: number;
  question_count: number;
  unresolved_issue_count: number;
  sentiment: SentimentBreakdown | null;
}

export interface DiscussionPoint {
  point: string;
  speaker: string | null;
  sentiment: string | null;
  source_segment_ids: string[];
}

export interface QuestionOrBlocker {
  text: string;
  kind: "question" | "blocker";
  speaker: string | null;
  source_segment_ids: string[];
}

export interface UnresolvedIssue {
  issue: string;
  speaker: string | null;
  source_segment_ids: string[];
}

export interface FollowUpRecommendation {
  recommendation: string;
  kind: string;
  speaker: string | null;
  source_segment_ids: string[];
  confidence: number | null;
}

/** GET /api/meetings/{id} */
export interface MeetingDetailResponse {
  meeting: MeetingSummary;
  transcript: TranscriptSegment[];
  speakers: SpeakerStatistics[];
  sentiment: SentimentSummary;
  overview: MeetingOverview | null;
  summary: ExecutiveSummary | null;
  decisions: Decision[];
  action_items: ActionItem[];
  questions: QuestionOrBlocker[];
  unresolved_issues: UnresolvedIssue[];
  follow_up_recommendations: FollowUpRecommendation[];
  metrics: ProcessingMetrics;
}
