"use client";

import {
  BarChart3,
  CheckCircle2,
  Clock3,
  ListChecks,
  UploadCloud,
} from "lucide-react";
import Link from "next/link";

import { BarChart, type BarDatum } from "@/components/ui/BarChart";
import { ButtonLink } from "@/components/ui/Button";
import { Card, CardBody, CardHeader } from "@/components/ui/Card";
import { EmptyState } from "@/components/ui/EmptyState";
import { ErrorState } from "@/components/ui/ErrorState";
import { PageHeader } from "@/components/ui/PageHeader";
import { Skeleton, StatsSkeleton } from "@/components/ui/Skeleton";
import { StatCard } from "@/components/ui/StatCard";
import { StatusBadge } from "@/components/ui/StatusBadge";
import { Table, TableBody, TableHead, TableRow, Td, Th } from "@/components/ui/Table";
import { meetingsApi } from "@/lib/api/endpoints";
import { errorHint, errorMessage } from "@/lib/errors";
import { formatDate, formatDuration, meetingName } from "@/lib/format";
import { useApiResource } from "@/lib/hooks/useApiResource";
import type { MeetingListItem } from "@/types/api";

const WEEKS = 6;

function startOfWeek(date: Date): Date {
  const copy = new Date(date);
  copy.setHours(0, 0, 0, 0);
  const day = (copy.getDay() + 6) % 7; // Monday = 0
  copy.setDate(copy.getDate() - day);
  return copy;
}

function weeklySeries(meetings: MeetingListItem[]): BarDatum[] {
  const thisWeek = startOfWeek(new Date());
  return Array.from({ length: WEEKS }, (_, index) => {
    const start = new Date(thisWeek);
    start.setDate(start.getDate() - (WEEKS - 1 - index) * 7);
    const end = new Date(start);
    end.setDate(end.getDate() + 7);
    const count = meetings.filter((meeting) => {
      const created = new Date(meeting.created_at);
      return created >= start && created < end;
    }).length;
    return {
      label: new Intl.DateTimeFormat(undefined, {
        month: "short",
        day: "numeric",
      }).format(start),
      value: count,
    };
  });
}

