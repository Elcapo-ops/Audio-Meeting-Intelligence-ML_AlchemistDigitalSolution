import { describe, it } from "node:test";
import assert from "node:assert";
import {
  generateMoMMarkdown,
  generateInsightsJson,
} from "../exports.ts";
import { computeMeetingAnalytics } from "../calculations.ts";
import type { ExportPayload } from "../exports.ts";
import type {
  MeetingDetailResponse,
  TranscriptSegment,
} from "@/types/api";

function makeSegment(
  overrides: Partial<TranscriptSegment> = {},
) {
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

function makeMeeting(): MeetingDetailResponse {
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

describe("generateMoMMarkdown", () => {
  it("renders a structured MoM from real API data", () => {
    const meeting = computeMeetingAnalytics(makeMeeting());
    const payload: ExportPayload = {
      meeting,
      detail: makeMeeting(),
      exportedAt: "2026-01-02T00:00:00Z",
    };
    const markdown = generateMoMMarkdown(payload);

    assert.ok(markdown.includes("# Minutes of Meeting"));
    assert.ok(markdown.includes("Strategy Sync"));
    assert.ok(markdown.includes("m1"));
    assert.ok(markdown.includes("2026-01-02T00:00:00Z"));
    assert.ok(markdown.includes("## Sentiment"));
    assert.ok(markdown.includes("## Speakers and talk time"));
    assert.ok(markdown.includes("## Executive summary"));
    assert.ok(markdown.includes("## Key discussion points"));
    assert.ok(markdown.includes("## Decisions"));
    assert.ok(markdown.includes("## Action items"));
    assert.ok(markdown.includes("## Questions and blockers"));
    assert.ok(markdown.includes("## Unresolved issues"));
    assert.ok(markdown.includes("## Source transcript"));
    assert.ok(markdown.includes("Source segments: s1"));
    assert.ok(markdown.includes("source segments: s5"));
    assert.ok(markdown.includes("Adopt Q3 plan"));
    assert.ok(markdown.includes("Draft the memo"));
    // Zero vs unknown: word count of 0 is rendered as 0, not omitted.
    assert.ok(markdown.includes("- Word count: 8"));
  });

  it("shows empty states when information is unavailable", () => {
    const base = computeMeetingAnalytics(makeMeeting());
    const empty: typeof base = {
      ...base,
      summary: null,
      decisions: [],
      actionItems: [],
      questions: [],
      blockers: [],
      unresolvedIssues: [],
      followUpRecommendations: [],
      speakers: [],
      sentiment: { ...base.sentiment, timeline: [], counts: {}, analysedSegments: 0 },
    };
    const markdown = generateMoMMarkdown({
      meeting: empty,
      detail: makeMeeting(),
      exportedAt: "2026-01-02T00:00:00Z",
    });
    assert.ok(markdown.includes("No executive summary was generated"));
    assert.ok(markdown.includes("No confirmed decisions were detected"));
    assert.ok(markdown.includes("No action items were captured"));
    assert.ok(markdown.includes("No questions or blockers were raised"));
    assert.ok(markdown.includes("No unresolved issues were recorded"));
    assert.ok(markdown.includes("No speaker attribution available"));
  });
});

describe("generateInsightsJson", () => {
  it("produces valid, structured JSON from real API data", () => {
    const meeting = computeMeetingAnalytics(makeMeeting());
    const payload: ExportPayload = {
      meeting,
      detail: makeMeeting(),
      exportedAt: "2026-01-02T00:00:00Z",
    };
    const json = generateInsightsJson(payload);
    const parsed = JSON.parse(json);

    assert.strictEqual(parsed.meeting.meetingId, "m1");
    assert.strictEqual(parsed.meeting.title, "Strategy Sync");
    assert.strictEqual(parsed.metrics.wordCount, 8);
    assert.strictEqual(parsed.metrics.speakerCount, 2);
    assert.deepStrictEqual(parsed.sentiment.counts, { positive: 2, neutral: 1, negative: 1 });
    assert.strictEqual(parsed.sentiment.analysedSegments, 4);
    assert.strictEqual(parsed.sentiment.modelVersion, "sentiment-v1");
    assert.strictEqual(parsed.sentiment.timeline.length, 4);
    assert.deepStrictEqual(parsed.sentiment.timeline[0], {
      startMs: 0,
      endMs: 5000,
      speakerId: "spk-1",
      sentiment: "positive",
      confidence: 0.9,
    });
    assert.deepStrictEqual(parsed.decisions, [
      { decision: "Adopt Q3 plan", speaker: "spk-2", sourceSegmentIds: ["s5"] },
    ]);
    assert.deepStrictEqual(parsed.actionItems, [
      {
        task: "Draft the memo",
        owner: "spk-1",
        deadline: "2026-02-01",
        status: "pending",
        confidence: 0.9,
        sourceSegmentIds: ["s1"],
      },
    ]);
    assert.deepStrictEqual(parsed.summary, {
      text: "The team discussed the agenda.",
      method: "extractive",
      sourceSegmentIds: ["s1"],
    });
    assert.deepStrictEqual(parsed.processingMetrics.stage_timings_s, {
      asr: 5.5,
      diarization: 2.0,
      sentiment: 1.0,
    });
  });

  it("represents missing sentiment as empty, not invented", () => {
    const base = computeMeetingAnalytics(makeMeeting());
    const empty: typeof base = {
      ...base,
      sentiment: { ...base.sentiment, timeline: [], counts: {}, analysedSegments: 0, modelVersion: null },
    };
    const json = generateInsightsJson({
      meeting: empty,
      detail: makeMeeting(),
      exportedAt: "2026-01-02T00:00:00Z",
    });
    const parsed = JSON.parse(json);
    assert.deepStrictEqual(parsed.sentiment.counts, {});
    assert.strictEqual(parsed.sentiment.analysedSegments, 0);
    assert.strictEqual(parsed.sentiment.modelVersion, null);
    assert.deepStrictEqual(parsed.sentiment.timeline, []);
  });
});
