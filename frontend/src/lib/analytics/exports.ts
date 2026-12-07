/**
 * Export helpers for Minutes of Meeting and structured insights. All content
 * is derived from the real API response — nothing is invented.
 */

import type {
  ActionItem,
  Decision,
  ExecutiveSummary,
  FollowUpRecommendation,
  MeetingDetailResponse,
  QuestionOrBlocker,
  TranscriptSegment,
  UnresolvedIssue,
} from "@/types/api";
import type { ComputedMeeting } from "./calculations";

export interface ExportPayload {
  meeting: ComputedMeeting;
  detail: MeetingDetailResponse;
  exportedAt: string;
}

/** Build structured Minutes of Meeting as Markdown from real API data. */
export function generateMoMMarkdown(payload: ExportPayload): string {
  const { meeting, detail, exportedAt } = payload;
  const {
    title,
    filename,
    durationSeconds,
    wordCount,
    speakerCount,
    unattributedSegmentCount,
    segmentCount,
    speakers,
    sentiment,
    summary,
    decisions,
    actionItems,
    questions,
    blockers,
    unresolvedIssues,
    followUpRecommendations,
  } = meeting;

  const lines: string[] = [];

  lines.push("# Minutes of Meeting");
  lines.push("");
  lines.push(`**Meeting:** ${meetingName(title, filename)}`);
  lines.push(`**Meeting ID:** ${meeting.meetingId}`);
  lines.push(`**Status:** ${meeting.status}`);
  lines.push(`**Exported at:** ${exportedAt}`);
  lines.push("");
  lines.push("## Meeting metrics");
  lines.push("");
  lines.push(`- Duration: ${formatDurationOrDash(durationSeconds)}`);
  lines.push(`- Word count: ${wordCount}`);
  lines.push(`- Transcript segments: ${segmentCount}`);
  lines.push(`- Detected speakers: ${speakerCount}`);
  if (unattributedSegmentCount > 0) {
    lines.push(
      `- Segments without speaker attribution: ${unattributedSegmentCount}`,
    );
  }
  lines.push(
    `- Total speaking time: ${formatDurationOrDash(meeting.totalSpeakingTimeSeconds)}`,
  );
  lines.push("");

  lines.push("## Sentiment");
  lines.push("");
  if (sentiment.analysedSegments > 0) {
    lines.push(`- Analysed segments: ${sentiment.analysedSegments}`);
    for (const [label, count] of Object.entries(sentiment.counts)) {
      lines.push(`  - ${capitalize(label)}: ${count}`);
    }
    if (sentiment.modelVersion) {
      lines.push(`- Model: ${sentiment.modelVersion}`);
    }
  } else {
    lines.push("- No sentiment analysis available for this meeting.");
  }
  lines.push("");

  lines.push("## Speakers and talk time");
  lines.push("");
  if (speakers.length > 0) {
    lines.push("| Speaker | Talk time | Share | Turns | Words |");
    lines.push("|---|---|---|---|---|");
    for (const speaker of speakers) {
      lines.push(
        `| ${speakerNameOrUnknown(speaker)} | ${formatDurationOrDash(
          speaker.speaking_time_s,
        )} | ${formatShare(speaker.speaking_time_s, meeting.totalSpeakingTimeSeconds)} | ${speaker.turnCount} | ${speaker.wordCount} |`,
      );
    }
  } else {
    lines.push("- No speaker attribution available.");
  }
  lines.push("");

  lines.push("## Executive summary");
  lines.push("");
  if (summary && summary.text.trim().length > 0) {
    lines.push(summary.text.trim());
    lines.push(`_(Method: ${summary.method}; source segments: ${summary.source_segment_ids.join(", ") || "none"})_`);
  } else {
    lines.push("- No executive summary was generated for this meeting.");
  }
  lines.push("");

  lines.push("## Key discussion points");
  lines.push("");
  const discussionPoints = detail.transcript.filter(
    (segment) => segment.intent_label && segment.intent_label.trim().length > 0,
  );
  if (discussionPoints.length > 0) {
    for (const segment of discussionPoints) {
      lines.push(
        `- [${formatTimestamp(segment.start_time)}] ${segment.intent_label} — ${truncate(segment.text, 160)}`,
      );
      lines.push(
        `  Source segments: ${segment.segment_id}`,
      );
    }
  } else {
    lines.push("- No discussion points were detected in the transcript.");
  }
  lines.push("");

  lines.push("## Decisions");
  lines.push("");
  if (decisions.length > 0) {
    for (const decision of decisions) {
      lines.push(
        `- ${decision.decision} (Speaker: ${speakerNameOrUnknownById(
          decision.speaker,
          speakers,
        )}; source segments: ${decision.source_segment_ids.join(", ") || "none"})`,
      );
    }
  } else {
    lines.push("- No confirmed decisions were detected.");
  }
  lines.push("");

  lines.push("## Action items");
  lines.push("");
  if (actionItems.length > 0) {
    lines.push("| Task | Owner | Deadline | Status | Source segments |");
    lines.push("|---|---|---|---|---|");
    for (const item of actionItems) {
      lines.push(
        `| ${item.task} | ${item.owner ?? "Unassigned"} | ${item.deadline ?? "No deadline"} | ${item.status} | ${item.source_segment_ids.join(", ") || "none"} |`,
      );
    }
  } else {
    lines.push("- No action items were captured.");
  }
  lines.push("");

  lines.push("## Questions and blockers");
  lines.push("");
  const allQuestions = [...questions, ...blockers];
  if (allQuestions.length > 0) {
    for (const item of allQuestions) {
      lines.push(
        `- [${item.kind}] ${item.text} (Speaker: ${speakerNameOrUnknownById(item.speaker, speakers)}; source segments: ${item.source_segment_ids.join(", ") || "none"})`,
      );
    }
  } else {
    lines.push("- No questions or blockers were raised.");
  }
  lines.push("");

  lines.push("## Unresolved issues");
  lines.push("");
  if (unresolvedIssues.length > 0) {
    for (const issue of unresolvedIssues) {
      lines.push(
        `- ${issue.issue} (Speaker: ${speakerNameOrUnknownById(
          issue.speaker,
          speakers,
        )}; source segments: ${issue.source_segment_ids.join(", ") || "none"})`,
      );
    }
  } else {
    lines.push("- No unresolved issues were recorded.");
  }
  lines.push("");

  lines.push("## Follow-up recommendations");
  lines.push("");
  if (followUpRecommendations.length > 0) {
    for (const rec of followUpRecommendations) {
      lines.push(
        `- ${rec.recommendation} (Suggested by ${speakerNameOrUnknownById(
          rec.speaker,
          speakers,
        )}; confidence: ${formatConfidence(rec.confidence)})`,
      );
    }
  } else {
    lines.push("- No follow-up suggestions were generated.");
  }
  lines.push("");

  lines.push("## Source transcript");
  lines.push("");
  if (detail.transcript.length > 0) {
    lines.push("| Time | Speaker | Segment |");
    lines.push("|---|---|---|");
    for (const segment of detail.transcript) {
      lines.push(
        `| ${formatTimestamp(segment.start_time)} | ${speakerNameOrUnknownById(
          segment.speaker_id,
          speakers,
        )} | ${escapePipe(segment.text ?? "")} |`,
      );
    }
  } else {
    lines.push("- No transcript available.");
  }

  return lines.join("\n") + "\n";
}

