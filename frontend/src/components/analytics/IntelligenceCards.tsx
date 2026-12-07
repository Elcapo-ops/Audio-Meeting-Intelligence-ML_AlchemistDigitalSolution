"use client";

import { Badge } from "@/components/ui/Badge";
import { Card, CardBody, CardHeader } from "@/components/ui/Card";
import { EmptyState } from "@/components/ui/EmptyState";
import type {
  ActionItem,
  Decision,
  ExecutiveSummary,
  FollowUpRecommendation,
  QuestionOrBlocker,
  TranscriptSegment,
  UnresolvedIssue,
} from "@/types/api";
import type { ComputedMeeting } from "@/lib/analytics/calculations";

interface IntelligenceCardsProps {
  meeting: ComputedMeeting;
  transcript: TranscriptSegment[];
}

function SectionEmpty({ message }: { message: string }) {
  return <p className="px-5 py-6 text-sm text-muted">{message}</p>;
}

function SegmentRefs({ ids }: { ids: string[] }) {
  if (ids.length === 0) return null;
  return (
    <span className="mt-1 flex flex-wrap gap-1">
      {ids.map((id) => (
        <span
          key={id}
          className="rounded bg-surface-muted px-1.5 py-0.5 font-mono text-[10px] text-faint"
        >
          seg {id}
        </span>
      ))}
    </span>
  );
}

export function IntelligenceCards({ meeting, transcript }: IntelligenceCardsProps) {
  const {
    summary,
    decisions,
    actionItems,
    questions,
    blockers,
    unresolvedIssues,
    followUpRecommendations,
  } = meeting;

  const allQuestionsAndBlockers = [...questions, ...blockers];

  // Key discussion points come from intent-labelled transcript segments — real
  // API data, never invented conclusions.
  const discussionPoints = transcript.filter(
    (segment) => segment.intent_label && segment.intent_label.trim().length > 0,
  );

  return (
    <div className="grid gap-6 md:grid-cols-2 lg:grid-cols-3">
      {/* Executive summary */}
      <Card>
        <CardHeader
          title="Executive summary"
          description="Generated from the meeting transcript."
          action={summary ? <Badge tone="neutral">{summary.method}</Badge> : null}
        />
        <CardBody>
          {summary && summary.text.trim().length > 0 ? (
            <>
              <p className="text-sm leading-6 whitespace-pre-line text-ink">
                {summary.text}
              </p>
              <p className="mt-2 text-xs text-muted">
                Source segments:{" "}
                {summary.source_segment_ids.join(", ") || "none"}
              </p>
            </>
          ) : (
            <SectionEmpty message="No executive summary was generated." />
          )}
        </CardBody>
      </Card>

      {/* Key discussion points */}
      <Card>
        <CardHeader
          title="Key discussion points"
          description="Intent-labelled transcript segments."
          action={<Badge tone="neutral">{discussionPoints.length}</Badge>}
        />
        <CardBody className="space-y-3">
          {discussionPoints.length === 0 ? (
            <SectionEmpty message="No discussion points were detected." />
          ) : (
            <>
              {discussionPoints.map((segment, index) => (
                <div key={index} className="px-5 py-2.5 border-b border-line last:border-0">
                  <p className="text-sm leading-relaxed text-ink">{segment.text}</p>
                  <p className="mt-1 text-xs text-muted flex items-center gap-1.5">
                    <span className="font-mono">{segment.intent_label}</span>{" · "}
                    <span>{formatTime(segment.start_time)}</span>
                    <SegmentRefs ids={[segment.segment_id]} />
                  </p>
                </div>
              ))}
            </>
          )}
        </CardBody>
      </Card>

      {/* Decisions */}
      <Card>
        <CardHeader
          title="Decisions made"
          description="Confirmed decisions only."
          action={<Badge tone="accent">{decisions.length}</Badge>}
        />
        <CardBody className="divide-y divide-line">
          {decisions.length === 0 ? (
            <SectionEmpty message="No confirmed decisions were detected." />
          ) : (
            <>
              {decisions.map((decision, index) => (
                <div key={index} className="px-5 py-3">
                  <p className="text-sm leading-relaxed text-ink">{decision.decision}</p>
                  <p className="mt-1 text-xs text-muted flex items-center gap-1.5">
                    {decision.speaker ?? "Unknown speaker"}
                    <SegmentRefs ids={decision.source_segment_ids} />
                  </p>
                </div>
              ))}
            </>
          )}
        </CardBody>
      </Card>

      {/* Questions and blockers */}
      <Card>
        <CardHeader
          title="Questions and blockers"
          description={`${questions.length} questions · ${blockers.length} blockers`}
        />
        <CardBody className="divide-y divide-line">
          {allQuestionsAndBlockers.length === 0 ? (
            <SectionEmpty message="No questions or blockers were raised." />
          ) : (
            <>
              {allQuestionsAndBlockers.map((item, index) => (
                <div key={index} className="px-5 py-3">
                  <div className="flex items-start justify-between gap-2">
                    <p className="text-sm leading-relaxed text-ink">{item.text}</p>
                    <Badge
                      tone={item.kind === "blocker" ? "warning" : "info"}
                    >
                      {item.kind}
                    </Badge>
                  </div>
                  <p className="mt-1 text-xs text-muted">
                    {item.speaker ?? "Unknown speaker"}
                    <SegmentRefs ids={item.source_segment_ids} />
                  </p>
                </div>
              ))}
            </>
          )}
        </CardBody>
      </Card>

      {/* Unresolved issues */}
      <Card>
        <CardHeader
          title="Unresolved issues"
          description="Still open after the meeting."
          action={<Badge tone="warning">{unresolvedIssues.length}</Badge>}
        />
        <CardBody className="divide-y divide-line">
          {unresolvedIssues.length === 0 ? (
            <SectionEmpty message="No unresolved issues were recorded." />
          ) : (
            <>
              {unresolvedIssues.map((issue, index) => (
                <div key={index} className="px-5 py-3">
                  <p className="text-sm leading-relaxed text-ink">{issue.issue}</p>
                  <p className="mt-1 text-xs text-muted flex items-center gap-1.5">
                    {issue.speaker ?? "Unknown speaker"}
                    <SegmentRefs ids={issue.source_segment_ids} />
                  </p>
                </div>
              ))}
            </>
          )}
        </CardBody>
      </Card>

      {/* Follow-up recommendations */}
      <Card>
        <CardHeader
          title="Follow-up recommendations"
          description="Suggestions, not commitments made in the meeting."
          action={<Badge tone="neutral">{followUpRecommendations.length}</Badge>}
        />
        <CardBody className="divide-y divide-line">
          {followUpRecommendations.length === 0 ? (
            <SectionEmpty message="No follow-up suggestions were generated." />
          ) : (
            <>
              {followUpRecommendations.map((item, index) => (
                <div key={index} className="px-5 py-3">
                  <p className="text-sm leading-relaxed text-ink">{item.recommendation}</p>
                  <p className="mt-1 text-xs text-muted">
                    Suggested by {item.speaker ?? "unknown speaker"} · confidence{" "}
                    {item.confidence !== null ? `${Math.round(item.confidence * 100)}%` : "—"}
                  </p>
                  <SegmentRefs ids={item.source_segment_ids} />
                </div>
              ))}
            </>
          )}
        </CardBody>
      </Card>
    </div>
  );
}

function formatTime(seconds: number): string {
  const safe = Math.max(0, Math.floor(seconds));
  const minutes = Math.floor(safe / 60);
  const remainder = safe % 60;
  return `${String(minutes).padStart(2, "0")}:${String(remainder).padStart(2, "0")}`;
}
