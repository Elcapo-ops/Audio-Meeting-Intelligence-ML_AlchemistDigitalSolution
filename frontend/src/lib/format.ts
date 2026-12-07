/** Presentation helpers shared by every page. */

import type { ProcessingStage } from "@/types/api";

/** Human-readable duration from a number of seconds. */
export function formatDuration(totalSeconds: number | null | undefined): string {
  if (totalSeconds === null || totalSeconds === undefined) return "—";
  if (!Number.isFinite(totalSeconds) || totalSeconds < 0) {
    return "—";
  }

  // Round, so a 8.92 s recording reads as 9s everywhere (the list endpoint
  // rounds the same value, and flooring here showed 8s on the detail page).
  const seconds = Math.round(totalSeconds);
  const hours = Math.floor(seconds / 3600);
  const minutes = Math.floor((seconds % 3600) / 60);
  const remainder = seconds % 60;

  if (hours > 0) {
    return `${hours}h ${minutes}m`;
  }
  if (minutes > 0) {
    return `${minutes}m ${remainder}s`;
  }
  return `${remainder}s`;
}

export function formatTimestamp(seconds: number): string {
  const safe = Math.max(0, Math.floor(seconds));
  const minutes = Math.floor(safe / 60);
  const remainder = safe % 60;
  return `${String(minutes).padStart(2, "0")}:${String(remainder).padStart(2, "0")}`;
}

export function formatDateTime(value: string | null | undefined): string {
  if (!value) return "—";
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return "—";
  return new Intl.DateTimeFormat(undefined, {
    dateStyle: "medium",
    timeStyle: "short",
  }).format(date);
}

export function formatDate(value: string | null | undefined): string {
  if (!value) return "—";
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return "—";
  return new Intl.DateTimeFormat(undefined, { dateStyle: "medium" }).format(date);
}

export function formatBytes(bytes: number): string {
  if (!Number.isFinite(bytes) || bytes <= 0) return "0 B";
  const units = ["B", "KB", "MB", "GB"];
  const exponent = Math.min(units.length - 1, Math.floor(Math.log(bytes) / Math.log(1024)));
  const value = bytes / 1024 ** exponent;
  return `${value.toFixed(exponent === 0 ? 0 : 1)} ${units[exponent]}`;
}

export function formatPercent(value: number, digits = 0): string {
  if (!Number.isFinite(value)) return "—";
  return `${value.toFixed(digits)}%`;
}

const STAGE_LABELS: Record<ProcessingStage, string> = {
  uploaded: "Uploaded",
  preprocessing: "Preprocessing",
  asr: "Transcribing",
  diarization: "Diarizing",
  // Each stage needs its own label: the metrics list shows every completed
  // stage, so shared labels read as duplicated rows.
  alignment: "Aligning speakers",
  intent: "Classifying intent",
  sentiment: "Analyzing sentiment",
  mom: "Summarizing",
  persistence: "Saving",
  done: "Completed",
};

export function stageLabel(stage: ProcessingStage | string): string {
  // Metrics report the raw stage keys ("asr", "mom"); anything unknown falls
  // back to the key itself instead of rendering an empty label.
  return STAGE_LABELS[stage as ProcessingStage] ?? stage.replaceAll("_", " ");
}

export function shortId(value: string): string {
  return value.length > 10 ? value.slice(0, 8) : value;
}

export function meetingName(filename: string, title: string | null): string {
  // A leading separator (`_probe_upload.wav`) becomes a leading space, so the
  // derived name is trimmed before it is shown or put in quotes.
  return (
    title?.trim() ||
    filename
      .replace(/\.[^.]+$/, "")
      .replace(/[_-]+/g, " ")
      .trim()
  );
}
