"use client";

import {
  ArrowLeft,
  CalendarDays,
  Clock3,
  FileAudio,
  ListChecks,
  MessageSquare,
  Mic,
  Trash2,
  Users,
} from "lucide-react";
import Link from "next/link";
import { useParams, useRouter } from "next/navigation";
import { useEffect, useRef, useState } from "react";

import { AudioPlayer, type AudioPlayerHandle } from "@/components/meetings/AudioPlayer";
import { TranscriptPanel } from "@/components/meetings/TranscriptPanel";
import { Alert } from "@/components/ui/Alert";
import { Avatar } from "@/components/ui/Avatar";
import { Badge, type BadgeTone } from "@/components/ui/Badge";
import { Button, ButtonLink } from "@/components/ui/Button";
import { Card, CardBody, CardHeader } from "@/components/ui/Card";
import { EmptyState } from "@/components/ui/EmptyState";
import { ErrorState } from "@/components/ui/ErrorState";
import { PageHeader } from "@/components/ui/PageHeader";
import { ProcessingTimeline } from "@/components/ui/ProcessingTimeline";
import { ProgressBar } from "@/components/ui/ProgressBar";
import { Skeleton } from "@/components/ui/Skeleton";
import { StatusBadge } from "@/components/ui/StatusBadge";
import {
  Table,
  TableBody,
  TableHead,
  TableRow,
  Td,
  Th,
} from "@/components/ui/Table";
import { meetingsApi } from "@/lib/api/endpoints";
import { ApiError } from "@/lib/api/client";
import { errorHint, errorMessage } from "@/lib/errors";
import {
  formatDateTime,
  formatDuration,
  formatTimestamp,
  meetingName,
  shortId,
  stageLabel,
} from "@/lib/format";
import { useApiResource } from "@/lib/hooks/useApiResource";
import { useMeetingAudio } from "@/lib/hooks/useMeetingAudio";
import type {
  ActionItem,
  MeetingStatusResponse,
  SentimentPoint,
} from "@/types/api";

const SENTIMENT_TONE: Record<string, BadgeTone> = {
  positive: "success",
  neutral: "neutral",
  negative: "danger",
};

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

function SentimentChip({ sentiment }: { sentiment: string | null }) {
  if (!sentiment) return <span className="text-xs text-faint">—</span>;
  return (
    <Badge tone={SENTIMENT_TONE[sentiment] ?? "neutral"}>{sentiment}</Badge>
  );
}

/** Turn a pipeline speaker id such as ``speaker_1`` into a readable name. */
function humanizeSpeakerId(speakerId: string): string {
  const match = /^speaker[_-]?(\d+)$/i.exec(speakerId);
  return match ? `Speaker ${Number(match[1])}` : speakerId;
}

function SentimentRow({
  point,
  speakers,
}: {
  point: SentimentPoint;
  speakers: readonly { speaker_id: string; speaker_name: string | null }[];
}) {
  const speakerName = point.speaker_id
    ? (speakers.find((speaker) => speaker.speaker_id === point.speaker_id)?.speaker_name ??
      humanizeSpeakerId(point.speaker_id))
    : "Unknown speaker";
  return (
    <li className="flex items-center justify-between gap-3 py-2 text-sm">
      <span className="flex min-w-0 items-center gap-2">
        <span className="font-mono text-xs text-faint">
          {formatTimestamp(point.start_ms / 1000)}
        </span>
        <span className="truncate text-muted">{speakerName}</span>
      </span>
      <span className="flex items-center gap-2">
        <SentimentChip sentiment={point.sentiment} />
        <span className="w-10 text-right text-xs text-faint tabular-nums">
          {point.confidence !== null ? `${Math.round(point.confidence * 100)}%` : "—"}
        </span>
      </span>
    </li>
  );
}

