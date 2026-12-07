/**
 * Meeting-intelligence calculations derived exclusively from the FastAPI
 * detail response. Nothing here is simulated or inferred beyond what the
 * pipeline actually returned.
 */

import type {
  ActionItem,
  Decision,
  ExecutiveSummary,
  FollowUpRecommendation,
  MeetingDetailResponse,
  QuestionOrBlocker,
  SentimentPoint,
  SpeakerStatistics,
  TranscriptSegment,
  UnresolvedIssue,
} from "@/types/api";

/** Fixed speaker palette — the same speaker always receives the same colour
 *  across every chart and card, so talk-time, turns and sentiment stay
 *  comparable at a glance. */
export const SPEAKER_COLORS = [
  "#172554", // navy (brand)
  "#4f46e5", // indigo (accent)
  "#1d4ed8", // blue
  "#059669", // green
  "#d97706", // amber
  "#dc2626", // red
  "#7c3aed", // violet
  "#be185d", // pink
  "#0f766e", // teal
  "#b45309", // orange
] as const;

export type SpeakerColor = (typeof SPEAKER_COLORS)[number] | "#94a3b8";

/** Assign a stable colour to every speaker by first-seen order. Null speakers
 *  (no diarization) are grouped under "Unknown speaker" and share one colour. */
export function assignSpeakerColors(
  speakers: SpeakerStatistics[],
): Map<string, SpeakerColor> {
  const colours = new Map<string, SpeakerColor>();
  let index = 0;
  for (const speaker of speakers) {
    if (colours.has(speaker.speaker_id)) continue;
    const colour = SPEAKER_COLORS[index % SPEAKER_COLORS.length];
    if (colour === undefined) continue;
    colours.set(speaker.speaker_id, colour);
    index += 1;
  }
  return colours;
}

export function colourFor(
  speakerId: string | null,
  colours: Map<string, SpeakerColor>,
  unknownColour: SpeakerColor = "#94a3b8",
): SpeakerColor {
  if (speakerId === null || speakerId === "") return unknownColour;
  return colours.get(speakerId) ?? unknownColour;
}

/** Word count derived from the actual transcript text. A segment with empty
 *  or whitespace-only text contributes zero — distinct from "unknown". */
export function wordCountFromSegments(
  segments: TranscriptSegment[],
): number {
  return segments.reduce((total, segment) => {
    const text = (segment.text ?? "").trim();
    if (text.length === 0) return total;
    return total + text.split(/\s+/).length;
  }, 0);
}

export function uniqueSpeakerCount(
  segments: TranscriptSegment[],
): { attributed: number; unattributed: number } {
  const attributed = new Set<string>();
  let unattributed = 0;
  for (const segment of segments) {
    if (segment.speaker_id && segment.speaker_id.trim().length > 0) {
      attributed.add(segment.speaker_id);
    } else {
      unattributed += 1;
    }
  }
  return { attributed: attributed.size, unattributed };
}

/** A speaking turn is a maximal run of consecutive segments attributed to the
 *  same speaker. Turn boundaries fall on speaker changes or unattributed
 *  segments. */
export interface SpeakingTurn {
  speakerId: string | null;
  speakerName: string | null;
  startTime: number;
  endTime: number;
  durationSeconds: number;
}

export function speakingTurns(segments: TranscriptSegment[]): SpeakingTurn[] {
  const turns: SpeakingTurn[] = [];
  let current: SpeakingTurn | null = null;

  for (const segment of segments) {
    if (current !== null && current.speakerId === segment.speaker_id) {
      current.endTime = segment.end_time;
      current.durationSeconds = segment.end_time - current.startTime;
    } else {
      if (current !== null) turns.push(current);
      current = {
        speakerId: segment.speaker_id,
        speakerName: segment.speaker_label ?? null,
        startTime: segment.start_time,
        endTime: segment.end_time,
        durationSeconds: segment.end_time - segment.start_time,
      };
    }
  }
  if (current !== null) turns.push(current);
  return turns;
}

export interface ComputedSpeaker extends SpeakerStatistics {
  color: SpeakerColor;
  wordCount: number;
  turnCount: number;
  averageTurnLengthSeconds: number | null;
}

export interface ComputedSentiment {
  counts: Record<string, number>;
  analysedSegments: number;
  timeline: SentimentPoint[];
  modelVersion: string | null;
}

