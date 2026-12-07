import { describe, it } from "node:test";
import assert from "node:assert";
import {
  wordCountFromSegments,
  uniqueSpeakerCount,
  speakingTurns,
  assignSpeakerColors,
  colourFor,
  computeMeetingAnalytics,
  formatShare,
} from "../calculations.ts";
import type { MeetingDetailResponse } from "@/types/api";

export function makeSegment(overrides: Partial<import("@/types/api").TranscriptSegment> = {}) {
  return {
    segment_id: "seg-1",
    start_time: 0,
    end_time: 5,
    text: "Hello world",
    speaker_id: "spk-1",
    speaker_label: "Speaker 1",
    confidence: 0.9,
    intent_label: "AGENDA",
    intent_confidence: 0.8,
    sentiment: "positive",
    ...overrides,
  };
}

export function makeMeeting(): MeetingDetailResponse {
  const transcript = [
    makeSegment({ segment_id: "s1", start_time: 0, end_time: 5, text: "Hello world", speaker_id: "spk-1", intent_label: "AGENDA", sentiment: "positive" }),
    makeSegment({ segment_id: "s2", start_time: 5, end_time: 10, text: "Hi there everyone", speaker_id: "spk-1", intent_label: "QUESTION", sentiment: "neutral" }),
    makeSegment({ segment_id: "s3", start_time: 10, end_time: 15, text: "I agree", speaker_id: "spk-2", intent_label: null, sentiment: "positive" }),
    makeSegment({ segment_id: "s4", start_time: 15, end_time: 20, text: "", speaker_id: null, intent_label: null, sentiment: null }),
    makeSegment({ segment_id: "s5", start_time: 20, end_time: 25, text: "Thanks", speaker_id: "spk-2", intent_label: "DECISION", sentiment: "negative" }),
  ];
  return {
    meeting: {
      meeting_id: "m1",
      recording_id: "r1",
      filename: "strategy-sync.wav",
      title: "Strategy Sync",
      description: null,
      status: "completed",
      stage: "done",
      progress: 100,
      duration_seconds: 120,
      size_bytes: 1000,
      language: "en",
      job_id: null,
      attempts: 1,
      error: null,
      storage_backend: "local",
      created_at: "2026-01-01T00:00:00Z",
      updated_at: "2026-01-01T00:02:00Z",
      started_at: "2026-01-01T00:00:00Z",
      completed_at: "2026-01-01T00:02:00Z",
    },
    transcript,
    speakers: [
      { speaker_id: "spk-1", speaker_name: "Alice", segment_count: 2, speaking_time_s: 10, share_percent: 50 },
      { speaker_id: "spk-2", speaker_name: "Bob", segment_count: 2, speaking_time_s: 10, share_percent: 50 },
    ],
    sentiment: {
      timeline: [
        { start_ms: 0, end_ms: 5000, speaker_id: "spk-1", sentiment: "positive", confidence: 0.9 },
        { start_ms: 5000, end_ms: 10000, speaker_id: "spk-1", sentiment: "neutral", confidence: 0.8 },
        { start_ms: 10000, end_ms: 15000, speaker_id: "spk-2", sentiment: "positive", confidence: 0.85 },
        { start_ms: 20000, end_ms: 25000, speaker_id: "spk-2", sentiment: "negative", confidence: 0.7 },
      ],
      counts: { positive: 2, neutral: 1, negative: 1 },
      model_version: "sentiment-v1",
    },
    overview: {
      meeting_id: "m1",
      title: "Strategy Sync",
      duration_seconds: 120,
      participant_count: 2,
      participants: ["Alice", "Bob"],
      segment_count: 5,
      decision_count: 1,
      action_item_count: 1,
      question_count: 1,
      unresolved_issue_count: 0,
      sentiment: { positive: 2, neutral: 1, negative: 1, analysed_segments: 4 },
    },
    summary: {
      text: "The team discussed the agenda.",
      method: "extractive",
      source_segment_ids: ["s1"],
    },
    decisions: [
      { decision: "Adopt Q3 plan", speaker: "spk-2", source_segment_ids: ["s5"] },
    ],
    action_items: [
      {
        task: "Draft the memo",
        owner: "spk-1",
        deadline: "2026-02-01",
        source_segment_ids: ["s1"],
        confidence: 0.9,
        status: "pending",
      },
    ],
    questions: [
      { text: "Any questions?", kind: "question", speaker: "spk-1", source_segment_ids: ["s2"] },
    ],
    unresolved_issues: [],
    follow_up_recommendations: [],
    metrics: {
      counts: {},
      stage_timings_s: { asr: 5.5, diarization: 2.0, sentiment: 1.0 },
      transcription: null,
      diarization: null,
      alignment: null,
      intent: null,
      sentiment: null,
      mom: null,
      warnings: [],
    },
  };
}

describe("wordCountFromSegments", () => {
  it("counts words in segment text", () => {
    assert.strictEqual(wordCountFromSegments([makeSegment({ text: "Hello world" })]), 2);
  });
  it("treats empty/whitespace text as zero", () => {
    assert.strictEqual(wordCountFromSegments([makeSegment({ text: "   " })]), 0);
    assert.strictEqual(wordCountFromSegments([makeSegment({ text: "" })]), 0);
  });
  it("treats null text as zero", () => {
    assert.strictEqual(wordCountFromSegments([makeSegment({ text: null as unknown as string })]), 0);
  });
  it("returns zero for no segments", () => {
    assert.strictEqual(wordCountFromSegments([]), 0);
  });
});