/** Build structured insights as a JSON document from real API data. */
export function generateInsightsJson(payload: ExportPayload): string {
  const { meeting, detail, exportedAt } = payload;
  const insights = {
    meeting: {
      meetingId: meeting.meetingId,
      title: meeting.title,
      filename: meeting.filename,
      status: meeting.status,
      exportedAt,
    },
    metrics: {
      durationSeconds: meeting.durationSeconds,
      wordCount: meeting.wordCount,
      speakerCount: meeting.speakerCount,
      unattributedSegmentCount: meeting.unattributedSegmentCount,
      segmentCount: meeting.segmentCount,
      totalSpeakingTimeSeconds: meeting.totalSpeakingTimeSeconds,
    },
    speakers: meeting.speakers.map((speaker) => ({
      speakerId: speaker.speaker_id,
      speakerName: speaker.speaker_name,
      speakingTimeSeconds: speaker.speaking_time_s,
      sharePercent: speaker.share_percent,
      segmentCount: speaker.segment_count,
      wordCount: speaker.wordCount,
      turnCount: speaker.turnCount,
      averageTurnLengthSeconds: speaker.averageTurnLengthSeconds,
      color: speaker.color,
    })),
    sentiment: {
      counts: meeting.sentiment.counts,
      analysedSegments: meeting.sentiment.analysedSegments,
      modelVersion: meeting.sentiment.modelVersion,
      timeline: meeting.sentiment.timeline.map((point) => ({
        startMs: point.start_ms,
        endMs: point.end_ms,
        speakerId: point.speaker_id,
        sentiment: point.sentiment,
        confidence: point.confidence,
      })),
    },
    summary: meeting.summary
      ? {
          text: meeting.summary.text,
          method: meeting.summary.method,
          sourceSegmentIds: meeting.summary.source_segment_ids,
        }
      : null,
    decisions: meeting.decisions.map((d) => ({
      decision: d.decision,
      speaker: d.speaker,
      sourceSegmentIds: d.source_segment_ids,
    })),
    actionItems: meeting.actionItems.map((item) => ({
      task: item.task,
      owner: item.owner,
      deadline: item.deadline,
      status: item.status,
      confidence: item.confidence,
      sourceSegmentIds: item.source_segment_ids,
    })),
    questions: meeting.questions.map((q) => ({
      text: q.text,
      kind: q.kind,
      speaker: q.speaker,
      sourceSegmentIds: q.source_segment_ids,
    })),
    blockers: meeting.blockers.map((b) => ({
      text: b.text,
      kind: b.kind,
      speaker: b.speaker,
      sourceSegmentIds: b.source_segment_ids,
    })),
    unresolvedIssues: meeting.unresolvedIssues.map((issue) => ({
      issue: issue.issue,
      speaker: issue.speaker,
      sourceSegmentIds: issue.source_segment_ids,
    })),
    followUpRecommendations: meeting.followUpRecommendations.map((r) => ({
      recommendation: r.recommendation,
      kind: r.kind,
      speaker: r.speaker,
      confidence: r.confidence,
      sourceSegmentIds: r.source_segment_ids,
    })),
    processingMetrics: detail.metrics,
  };
  return JSON.stringify(insights, null, 2) + "\n";
}

