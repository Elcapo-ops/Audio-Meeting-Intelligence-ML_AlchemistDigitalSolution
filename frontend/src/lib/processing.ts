/** The eight user-facing phases of the backend pipeline. */

import type { MeetingStatus, ProcessingStage } from "@/types/api";

export const PROCESSING_PHASES = [
  { key: "uploaded", label: "Uploaded", description: "Recording stored securely" },
  { key: "queued", label: "Queued", description: "Waiting for a pipeline worker" },
  { key: "preprocessing", label: "Preprocessing", description: "Validating and normalising audio" },
  { key: "transcribing", label: "Transcribing", description: "Speech recognition with timestamps" },
  { key: "diarizing", label: "Diarizing", description: "Speaker detection and alignment" },
  { key: "analyzing", label: "Analyzing", description: "Intent and sentiment classification" },
  { key: "summarizing", label: "Summarizing", description: "Minutes, decisions and action items" },
  { key: "completed", label: "Completed", description: "Results ready to review" },
] as const;

export type ProcessingPhase = (typeof PROCESSING_PHASES)[number];

/** Index into PROCESSING_PHASES for the current backend state. */
export function processingPhaseIndex(
  status: MeetingStatus,
  stage: ProcessingStage,
): number {
  if (status === "completed" || stage === "done") return 7;
  if (status === "pending") return 0;
  if (status === "queued" || stage === "uploaded") return 1;

  switch (stage) {
    case "preprocessing":
      return 2;
    case "asr":
      return 3;
    case "diarization":
    case "alignment":
      return 4;
    case "intent":
    case "sentiment":
      return 5;
    case "mom":
    case "persistence":
      return 6;
    default:
      return 1;
  }
}

export function isActiveStatus(status: MeetingStatus): boolean {
  return status === "pending" || status === "queued" || status === "processing";
}
