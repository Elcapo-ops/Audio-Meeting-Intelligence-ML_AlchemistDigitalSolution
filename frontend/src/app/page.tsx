"use client";

import {
  ArrowRight,
  AudioLines,
  CheckCircle2,
  Clock3,
  ListChecks,
  UploadCloud,
} from "lucide-react";
import Link from "next/link";
import type { ReactNode } from "react";

import { BarChart } from "@/components/ui/BarChart";
import { ButtonLink } from "@/components/ui/Button";
import { Card, CardBody, CardHeader } from "@/components/ui/Card";
import { EmptyState } from "@/components/ui/EmptyState";
import { ErrorState } from "@/components/ui/ErrorState";
import { PageHeader } from "@/components/ui/PageHeader";
import { Skeleton, StatsSkeleton, TableSkeleton } from "@/components/ui/Skeleton";
import { StatCard } from "@/components/ui/StatCard";
import { StatusBadge } from "@/components/ui/StatusBadge";
import { Table, TableBody, TableHead, TableRow, Td, Th } from "@/components/ui/Table";
import { errorHint, errorMessage } from "@/lib/errors";
import { meetingName, formatDate, formatDuration } from "@/lib/format";
import { useApiResource } from "@/lib/hooks/useApiResource";
import { meetingsApi } from "@/lib/api/endpoints";
import type { MeetingStatus } from "@/types/api";

const STATUS_ORDER: MeetingStatus[] = ["completed", "processing", "queued", "pending", "failed"];

function SummaryRow({ label, value }: { label: string; value: ReactNode }) {
  return (
    <div className="flex items-center justify-between gap-3 border-b border-line py-2.5 text-sm last:border-0">
      <dt className="text-muted">{label}</dt>
      <dd className="font-medium text-ink tabular-nums">{value}</dd>
    </div>
  );
}

