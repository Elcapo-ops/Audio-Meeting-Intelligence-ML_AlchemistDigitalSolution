"use client";

import {
  Activity,
  Clock3,
  FileText,
  Printer,
  Users,
} from "lucide-react";
import Link from "next/link";
import { useParams } from "next/navigation";
import { useState } from "react";

import { ActionBoard } from "@/components/analytics/ActionBoard";
import { IntelligenceCards } from "@/components/analytics/IntelligenceCards";
import { PrintableMoMView } from "@/components/analytics/PrintableMoMView";
import { SentimentDistributionChart } from "@/components/analytics/SentimentDistributionChart";
import { SentimentTimelineChart } from "@/components/analytics/SentimentTimelineChart";
import { SpeakingTurnsChart } from "@/components/analytics/SpeakingTurnsChart";
import { SpeakerTalkTimeChart } from "@/components/analytics/SpeakerTalkTimeChart";
import { Badge } from "@/components/ui/Badge";
import { Card, CardBody, CardHeader } from "@/components/ui/Card";
import { EmptyState } from "@/components/ui/EmptyState";
import { ErrorState } from "@/components/ui/ErrorState";
import { PageHeader } from "@/components/ui/PageHeader";
import { StatCard } from "@/components/ui/StatCard";
import { meetingsApi } from "@/lib/api/endpoints";
import { ApiError } from "@/lib/api/client";
import { errorHint, errorMessage } from "@/lib/errors";
import { formatDateTime, formatDuration, meetingName, shortId } from "@/lib/format";
import { computeMeetingAnalytics } from "@/lib/analytics/calculations";
import {
  downloadJson,
  downloadMarkdown,
  generateInsightsJson,
  generateMoMMarkdown,
} from "@/lib/analytics/exports";
import { useApiResource } from "@/lib/hooks/useApiResource";
import type { MeetingDetailResponse } from "@/types/api";