/** Trigger a browser download of a text file. */
export function downloadText(filename: string, content: string): void {
  const blob = new Blob([content], { type: "text/plain;charset=utf-8" });
  const url = URL.createObjectURL(blob);
  const anchor = document.createElement("a");
  anchor.href = url;
  anchor.download = filename;
  document.body.appendChild(anchor);
  anchor.click();
  document.body.removeChild(anchor);
  URL.revokeObjectURL(url);
}

export function downloadMarkdown(filename: string, content: string): void {
  downloadText(filename, content);
}

export function downloadJson(filename: string, content: string): void {
  downloadText(filename, content);
}

/** Sanitize a meeting display name. */
function meetingName(title: string | null, filename: string): string {
  return (title?.trim() || filename.replace(/\.[^.]+$/, "").replace(/[_-]+/g, " ")) || "Untitled meeting";
}

function formatDurationOrDash(seconds: number | null): string {
  if (seconds === null || seconds === undefined || !Number.isFinite(seconds))
    return "—";
  const total = Math.floor(seconds);
  const hours = Math.floor(total / 3600);
  const minutes = Math.floor((total % 3600) / 60);
  const remainder = total % 60;
  if (hours > 0) return `${hours}h ${minutes}m ${remainder}s`;
  if (minutes > 0) return `${minutes}m ${remainder}s`;
  return `${remainder}s`;
}

function formatTimestamp(seconds: number): string {
  const safe = Math.max(0, Math.floor(seconds));
  const minutes = Math.floor(safe / 60);
  const remainder = safe % 60;
  return `${String(minutes).padStart(2, "0")}:${String(remainder).padStart(2, "0")}`;
}

function capitalize(value: string): string {
  return value.charAt(0).toUpperCase() + value.slice(1);
}

function formatConfidence(value: number | null): string {
  if (value === null || value === undefined) return "—";
  return `${Math.round(value * 100)}%`;
}

function formatShare(value: number, total: number): string {
  if (!Number.isFinite(value) || !Number.isFinite(total) || total <= 0)
    return "—";
  return `${((value / total) * 100).toFixed(1)}%`;
}

function speakerNameOrUnknown(speaker: { speaker_name: string | null }): string {
  return speaker.speaker_name ?? "Unknown speaker";
}

function speakerNameOrUnknownById(
  speakerId: string | null,
  speakers: { speaker_id: string; speaker_name: string | null }[],
): string {
  if (!speakerId) return "Unknown speaker";
  const match = speakers.find((s) => s.speaker_id === speakerId);
  return match ? speakerNameOrUnknown(match) : "Unknown speaker";
}

function truncate(text: string, max: number): string {
  if (text.length <= max) return text;
  return text.slice(0, max).trimEnd() + "…";
}

function escapePipe(text: string): string {
  return text.replace(/\|/g, "\\|");
}