export default function DashboardPage() {
  const { data, error, loading, reload } = useApiResource(
    (signal) => meetingsApi.list({ limit: 100, signal }),
    "dashboard",
  );

  const meetings = data?.items ?? [];
  const total = data?.total ?? 0;
  const completed = meetings.filter((item) => item.status === "completed").length;
  const inProgress = meetings.filter((item) =>
    ["pending", "queued", "processing"].includes(item.status),
  ).length;
  const failed = meetings.filter((item) => item.status === "failed").length;
  const actionItems = meetings.reduce((sum, item) => sum + item.action_item_count, 0);
  const decisions = meetings.reduce((sum, item) => sum + item.decision_count, 0);
  const totalSeconds = meetings.reduce((sum, item) => sum + (item.duration_seconds ?? 0), 0);
  const completionRate = total > 0 ? Math.round((completed / total) * 100) : 0;
  const recent = meetings.slice(0, 6);

  const statusData = STATUS_ORDER.map((status) => ({
    label: status.charAt(0).toUpperCase() + status.slice(1),
    value: meetings.filter((item) => item.status === status).length,
    tone:
      status === "completed"
        ? ("success" as const)
        : status === "failed"
          ? ("danger" as const)
          : status === "processing"
            ? ("accent" as const)
            : ("navy" as const),
  }));

  return (
    <div className="space-y-6">
      <PageHeader
        eyebrow="Overview"
        title="Meeting intelligence"
        description="Everything recorded, transcribed and decided in your workspace — with the processing pipeline and open action items in one view."
        actions={
          <>
            <ButtonLink href="/meetings" variant="secondary" size="sm">
              View all meetings
            </ButtonLink>
            <ButtonLink href="/upload" size="sm">
              <UploadCloud aria-hidden="true" className="size-4" />
              Upload recording
            </ButtonLink>
          </>
        }
      />

      {error ? (
        <ErrorState
          title="Could not load the workspace"
          message={errorMessage(error)}
          hint={errorHint(error)}
          onRetry={reload}
        />
      ) : loading ? (
        <div className="space-y-6" aria-busy="true" aria-label="Loading overview">
          <StatsSkeleton />
          <div className="grid gap-6 xl:grid-cols-[minmax(0,2fr)_minmax(0,1fr)]">
            <Card>
              <CardHeader title="Recent meetings" description="Loading…" />
              <Table caption="Recent meetings">
                <TableHead>
                  <TableRow>
                    {Array.from({ length: 5 }).map((_, index) => (
                      <Th key={index}>
                        <Skeleton className="h-2.5 w-16" />
                      </Th>
                    ))}
                  </TableRow>
                </TableHead>
                <TableBody>
                  <TableSkeleton rows={5} columns={5} />
                </TableBody>
              </Table>
            </Card>
            <Card>
              <CardHeader title="Processing status" />
              <CardBody className="space-y-4">
                {Array.from({ length: 4 }).map((_, index) => (
                  <Skeleton key={index} className="h-8 w-full" />
                ))}
              </CardBody>
            </Card>
          </div>
        </div>
      ) : meetings.length === 0 ? (
        <Card className="p-6">
          <EmptyState
            icon={<AudioLines aria-hidden="true" className="size-5" />}
            title="No meetings analysed yet"
            description="Upload an MP3, WAV or M4A recording. The pipeline will produce a transcript, speaker attribution, sentiment, decisions, action items and minutes of meeting."
            action={
              <>
                <ButtonLink href="/upload">
                  <UploadCloud aria-hidden="true" className="size-4" />
                  Upload your first recording
                </ButtonLink>
                <ButtonLink href="/settings" variant="secondary">
                  Configure API
                </ButtonLink>
              </>
            }
          />
        </Card>
      ) : (
        <>
          <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-4">
            <StatCard
              label="Total meetings"
              value={total}
              hint={`${meetings.length} loaded in this view`}
              icon={<AudioLines aria-hidden="true" className="size-4" />}
              tone="navy"
            />
            <StatCard
              label="Completed"
              value={completed}
              hint={`${completionRate}% completion rate`}
              icon={<CheckCircle2 aria-hidden="true" className="size-4" />}
              tone="success"
            />
            <StatCard
              label="In progress"
              value={inProgress}
              hint="Queued, pending or processing"
              icon={<Clock3 aria-hidden="true" className="size-4" />}
              tone="accent"
            />
            <StatCard
              label="Open action items"
              value={actionItems}
              hint={`${decisions} confirmed decisions captured`}
              icon={<ListChecks aria-hidden="true" className="size-4" />}
              tone="warning"
            />
          </div>

          <div className="grid gap-6 xl:grid-cols-[minmax(0,2fr)_minmax(0,1fr)]">
            <Card>
              <CardHeader
                title="Recent meetings"
                description="Newest recordings first, with pipeline status and extracted outcomes."
                action={
                  <Link
                    href="/meetings"
                    className="inline-flex items-center gap-1 text-xs font-semibold text-accent hover:text-accent-hover"
                  >
                    View all
                    <ArrowRight aria-hidden="true" className="size-3.5" />
                  </Link>
                }
              />
              <Table caption="Recent meetings with status, duration and extracted outcomes">
                <TableHead>
                  <TableRow>
                    <Th>Meeting</Th>
                    <Th>Status</Th>
                    <Th>Duration</Th>
                    <Th align="right">Actions</Th>
                    <Th>Created</Th>
                  </TableRow>
                </TableHead>
                <TableBody>
                  {recent.map((meeting) => (
                    <TableRow key={meeting.meeting_id}>
                      <Td className="max-w-[22rem]">
                        <Link
                          href={`/meetings/${meeting.meeting_id}`}
                          className="block truncate font-medium text-ink hover:text-accent"
                        >
                          {meetingName(meeting.filename, meeting.title)}
                        </Link>
                        <span className="block truncate text-xs text-faint">
                          {meeting.filename}
                        </span>
                      </Td>
                      <Td>
                        <StatusBadge status={meeting.status} />
                      </Td>
                      <Td className="text-muted">{formatDuration(meeting.duration_seconds)}</Td>
                      <Td align="right" className="tabular-nums text-ink">
                        {meeting.action_item_count}
                      </Td>
                      <Td className="text-muted">{formatDate(meeting.created_at)}</Td>
                    </TableRow>
                  ))}
                </TableBody>
              </Table>
            </Card>

            <div className="space-y-6">
              <Card>
                <CardHeader
                  title="Processing status"
                  description="Distribution across the workspace."
                />
                <CardBody>
                  <BarChart data={statusData} title="Meetings by processing status" />
                </CardBody>
              </Card>

              <Card>
                <CardHeader title="Workspace summary" description="Across loaded meetings." />
                <CardBody>
                  <dl>
                    <SummaryRow label="Total recorded time" value={formatDuration(totalSeconds)} />
                    <SummaryRow
                      label="Average meeting"
                      value={formatDuration(
                        meetings.length ? totalSeconds / meetings.length : 0,
                      )}
                    />
                    <SummaryRow label="Decisions captured" value={decisions} />
                    <SummaryRow label="Action items" value={actionItems} />
                  </dl>
                  {failed > 0 ? (
                    <p className="mt-4 rounded-lg border border-red-200 bg-bad-soft px-3 py-2 text-xs leading-relaxed text-bad">
                      {failed} meeting{failed === 1 ? "" : "s"} failed processing.{" "}
                      <Link
                        href="/meetings?status=failed"
                        className="font-semibold underline underline-offset-2"
                      >
                        Review failures
                      </Link>
                    </p>
                  ) : null}
                </CardBody>
              </Card>
            </div>
          </div>
        </>
      )}
    </div>
  );
}