export interface ComputedMeeting {
  meetingId: string;
  title: string | null;
  filename: string;
  status: string;
  durationSeconds: number | null;
  wordCount: number;
  speakerCount: number; // speakers with attribution
  unattributedSegmentCount: number;
  segmentCount: number;
  speakers: ComputedSpeaker[];
  totalSpeakingTimeSeconds: number;
  sentiment: ComputedSentiment;
  summary: ExecutiveSummary | null;
  decisions: Decision[];
  actionItems: ActionItem[];
  questions: QuestionOrBlocker[];
  blockers: QuestionOrBlocker[];
  unresolvedIssues: UnresolvedIssue[];
  followUpRecommendations: FollowUpRecommendation[];
  metrics: MeetingDetailResponse["metrics"];
  segmentWordCounts: { segmentId: string; words: number; startTime: number }[];
}

export function computeMeetingAnalytics(
  detail: MeetingDetailResponse,
): ComputedMeeting {
  const { transcript, speakers, sentiment, overview, metrics } = detail;

  const colours = assignSpeakerColors(speakers);
  const segmentWordCounts = transcript.map((segment) => ({
    segmentId: segment.segment_id,
    words: wordCountFromSegments([segment]),
    startTime: segment.start_time,
  }));

  const { attributed, unattributed } = uniqueSpeakerCount(transcript);

  const turns = speakingTurns(transcript);
  const turnsBySpeaker = new Map<string, { count: number; totalSeconds: number }>();
  for (const turn of turns) {
    if (!turn.speakerId) continue;
    const entry = turnsBySpeaker.get(turn.speakerId) ?? {
      count: 0,
      totalSeconds: 0,
    };
    entry.count += 1;
    entry.totalSeconds += turn.durationSeconds;
    turnsBySpeaker.set(turn.speakerId, entry);
  }

  const computedSpeakers: ComputedSpeaker[] = speakers.map((speaker) => {
    const turnsEntry = turnsBySpeaker.get(speaker.speaker_id);
    return {
      ...speaker,
      color: colourFor(speaker.speaker_id, colours),
      wordCount: wordCountFromSegments(
        transcript.filter((segment) => segment.speaker_id === speaker.speaker_id),
      ),
      turnCount: turnsEntry?.count ?? 0,
      averageTurnLengthSeconds:
        turnsEntry && turnsEntry.count > 0
          ? turnsEntry.totalSeconds / turnsEntry.count
          : null,
    };
  });

  const totalSpeakingTimeSeconds = computedSpeakers.reduce(
    (total, speaker) => total + speaker.speaking_time_s,
    0,
  );

  const sentimentCounts: Record<string, number> = {};
  let analysedSegments = 0;
  for (const point of sentiment.timeline) {
    analysedSegments += 1;
    sentimentCounts[point.sentiment] = (sentimentCounts[point.sentiment] ?? 0) + 1;
  }
  // Fall back to overview sentiment counts if the timeline is empty but
  // summary counts exist (both are real API data).
  if (analysedSegments === 0 && overview?.sentiment) {
    Object.assign(sentimentCounts, {
      positive: overview.sentiment.positive,
      neutral: overview.sentiment.neutral,
      negative: overview.sentiment.negative,
    });
    analysedSegments =
      overview.sentiment.positive +
      overview.sentiment.neutral +
      overview.sentiment.negative;
  }

  const questions = detail.questions.filter(
    (item) => item.kind === "question",
  );
  const blockers = detail.questions.filter((item) => item.kind === "blocker");

  return {
    meetingId: detail.meeting.meeting_id,
    title: detail.meeting.title,
    filename: detail.meeting.filename,
    status: detail.meeting.status,
    durationSeconds:
      overview?.duration_seconds ?? detail.meeting.duration_seconds ?? null,
    wordCount: wordCountFromSegments(transcript),
    speakerCount: attributed,
    unattributedSegmentCount: unattributed,
    segmentCount: transcript.length,
    speakers: computedSpeakers,
    totalSpeakingTimeSeconds,
    sentiment: {
      counts: sentimentCounts,
      analysedSegments,
      timeline: sentiment.timeline,
      modelVersion: sentiment.model_version ?? null,
    },
    summary: detail.summary ?? null,
    decisions: detail.decisions,
    actionItems: detail.action_items,
    questions,
    blockers,
    unresolvedIssues: detail.unresolved_issues,
    followUpRecommendations: detail.follow_up_recommendations,
    metrics,
    segmentWordCounts,
  };
}

export function formatShare(value: number, total: number): string {
  if (!Number.isFinite(value) || !Number.isFinite(total) || total <= 0)
    return "—";
  return `${((value / total) * 100).toFixed(1)}%`;
}

export function hasData<T>(items: T[] | null | undefined): items is T[] {
  return Array.isArray(items) && items.length > 0;
}