export default function MeetingDetailPage() {
  const params = useParams<{ id: string }>();
  const id = params.id;
  const router = useRouter();
  const { data, error, loading, reload } = useApiResource(
    (signal) => meetingsApi.detail(id, signal),
    id,
  );

  const [liveStatus, setLiveStatus] = useState<MeetingStatusResponse | null>(null);
  const [confirmingDelete, setConfirmingDelete] = useState(false);
  const [deleting, setDeleting] = useState(false);
  const [deleteError, setDeleteError] = useState<string | null>(null);
  const playerRef = useRef<AudioPlayerHandle>(null);
  const [currentTime, setCurrentTime] = useState(0);

  const meeting = data?.meeting ?? null;
  const audio = useMeetingAudio(meeting?.meeting_id ?? "");
  const active = meeting
    ? ["pending", "queued", "processing"].includes(meeting.status)
    : false;

  // While the pipeline runs, poll the lightweight status endpoint and reload
  // the full document when it finishes.
  useEffect(() => {
    if (!meeting || !active) return;
    let cancelled = false;
    let timer: ReturnType<typeof setInterval> | undefined;

    const poll = async () => {
      try {
        const status = await meetingsApi.status(id);
        if (cancelled) return;
        setLiveStatus(status);
        if (status.status === "completed" || status.status === "failed") {
          reload();
        }
      } catch {
        // A transient polling failure is not worth replacing the page with an
        // error; the next tick retries.
      }
    };

    void poll();
    timer = setInterval(poll, 4000);
    return () => {
      cancelled = true;
      if (timer) clearInterval(timer);
    };
  }, [id, meeting, active, reload]);

  const speakers = data?.speakers ?? [];
  const transcript = data?.transcript ?? [];

  useEffect(() => {
    setCurrentTime(0);
  }, [id]);

  async function removeMeeting() {
    setDeleting(true);
    setDeleteError(null);
    try {
      await meetingsApi.remove(id);
      router.push("/meetings");
    } catch (cause) {
      setDeleteError(
        cause instanceof ApiError && cause.status === 409
          ? "This meeting is still being processed and cannot be deleted yet."
          : errorMessage(cause),
      );
      setDeleting(false);
    }
  }

  if (error) {
    const notFound = error instanceof ApiError && error.status === 404;
    return (
      <div className="space-y-6">
        <Link
          href="/meetings"
          className="inline-flex items-center gap-1.5 text-sm font-medium text-muted hover:text-ink"
        >
          <ArrowLeft aria-hidden="true" className="size-4" />
          All meetings
        </Link>
        <ErrorState
          title={notFound ? "Meeting not found" : "Could not load this meeting"}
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

  if (loading && !meeting) {
    return (
      <div className="space-y-6" aria-busy="true" aria-label="Loading meeting">
        <Skeleton className="h-4 w-28" />
        <Skeleton className="h-9 w-2/3 max-w-xl" />
        <div className="grid gap-6 xl:grid-cols-3">
          <Skeleton className="h-36 w-full xl:col-span-2" />
          <Skeleton className="h-36 w-full" />
        </div>
        <Skeleton className="h-64 w-full" />
      </div>
    );
  }

  if (!meeting || !data) return null;

  const progress = liveStatus?.progress ?? meeting.progress;
  const stage = liveStatus?.stage ?? meeting.stage;
  const status = liveStatus?.status ?? meeting.status;
  const duration = data.overview?.duration_seconds ?? meeting.duration_seconds;
  const overview = data.overview;

  return (
    <div className="space-y-6">
      <div>
        <Link
          href="/meetings"
          className="inline-flex items-center gap-1.5 text-sm font-medium text-muted hover:text-ink"
        >
          <ArrowLeft aria-hidden="true" className="size-4" />
          All meetings
        </Link>
      </div>

      <PageHeader
        eyebrow={`Meeting ${shortId(meeting.meeting_id)}`}
        title={meetingName(meeting.filename, meeting.title)}
        description={`${meeting.filename} · uploaded ${formatDateTime(meeting.created_at)}`}
        actions={
          <>
            <StatusBadge status={status} />
            <ButtonLink href="/upload" variant="secondary" size="sm">
              Upload another
            </ButtonLink>
            <Button
              variant="danger"
              size="sm"
              onClick={() => setConfirmingDelete(true)}
              disabled={confirmingDelete || deleting}
            >
              <Trash2 aria-hidden="true" className="size-3.5" />
              Delete
            </Button>
          </>
        }
      />

      {meeting.description ? (
        <p className="-mt-2 max-w-3xl text-sm leading-relaxed text-muted">
          {meeting.description}
        </p>
      ) : null}

      {confirmingDelete ? (
        <Card className="border-red-200 bg-bad-soft p-4">
          <div className="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
            <div>
              <p className="text-sm font-semibold text-bad">Delete this meeting permanently?</p>
              <p className="mt-0.5 text-xs text-red-800">
                The recording, transcript, analysis and minutes will be removed. This cannot
                be undone.
              </p>
              {deleteError ? <p className="mt-1 text-xs font-medium text-bad">{deleteError}</p> : null}
            </div>
            <div className="flex gap-2">
              <Button
                variant="secondary"
                size="sm"
                onClick={() => {
                  setConfirmingDelete(false);
                  setDeleteError(null);
                }}
                disabled={deleting}
              >
                Cancel
              </Button>
              <Button variant="danger" size="sm" onClick={removeMeeting} loading={deleting}>
                Delete permanently
              </Button>
            </div>
          </div>
        </Card>
      ) : null}

      {status === "failed" ? (
        <Alert tone="error" title="Processing failed">
          <p>{meeting.error ?? "The pipeline stopped before the meeting was analysed."}</p>
          <p className="mt-1 text-xs">
            {meeting.attempts} attempt{meeting.attempts === 1 ? "" : "s"} made. Upload the
            recording again to retry with a fresh meeting.
          </p>
          <ProcessingTimeline className="mt-3" status={status} stage={stage} />
          <div className="mt-3">
            <ButtonLink href="/upload" variant="secondary" size="sm">
              Upload again
            </ButtonLink>
          </div>
        </Alert>
      ) : null}

      {active ? (
        <Card>
          <CardBody className="space-y-3">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div>
                <p className="text-sm font-semibold text-ink">{stageLabel(stage)}</p>
                <p className="text-xs text-muted">
                  This page refreshes automatically. Attempt {meeting.attempts || 1}.
                </p>
              </div>
              <Badge tone="accent">{progress}% complete</Badge>
            </div>
            <ProgressBar value={progress} label="Processing progress" showValue />
            <ProcessingTimeline status={status} stage={stage} />
          </CardBody>
        </Card>
      ) : null}

      <Card>
        <CardHeader
          title="Recording"
          description={`${meeting.filename} · original upload`}
          action={audio.url ? <Badge tone="neutral">Audio ready</Badge> : undefined}
        />
        <CardBody>
          {audio.loading ? (
            <div className="space-y-3" aria-busy="true" aria-label="Loading recording">
              <Skeleton className="h-10 w-10 rounded-full" />
              <Skeleton className="h-2 w-full" />
            </div>
          ) : audio.error ? (
            <Alert tone="error" title="Recording unavailable">
              <p>{errorMessage(audio.error)}</p>
              {errorHint(audio.error) ? (
                <p className="mt-1 font-mono text-xs">{errorHint(audio.error)}</p>
              ) : null}
              <p className="mt-1 text-xs">
                The transcript and meeting insights are still available below.
              </p>
              <div className="mt-3">
                <Button variant="secondary" size="sm" onClick={audio.reload}>
                  Try again
                </Button>
              </div>
            </Alert>
          ) : audio.url ? (
            <AudioPlayer
              ref={playerRef}
              src={audio.url}
              title={meetingName(meeting.filename, meeting.title)}
              onTimeUpdate={(time) => setCurrentTime(time)}
            />
          ) : null}
        </CardBody>
      </Card>

      <TranscriptPanel
        segments={transcript}
        speakers={speakers}
        currentTime={currentTime}
        onSeek={
          audio.url
            ? (seconds) => playerRef.current?.seekTo(seconds, { play: true })
            : undefined
        }
      />

      <div className="grid gap-6 xl:grid-cols-[minmax(0,2fr)_minmax(0,1fr)]">
        <Card>
          <CardHeader
            title="Executive summary"
            description="Generated from the meeting transcript; every sentence traces back to a segment."
            action={
              data.summary ? (
                <Badge tone="neutral">{data.summary.method}</Badge>
              ) : null
            }
          />
          {data.summary ? (
            <CardBody>
              <p className="text-sm leading-6 whitespace-pre-line text-ink">
                {data.summary.text}
              </p>
            </CardBody>
          ) : (
            <SectionEmpty message="The summary appears when processing reaches the minutes stage." />
          )}
        </Card>

        <Card>
          <CardHeader title="Meeting overview" />
          <CardBody>
            <dl className="grid grid-cols-2 gap-x-4 gap-y-3 text-sm">
              <div>
                <dt className="text-xs text-muted">Duration</dt>
                <dd className="mt-0.5 font-medium text-ink">{formatDuration(duration)}</dd>
              </div>
              <div>
                <dt className="text-xs text-muted">Participants</dt>
                <dd className="mt-0.5 font-medium text-ink">
                  {overview?.participant_count ?? speakers.length}
                </dd>
              </div>
              <div>
                <dt className="text-xs text-muted">Transcript segments</dt>
                <dd className="mt-0.5 font-medium text-ink">
                  {overview?.segment_count ?? transcript.length}
                </dd>
              </div>
              <div>
                <dt className="text-xs text-muted">Decisions</dt>
                <dd className="mt-0.5 font-medium text-ink">
                  {overview?.decision_count ?? data.decisions.length}
                </dd>
              </div>
              <div>
                <dt className="text-xs text-muted">Action items</dt>
                <dd className="mt-0.5 font-medium text-ink">
                  {overview?.action_item_count ?? data.action_items.length}
                </dd>
              </div>
              <div>
                <dt className="text-xs text-muted">Open issues</dt>
                <dd className="mt-0.5 font-medium text-ink">
                  {overview?.unresolved_issue_count ?? data.unresolved_issues.length}
                </dd>
              </div>
            </dl>
            {overview?.sentiment ? (
              <div className="mt-4 border-t border-line pt-3">
                <p className="text-xs text-muted">Sentiment across the meeting</p>
                <div className="mt-2 flex flex-wrap gap-1.5">
                  <Badge tone="success">{overview.sentiment.positive} positive</Badge>
                  <Badge tone="neutral">{overview.sentiment.neutral} neutral</Badge>
                  <Badge tone="danger">{overview.sentiment.negative} negative</Badge>
                </div>
              </div>
            ) : null}
          </CardBody>
        </Card>
      </div>

      <div className="grid gap-6 xl:grid-cols-2">
        <Card>
          <CardHeader
            title="Decisions"
            description="Only confirmed decisions from the meeting."
            action={<Badge tone="accent">{data.decisions.length}</Badge>}
          />
          {data.decisions.length === 0 ? (
            <SectionEmpty message="No confirmed decisions were detected." />
          ) : (
            <ul className="divide-y divide-line">
              {data.decisions.map((decision, index) => (
                <li key={`${decision.source_segment_ids.join("-")}-${index}`} className="px-5 py-3.5">
                  <p className="text-sm leading-relaxed text-ink">{decision.decision}</p>
                  <div className="mt-1 flex flex-wrap items-center gap-2 text-xs text-muted">
                    <span>{decision.speaker ?? "Unknown speaker"}</span>
                    <SegmentRefs ids={decision.source_segment_ids} />
                  </div>
                </li>
              ))}
            </ul>
          )}
        </Card>

        <Card>
          <CardHeader
            title="Speakers"
            description="Speaking time from diarization and alignment."
            action={<Badge tone="neutral">{speakers.length}</Badge>}
          />
          {speakers.length === 0 ? (
            <SectionEmpty message="No speaker attribution is available for this meeting." />
          ) : (
            <CardBody className="space-y-4">
              {speakers.map((speaker) => (
                <div key={speaker.speaker_id}>
                  <div className="flex items-center justify-between gap-3">
                    <span className="flex min-w-0 items-center gap-2">
                      <Avatar name={speaker.speaker_name ?? speaker.speaker_id} size="sm" />
                      <span className="truncate text-sm font-medium text-ink">
                        {speaker.speaker_name ?? speaker.speaker_id}
                      </span>
                    </span>
                    <span className="text-xs text-muted tabular-nums">
                      {formatDuration(speaker.speaking_time_s)} · {speaker.share_percent}%
                    </span>
                  </div>
                  <div className="mt-2">
                    <ProgressBar
                      value={speaker.share_percent}
                      label={`${speaker.speaker_name ?? speaker.speaker_id} share of speaking time`}
                      size="sm"
                    />
                  </div>
                </div>
              ))}
            </CardBody>
          )}
        </Card>
      </div>

      <Card>
        <CardHeader
          title="Action items"
          description="Commitments with the owner, deadline and source segment."
          action={<Badge tone="accent">{data.action_items.length}</Badge>}
        />
        {data.action_items.length === 0 ? (
          <SectionEmpty message="No action items were captured in this meeting." />
        ) : (
          <Table caption="Action items with owner, deadline, confidence and status">
            <TableHead>
              <TableRow>
                <Th>Task</Th>
                <Th>Owner</Th>
                <Th>Deadline</Th>
                <Th>Confidence</Th>
                <Th>Status</Th>
              </TableRow>
            </TableHead>
            <TableBody>
              {data.action_items.map((item: ActionItem, index) => (
                <TableRow key={`${item.source_segment_ids.join("-")}-${index}`}>
                  <Td className="max-w-[26rem] whitespace-normal">
                    <p className="text-sm text-ink">{item.task}</p>
                    <SegmentRefs ids={item.source_segment_ids} />
                  </Td>
                  <Td className="text-muted">{item.owner ?? "Unassigned"}</Td>
                  <Td className="text-muted">{item.deadline ?? "No deadline"}</Td>
                  <Td className="text-muted tabular-nums">
                    {item.confidence !== null ? `${Math.round(item.confidence * 100)}%` : "—"}
                  </Td>
                  <Td>
                    <Badge tone="warning">{item.status}</Badge>
                  </Td>
                </TableRow>
              ))}
            </TableBody>
          </Table>
        )}
      </Card>

      <div className="grid gap-6 xl:grid-cols-2">
        <Card>
          <CardHeader
            title="Questions and blockers"
            description={`${data.questions.length} raised · ${data.unresolved_issues.length} still unresolved`}
          />
          {data.questions.length === 0 ? (
            <SectionEmpty message="No questions or blockers were raised." />
          ) : (
            <ul className="divide-y divide-line">
              {data.questions.map((item, index) => (
                <li key={`${item.source_segment_ids.join("-")}-${index}`} className="px-5 py-3">
                  <div className="flex items-start justify-between gap-3">
                    <p className="text-sm leading-relaxed text-ink">{item.text}</p>
                    <Badge tone={item.kind === "blocker" ? "warning" : "info"}>
                      {item.kind}
                    </Badge>
                  </div>
                  <p className="mt-1 text-xs text-muted">{item.speaker ?? "Unknown speaker"}</p>
                </li>
              ))}
            </ul>
          )}
          {data.unresolved_issues.length > 0 ? (
            <div className="border-t border-line px-5 py-3">
              <p className="text-xs font-semibold tracking-wide text-muted uppercase">
                Unresolved
              </p>
              <ul className="mt-2 space-y-1.5">
                {data.unresolved_issues.map((issue, index) => (
                  <li key={`${issue.source_segment_ids.join("-")}-${index}`} className="text-sm text-ink">
                    {issue.issue}
                  </li>
                ))}
              </ul>
            </div>
          ) : null}
        </Card>

        <Card>
          <CardHeader
            title="Follow-up recommendations"
            description="Suggestions only — not commitments made in the meeting."
            action={<Badge tone="neutral">{data.follow_up_recommendations.length}</Badge>}
          />
          {data.follow_up_recommendations.length === 0 ? (
            <SectionEmpty message="No follow-up suggestions were generated." />
          ) : (
            <ul className="divide-y divide-line">
              {data.follow_up_recommendations.map((item, index) => (
                <li key={`${item.source_segment_ids.join("-")}-${index}`} className="px-5 py-3">
                  <p className="text-sm leading-relaxed text-ink">{item.recommendation}</p>
                  <p className="mt-1 text-xs text-muted">
                    Suggested by {item.speaker ?? "unknown speaker"} · no assigned owner
                  </p>
                </li>
              ))}
            </ul>
          )}
        </Card>
      </div>

      <Card>
        <CardHeader
          title="Sentiment timeline"
          description="Per-segment sentiment from the sentiment model."
          action={
            data.sentiment.model_version ? (
              <Badge tone="neutral">{data.sentiment.model_version}</Badge>
            ) : null
          }
        />
        {data.sentiment.timeline.length === 0 ? (
          <SectionEmpty message="Sentiment analysis is not available for this meeting." />
        ) : (
          <CardBody>
            <div className="mb-3 flex flex-wrap gap-1.5">
              {Object.entries(data.sentiment.counts).map(([sentiment, count]) => (
                <Badge key={sentiment} tone={SENTIMENT_TONE[sentiment] ?? "neutral"}>
                  {count} {sentiment}
                </Badge>
              ))}
            </div>
            <ul className="max-h-72 divide-y divide-line overflow-y-auto scrollbar-thin">
              {data.sentiment.timeline.map((point, index) => (
                <SentimentRow
                  key={`${point.start_ms}-${index}`}
                  point={point}
                  speakers={data.speakers}
                />
              ))}
            </ul>
          </CardBody>
        )}
      </Card>

      <div className="grid gap-6 xl:grid-cols-2">
        <Card>
          <CardHeader title="Processing metrics" description="Measured by the pipeline." />
          <CardBody>
            {Object.keys(data.metrics.stage_timings_s).length === 0 ? (
              <p className="text-sm text-muted">Metrics appear once processing finishes.</p>
            ) : (
              <dl className="space-y-2.5">
                {Object.entries(data.metrics.stage_timings_s).map(([stageName, seconds]) => (
                  <div
                    key={stageName}
                    className="flex items-center justify-between gap-3 text-sm"
                  >
                    <dt className="text-muted">{stageLabel(stageName)}</dt>
                    <dd className="font-mono text-xs text-ink tabular-nums">
                      {seconds < 0.1 ? "<0.1" : seconds.toFixed(2)} s
                    </dd>
                  </div>
                ))}
              </dl>
            )}
          </CardBody>
        </Card>

        <Card>
          <CardHeader title="Warnings" description="Non-fatal issues from this run." />
          {data.metrics.warnings.length === 0 ? (
            <SectionEmpty message="No warnings for this meeting." />
          ) : (
            <ul className="divide-y divide-line">
              {data.metrics.warnings.map((warning, index) => (
                <li key={index} className="px-5 py-3 text-sm leading-relaxed text-muted">
                  {warning}
                </li>
              ))}
            </ul>
          )}
        </Card>
      </div>

      <div className="grid gap-4 rounded-xl border border-line bg-surface px-5 py-4 text-xs text-muted sm:grid-cols-4">
        <p className="flex items-center gap-2">
          <FileAudio aria-hidden="true" className="size-4 text-faint" />
          {meeting.filename}
        </p>
        <p className="flex items-center gap-2">
          <Clock3 aria-hidden="true" className="size-4 text-faint" />
          {formatDuration(duration)}
        </p>
        <p className="flex items-center gap-2">
          <Users aria-hidden="true" className="size-4 text-faint" />
          {overview?.participant_count ?? speakers.length} participants
        </p>
        <p className="flex items-center gap-2">
          <CalendarDays aria-hidden="true" className="size-4 text-faint" />
          {formatDateTime(meeting.created_at)}
        </p>
      </div>

      <div className="flex flex-wrap items-center gap-4 text-xs text-faint">
        <span className="flex items-center gap-1.5">
          <Mic aria-hidden="true" className="size-3.5" />
          {data.metrics.transcription ? "Speech recognition recorded" : "Speech recognition pending"}
        </span>
        <span className="flex items-center gap-1.5">
          <MessageSquare aria-hidden="true" className="size-3.5" />
          {data.questions.length} questions
        </span>
        <span className="flex items-center gap-1.5">
          <ListChecks aria-hidden="true" className="size-3.5" />
          {data.action_items.length} action items
        </span>
        <Link href="/meetings" className="ml-auto font-semibold text-accent hover:text-accent-hover">
          Back to meetings
        </Link>
      </div>
    </div>
  );
}