export default function AnalyticsPage() {
  const { data, error, loading, reload } = useApiResource(
    (signal) => meetingsApi.list({ limit: 100, signal }),
    "analytics",
  );

  const meetings = data?.items ?? [];
  const total = data?.total ?? 0;
  const completed = meetings.filter((item) => item.status === "completed");
  const failed = meetings.filter((item) => item.status === "failed");
  const totalSeconds = meetings.reduce((sum, item) => sum + (item.duration_seconds ?? 0), 0);
  const decisions = meetings.reduce((sum, item) => sum + item.decision_count, 0);
  const actions = meetings.reduce((sum, item) => sum + item.action_item_count, 0);
  const completionRate = total > 0 ? Math.round((completed.length / total) * 100) : 0;

  const statusData: BarDatum[] = [
    { label: "Completed", value: completed.length, tone: "success" },
    {
      label: "Processing",
      value: meetings.filter((item) => item.status === "processing").length,
      tone: "accent",
    },
    {
      label: "Queued",
      value: meetings.filter((item) => ["queued", "pending"].includes(item.status)).length,
      tone: "navy",
    },
    { label: "Failed", value: failed.length, tone: "danger" },
  ];

  const topMeetings = [...meetings]
    .filter((item) => item.status === "completed")
    .sort(
      (a, b) =>
        b.decision_count + b.action_item_count - (a.decision_count + a.action_item_count),
    )
    .slice(0, 5);

  return (
    <div className="space-y-6">
      <PageHeader
        eyebrow="Insights"
        title="Analytics"
        description="Volume, completion and meeting outcomes across the workspace. Figures are derived from the loaded meeting history."
        actions={
          <ButtonLink href="/upload" size="sm">
            <UploadCloud aria-hidden="true" className="size-4" />
            Upload recording
          </ButtonLink>
        }
      />

      {error ? (
        <ErrorState
          title="Could not load analytics"
          message={errorMessage(error)}
          hint={errorHint(error)}
          onRetry={reload}
        />
      ) : loading ? (
        <div className="space-y-6" aria-busy="true" aria-label="Loading analytics">
          <StatsSkeleton />
          <div className="grid gap-6 xl:grid-cols-2">
            {Array.from({ length: 4 }).map((_, index) => (
              <div
                key={index}
                className="rounded-xl border border-line bg-surface p-5 shadow-card"
              >
                <Skeleton className="h-4 w-40" />
                <Skeleton className="mt-6 h-48 w-full" />
              </div>
            ))}
          </div>
        </div>
      ) : meetings.length === 0 ? (
        <Card className="p-6">
          <EmptyState
            icon={<BarChart3 aria-hidden="true" className="size-5" />}
            title="No data to analyse yet"
            description="Analytics appear automatically once meetings are processed. Upload a recording to get started."
            action={
              <ButtonLink href="/upload">
                <UploadCloud aria-hidden="true" className="size-4" />
                Upload recording
              </ButtonLink>
            }
          />
        </Card>
      ) : (
        <>
          <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-4">
            <StatCard
              label="Completion rate"
              value={`${completionRate}%`}
              hint={`${completed.length} of ${total} meetings`}
              icon={<CheckCircle2 aria-hidden="true" className="size-4" />}
              tone="success"
            />
            <StatCard
              label="Recorded time"
              value={formatDuration(totalSeconds)}
              hint={`Across ${meetings.length} loaded meetings`}
              icon={<Clock3 aria-hidden="true" className="size-4" />}
              tone="navy"
            />
            <StatCard
              label="Decisions"
              value={decisions}
              hint="Confirmed in meeting minutes"
              icon={<ListChecks aria-hidden="true" className="size-4" />}
              tone="accent"
            />
            <StatCard
              label="Action items"
              value={actions}
              hint="Owned commitments captured"
              icon={<ListChecks aria-hidden="true" className="size-4" />}
              tone="warning"
            />
          </div>

          <div className="grid gap-6 xl:grid-cols-2">
            <Card>
              <CardHeader
                title="Meetings per week"
                description={`Uploads in the last ${WEEKS} weeks.`}
              />
              <CardBody>
                <BarChart data={weeklySeries(meetings)} title="Meetings uploaded per week" />
              </CardBody>
            </Card>

            <Card>
              <CardHeader
                title="Processing status"
                description="Where the loaded meetings stand."
              />
              <CardBody>
                <BarChart data={statusData} title="Meetings by status" />
              </CardBody>
            </Card>
          </div>

          <div className="grid gap-6 xl:grid-cols-[minmax(0,2fr)_minmax(0,1fr)]">
            <Card>
              <CardHeader
                title="Highest-output meetings"
                description="Completed meetings with the most decisions and action items."
              />
              {topMeetings.length === 0 ? (
                <div className="p-5">
                  <EmptyState
                    title="No completed meetings"
                    description="Outcome analytics appear once a meeting finishes processing."
                  />
                </div>
              ) : (
                <Table caption="Completed meetings ranked by decisions and action items">
                  <TableHead>
                    <TableRow>
                      <Th>Meeting</Th>
                      <Th>Status</Th>
                      <Th align="right">Decisions</Th>
                      <Th align="right">Actions</Th>
                      <Th>Date</Th>
                    </TableRow>
                  </TableHead>
                  <TableBody>
                    {topMeetings.map((meeting) => (
                      <TableRow key={meeting.meeting_id}>
                        <Td className="max-w-[20rem]">
                          <Link
                            href={`/meetings/${meeting.meeting_id}`}
                            className="block truncate font-medium text-ink hover:text-accent"
                          >
                            {meetingName(meeting.filename, meeting.title)}
                          </Link>
                        </Td>
                        <Td>
                          <StatusBadge status={meeting.status} />
                        </Td>
                        <Td align="right" className="tabular-nums text-muted">
                          {meeting.decision_count}
                        </Td>
                        <Td align="right" className="tabular-nums text-muted">
                          {meeting.action_item_count}
                        </Td>
                        <Td className="text-muted">{formatDate(meeting.created_at)}</Td>
                      </TableRow>
                    ))}
                  </TableBody>
                </Table>
              )}
            </Card>

            <Card>
              <CardHeader title="Data scope" description="What these numbers cover." />
              <CardBody className="space-y-3 text-sm leading-relaxed text-muted">
                <p>
                  Metrics come from the {meetings.length} most recent meetings
                  {total > meetings.length ? ` of ${total} total` : ""}. Outcome counts are
                  extracted from each meeting&apos;s minutes of meeting.
                </p>
                <p>
                  Failed meetings are excluded from decision and action totals but included
                  in the completion rate.
                </p>
                {failed.length > 0 ? (
                  <p className="rounded-lg border border-red-200 bg-bad-soft px-3 py-2 text-xs text-bad">
                    {failed.length} failed meeting{failed.length === 1 ? "" : "s"}.{" "}
                    <Link href="/meetings?status=failed" className="font-semibold underline">
                      Review failures
                    </Link>
                  </p>
                ) : null}
              </CardBody>
            </Card>
          </div>
        </>
      )}
    </div>
  );
}