describe("uniqueSpeakerCount", () => {
  it("distinguishes attributed speakers from unattributed segments", () => {
    const { attributed, unattributed } = uniqueSpeakerCount([
      makeSegment({ speaker_id: "spk-1" }),
      makeSegment({ speaker_id: "spk-1" }),
      makeSegment({ speaker_id: "spk-2" }),
      makeSegment({ speaker_id: null }),
      makeSegment({ speaker_id: null }),
    ]);
    assert.strictEqual(attributed, 2);
    assert.strictEqual(unattributed, 2);
  });
});

describe("speakingTurns", () => {
  it("groups consecutive same-speaker segments into turns", () => {
    const turns = speakingTurns([
      makeSegment({ segment_id: "a", start_time: 0, end_time: 5, speaker_id: "spk-1" }),
      makeSegment({ segment_id: "b", start_time: 5, end_time: 10, speaker_id: "spk-1" }),
      makeSegment({ segment_id: "c", start_time: 10, end_time: 15, speaker_id: "spk-2" }),
      makeSegment({ segment_id: "d", start_time: 15, end_time: 20, speaker_id: "spk-1" }),
    ]);
    assert.strictEqual(turns.length, 3);
    assert.strictEqual(turns[0]!.speakerId, "spk-1");
    assert.strictEqual(turns[0]!.durationSeconds, 10);
    assert.strictEqual(turns[1]!.speakerId, "spk-2");
    assert.strictEqual(turns[2]!.speakerId, "spk-1");
    assert.strictEqual(turns[2]!.durationSeconds, 5);
  });
  it("treats unattributed segments as their own turns", () => {
    const turns = speakingTurns([
      makeSegment({ segment_id: "a", start_time: 0, end_time: 5, speaker_id: null }),
      makeSegment({ segment_id: "b", start_time: 5, end_time: 10, speaker_id: null }),
    ]);
    assert.strictEqual(turns.length, 1);
    assert.strictEqual(turns[0]!.speakerId, null);
  });
});

describe("assignSpeakerColors / colourFor", () => {
  it("assigns stable colours by first-seen order", () => {
    const speakers = [
      { speaker_id: "spk-1", speaker_name: "Alice" },
      { speaker_id: "spk-2", speaker_name: "Bob" },
    ] as any[];
    const colours = assignSpeakerColors(speakers);
    assert.strictEqual(colours.get("spk-1"), colours.get("spk-1"));
    assert.notStrictEqual(colours.get("spk-1"), colours.get("spk-2"));
  });
  it("maps null speakers to the unknown colour", () => {
    const colours = assignSpeakerColors([]);
    assert.strictEqual(colourFor(null, colours), "#94a3b8");
  });
});

describe("formatShare", () => {
  it("renders zero as 0.0%, not dash", () => {
    assert.strictEqual(formatShare(0, 100), "0.0%");
  });
  it("renders dash for unknown total", () => {
    assert.strictEqual(formatShare(10, 0), "—");
    assert.strictEqual(formatShare(10, NaN as unknown as number), "—");
  });
});

describe("computeMeetingAnalytics", () => {
  it("derives word count and speaker count from real data", () => {
    const result = computeMeetingAnalytics(makeMeeting());
    assert.strictEqual(result.wordCount, 8); // Hello world(2) Hi there everyone(3) I agree(2) ""(0) Thanks(1)
    assert.strictEqual(result.speakerCount, 2);
    assert.strictEqual(result.unattributedSegmentCount, 1);
    assert.strictEqual(result.segmentCount, 5);
    assert.strictEqual(result.durationSeconds, 120);
  });
  it("computes per-speaker talk time with consistent colors", () => {
    const result = computeMeetingAnalytics(makeMeeting());
    assert.strictEqual(result.speakers.length, 2);
    const alice = result.speakers.find((s) => s.speaker_id === "spk-1");
    assert.ok(alice);
    assert.strictEqual(alice.speaking_time_s, 10);
    assert.strictEqual(typeof alice.color, "string");
    assert.strictEqual(alice.turnCount, 1); // s1+s2 are consecutive same-speaker, so they merge into one turn
    assert.strictEqual(alice.wordCount, 5); // "Hello world"(2) + "Hi there everyone"(3)
  });
  it("derives sentiment counts and timeline", () => {
    const result = computeMeetingAnalytics(makeMeeting());
    assert.deepStrictEqual(result.sentiment.counts, { positive: 2, neutral: 1, negative: 1 });
    assert.strictEqual(result.sentiment.analysedSegments, 4);
    assert.strictEqual(result.sentiment.timeline.length, 4);
    assert.strictEqual(result.sentiment.modelVersion, "sentiment-v1");
  });
  it("returns neutral markers for missing sentiment", () => {
    const meeting = makeMeeting();
    meeting.sentiment.timeline = [];
    meeting.overview = null;
    const result = computeMeetingAnalytics(meeting);
    assert.strictEqual(result.sentiment.analysedSegments, 0);
    assert.deepStrictEqual(result.sentiment.counts, {});
  });
  it("distinguishes unknown duration from zero", () => {
    const meeting = makeMeeting();
    meeting.meeting.duration_seconds = null;
    meeting.overview = null;
    const result = computeMeetingAnalytics(meeting);
    assert.strictEqual(result.durationSeconds, null);
  });
  it("preserves source transcript references", () => {
    const result = computeMeetingAnalytics(makeMeeting());
    assert.deepStrictEqual(result.actionItems[0]!.source_segment_ids, ["s1"]);
    assert.deepStrictEqual(result.decisions[0]!.source_segment_ids, ["s5"]);
    assert.ok(result.segmentWordCounts.find((w) => w.segmentId === "s1"));
  });
});