export default function MeetingAnalyticsPage() {
  const params = useParams<{ id: string }>();
  const id = params.id;

  const { data, error, loading, reload } = useApiResource(
    (signal) => meetingsApi.detail(id, signal),
    id,
  );

  const [printable, setPrintable] = useState(false);

  const computed =
    data && !loading ? computeMeetingAnalytics(data) : null;

  const detail = data as MeetingDetailResponse | undefined;

  if (error) {
    const notFound = error instanceof ApiError && error.status === 404;
    return (
      <div className="space-y-6">
        <Link
          href={`/meetings/${id}`}
          className="inline-flex items-center gap-1.5 text-sm font-medium text-muted hover:text-ink"
        >
          <Activity aria-hidden="true" className="size-4" />
          Back to meeting
        </Link>
        <ErrorState
          title={notFound ? "Meeting not found" : "Could not load analytics"}
          message={
            notFound
              ? "This meeting does not exist or has been deleted."
              : errorMessage(error)
          }
          hint={notFound ? undefined : errorHint(error)}
          onRetry={notFound ? undefined : reload}
        />
      </div>
    );
  }

  if (loading && !computed) {
    return (
      <div className="space-y-6" aria-busy="true" aria-label="Loading analytics">
        <div className="grid gap-4 sm:grid-cols-4">
          {[...Array(6)].map((_, index) => (
            <StatCard key={index} label="Loading…" value="—" loading />
          ))}
        </div>
        <div className="grid gap-6 xl:grid-cols-2">
          <Card className="h-64"><div className="h-full" /></Card>
          <Card className="h-64"><div className="h-full" /></Card>
        </div>
      </div>
    );
  }

  if (!computed || !detail) return null;

  const {
    durationSeconds,
    wordCount,
    speakerCount,
    unattributedSegmentCount,
    segmentCount,
    speakers,
    totalSpeakingTimeSeconds,
    sentiment,
    summary,
    decisions,
    actionItems,
    questions,
    blockers,
    unresolvedIssues,
    metrics,
  } = computed;

  const stageTimings = metrics?.stage_timings_s ?? {};
  const processingSeconds = Object.values(stageTimings).reduce(
    (total, value) => total + value,
    0,
  );

  const filename = detail.meeting.filename;
  const meetingTitle = detail.meeting.title ?? filename;

  const downloadMoM = () => {
    const stamp = new Date().toISOString().replace(/[:.]/g, "-").slice(0, 13);
    const markdown = generateMoMMarkdown({
      meeting: computed,
      detail,
      exportedAt: new Date().toISOString(),
    });
    downloadMarkdown(`MoM-${shortId(detail.meeting.meeting_id)}-${stamp}.md`, markdown);
  };

  const downloadInsights = () => {
    const stamp = new Date().toISOString().replace(/[:.]/g, "-").slice(0, 13);
    const json = generateInsightsJson({
      meeting: computed,
      detail,
      exportedAt: new Date().toISOString(),
    });
    downloadJson(`insights-${shortId(detail.meeting.meeting_id)}-${stamp}.json`, json);
  };

  return (
    <div className="space-y-6">
      <div>
        <Link
          href={`/meetings/${id}`}
          className="inline-flex items-center gap-1.5 text-sm font-medium text-muted hover:text-ink"
        >
          <Activity aria-hidden="true" className="size-4" />
          Back to meeting
        </Link>
      </div>

      <PageHeader
        eyebrow={`Analytics · ${shortId(detail.meeting.meeting_id)}`}
        title={meetingName(detail.meeting.filename, detail.meeting.title)}
        description={`${detail.meeting.filename} · uploaded ${formatDateTime(detail.meeting.created_at)}`}
        actions={
          <div className="flex items-center gap-2">
            <button
              onClick={() => setPrintable((p) => !p)}
              className="inline-flex items-center gap-1.5 rounded border border-line bg-surface px-3 py-2 text-sm font-medium text-ink hover:bg-surface-muted"
            >
              <Printer aria-hidden="true" className="size-4 mr-1.5" />
              Printable MoM
            </button>
            <button onClick={downloadMoM} className="text-sm font-medium text-muted hover:text-ink">
              Download MoM Markdown
            </button>
            <button onClick={downloadInsights} className="text-sm font-medium text-muted hover:text-ink">
              Download Insights JSON
            </button>
          </div>
        }
      />

      {printable && (
        <Card className="border-navy">
          <CardBody className="p-0">
            <PrintableMoMView meeting={computed} detail={detail} />
          </CardBody>
        </Card>
      )}

      {/* KPI row */}
      <div className="grid gap-4 sm:grid-cols-3 lg:grid-cols-6">
        <StatCard
          label="Duration"
          value={formatDuration(durationSeconds)}
          hint={formatDuration(totalSpeakingTimeSeconds) + " attributed"}
          icon={<Clock3 className="size-5" />}
        />
        <StatCard
          label="Word count"
          value={wordCount}
          hint={segmentCount + " transcript segments"}
          icon={<FileText className="size-5" />}
        />
        <StatCard
          label="Detected speakers"
          value={speakerCount}
          hint={
            unattributedSegmentCount > 0
              ? `${unattributedSegmentCount} segment${unattributedSegmentCount === 1 ? "" : "s"} unattributed`
              : "all segments attributed"
          }
          icon={<Users className="size-5" />}
        />
        <StatCard
          label="Sentiment analysed"
          value={sentiment.analysedSegments === 0 ? "—" : sentiment.analysedSegments}
          hint={sentiment.modelVersion ? `model ${sentiment.modelVersion}` : "no sentiment model"}
          icon={<Activity className="size-5" />}
        />
        <StatCard
          label="Decisions"
          value={decisions.length}
          hint={summary ? summary.method : "none generated"}
          icon={<Activity className="size-5" />}
        />
        <StatCard
          label="Action items"
          value={actionItems.length}
          hint={unresolvedIssues.length + " unresolved issues"}
          icon={<Activity className="size-5" />}
        />
      </div>

      <div className="grid gap-6 xl:grid-cols-2">
        {/* Talk-time distribution */}
        <Card>
          <CardHeader
            title="Speaker talk-time"
            description="Share of total attributed speaking time."
            action={<Badge>{speakers.length}</Badge>}
          />
          <CardBody className="p-0">
            <SpeakerTalkTimeChart
              speakers={speakers}
              totalSeconds={totalSpeakingTimeSeconds}
            />
          </CardBody>
        </Card>

        {/* Speaking turns */}
        <Card>
          <CardHeader
            title="Speaking turns"
            description="Turns per speaker and average turn length."
            action={<Badge>{speakers.length}</Badge>}
          />
          <CardBody className="p-0">
            <SpeakingTurnsChart speakers={speakers} />
          </CardBody>
        </Card>
      </div>

      <div className="grid gap-6 xl:grid-cols-2">
        {/* Sentiment distribution */}
        <Card>
          <CardHeader
            title="Sentiment distribution"
            description="Analysed segments by sentiment label."
            action={
              sentiment.modelVersion ? (
                <Badge tone="neutral">{sentiment.modelVersion}</Badge>
              ) : null
            }
          />
          <CardBody className="p-0">
            <SentimentDistributionChart meeting={computed} />
          </CardBody>
        </Card>

        {/* Sentiment timeline */}
        <Card>
          <CardHeader
            title="Sentiment timeline"
            description="Chronological sentiment across the meeting."
          />
          <CardBody className="p-0">
            <SentimentTimelineChart meeting={computed} />
          </CardBody>
        </Card>
      </div>

      {/* Intelligence cards */}
      <Card>
        <CardHeader
          title="Intelligence"
          description="Executive summary, discussion points, decisions, questions and open issues."
        />
        <CardBody className="p-0">
          <IntelligenceCards meeting={computed} transcript={detail.transcript} />
        </CardBody>
      </Card>

      {/* Action board */}
      <ActionBoard meeting={computed} onExportMarkdown={downloadMoM} />

      {/* Processing and model metrics */}
      <Card>
        <CardHeader
          title="Processing and model metrics"
          description="Measured by the pipeline — nothing inferred."
        />
        <CardBody>
          {Object.keys(stageTimings).length === 0 ? (
            <EmptyState title="No processing metrics" description="Metrics appear once processing finishes." />
          ) : (
            <div className="grid gap-4 sm:grid-cols-3">
              <div className="border border-line rounded-xl p-3">
                <p className="text-xs font-semibold tracking-wide text-muted uppercase">Processing time</p>
                <p className="mt-1 text-2xl font-semibold tabular-nums text-ink">
                  {processingSeconds.toFixed(2)} s
                </p>
              </div>
              {Object.entries(stageTimings).map(([stage, seconds]) => (
                <div key={stage} className="border border-line rounded-xl p-3">
                  <p className="text-xs font-semibold tracking-wide text-muted uppercase">
                    {stage.replaceAll("_", " ")}
                  </p>
                  <p className="mt-1 text-sm tabular-nums text-ink">
                    {seconds < 0.1 ? "<0.1" : seconds.toFixed(2)} s
                  </p>
                </div>
              ))}
              <div className="border border-line rounded-xl p-3">
                <p className="text-xs font-semibold tracking-wide text-muted uppercase">Sentiment model</p>
                <p className="mt-1 text-sm text-ink">
                  {sentiment.modelVersion || "—"}
                </p>
                <p className="mt-0.5 text-xs text-muted">
                  {sentiment.timeline.length} analysed segments
                </p>
              </div>
            </div>
          )}
        </CardBody>
      </Card>
    </div>
  );
}
