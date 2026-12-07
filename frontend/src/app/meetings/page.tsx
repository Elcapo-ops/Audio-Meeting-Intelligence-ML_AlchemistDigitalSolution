"use client";

import {
  CalendarSearch,
  ChevronRight,
  Search,
  Trash2,
  UploadCloud,
  X,
} from "lucide-react";
import Link from "next/link";
import { useEffect, useState } from "react";

import { Button, ButtonLink } from "@/components/ui/Button";
import { Card, CardHeader } from "@/components/ui/Card";
import { ConfirmDialog } from "@/components/ui/ConfirmDialog";
import { EmptyState } from "@/components/ui/EmptyState";
import { ErrorState } from "@/components/ui/ErrorState";
import { Input, Select } from "@/components/ui/Field";
import { PageHeader } from "@/components/ui/PageHeader";
import { Pagination } from "@/components/ui/Pagination";
import { TableSkeleton } from "@/components/ui/Skeleton";
import { StatusBadge } from "@/components/ui/StatusBadge";
import { Table, TableBody, TableHead, TableRow, Td, Th } from "@/components/ui/Table";
import { ApiError } from "@/lib/api/client";
import { meetingsApi } from "@/lib/api/endpoints";
import { errorHint, errorMessage } from "@/lib/errors";
import {
  formatDate,
  formatDateTime,
  formatDuration,
  meetingName,
  shortId,
  stageLabel,
} from "@/lib/format";
import {
  useApiResource,
  useDebouncedValue,
} from "@/lib/hooks/useApiResource";
import { useRuntimeSettings } from "@/lib/hooks/useRuntimeSettings";
import { isActiveStatus } from "@/lib/processing";
import type {
  MeetingListItem,
  MeetingSort,
  MeetingStatus,
  SortOrder,
} from "@/types/api";

type StatusFilter = "all" | MeetingStatus;
type SortChoice = "newest" | "oldest" | "name" | "duration" | "status";

const SORTS: Record<SortChoice, { sort: MeetingSort; order: SortOrder; label: string }> = {
  newest: { sort: "created_at", order: "desc", label: "Newest first" },
  oldest: { sort: "created_at", order: "asc", label: "Oldest first" },
  name: { sort: "filename", order: "asc", label: "Name A–Z" },
  duration: { sort: "duration", order: "desc", label: "Longest first" },
  status: { sort: "status", order: "asc", label: "Status" },
};

const STATUS_FILTERS: Array<{ value: StatusFilter; label: string }> = [
  { value: "all", label: "All statuses" },
  { value: "completed", label: "Completed" },
  { value: "processing", label: "Processing" },
  { value: "queued", label: "Queued" },
  { value: "pending", label: "Pending" },
  { value: "failed", label: "Failed" },
];

export default function MeetingsPage() {
  const { pageSize } = useRuntimeSettings();
  const [search, setSearch] = useState("");
  const [statusFilter, setStatusFilter] = useState<StatusFilter>("all");
  const [sortChoice, setSortChoice] = useState<SortChoice>("newest");
  const [offset, setOffset] = useState(0);
  const [deleteTarget, setDeleteTarget] = useState<MeetingListItem | null>(null);
  const [deleting, setDeleting] = useState(false);
  const [deleteError, setDeleteError] = useState<string | null>(null);
  const debouncedSearch = useDebouncedValue(search, 300);

  // Deep links such as /meetings?status=failed work without a Suspense boundary.
  useEffect(() => {
    const fromUrl = new URLSearchParams(window.location.search).get("status");
    if (fromUrl && STATUS_FILTERS.some((item) => item.value === fromUrl)) {
      setStatusFilter(fromUrl as StatusFilter);
    }
  }, []);

  useEffect(() => {
    const params = new URLSearchParams();
    if (statusFilter !== "all") params.set("status", statusFilter);
    const query = params.toString();
    window.history.replaceState(null, "", query ? `/meetings?${query}` : "/meetings");
  }, [statusFilter]);

  useEffect(() => {
    setOffset(0);
  }, [debouncedSearch, statusFilter, sortChoice, pageSize]);

  const { sort, order } = SORTS[sortChoice];
  const resourceKey = JSON.stringify({
    search: debouncedSearch,
    statusFilter,
    sort,
    order,
    limit: pageSize,
    offset,
  });

  const { data, error, loading, reload } = useApiResource(
    (signal) =>
      meetingsApi.list({
        search: debouncedSearch,
        statuses: statusFilter === "all" ? undefined : [statusFilter],
        sort,
        order,
        limit: pageSize,
        offset,
        signal,
      }),
    resourceKey,
  );

  const items = data?.items ?? [];
  const total = data?.total ?? 0;
  const limit = data?.limit ?? pageSize;
  const hasFilters = debouncedSearch.trim().length > 0 || statusFilter !== "all";
  const hasActive = items.some((meeting) => isActiveStatus(meeting.status));

  // Keep processing rows honest without a manual refresh.
  useEffect(() => {
    if (!hasActive) return;
    const timer = setInterval(() => reload(), 5000);
    return () => clearInterval(timer);
  }, [hasActive, reload]);

  function clearFilters() {
    setSearch("");
    setStatusFilter("all");
  }

  function requestDelete(meeting: MeetingListItem) {
    setDeleteError(null);
    setDeleteTarget(meeting);
  }

  async function confirmDelete() {
    if (!deleteTarget) return;
    setDeleting(true);
    setDeleteError(null);
    try {
      await meetingsApi.remove(deleteTarget.meeting_id);
      const nextOffset =
        items.length === 1 && offset > 0 ? Math.max(0, offset - limit) : offset;
      setDeleteTarget(null);
      if (nextOffset !== offset) {
        setOffset(nextOffset);
      } else {
        reload();
      }
    } catch (cause) {
      setDeleteError(
        cause instanceof ApiError && cause.status === 409
          ? "This meeting is still being processed. Wait for it to finish, then delete it."
          : errorMessage(cause),
      );
    } finally {
      setDeleting(false);
    }
  }

  return (
    <div className="space-y-6">
      <PageHeader
        eyebrow="Library"
        title="Meetings"
        description="Search and filter every recording in the workspace. Open a meeting to review its transcript, decisions and action items."
        actions={
          <ButtonLink href="/upload" size="sm">
            <UploadCloud aria-hidden="true" className="size-4" />
            Upload recording
          </ButtonLink>
        }
      />

      <Card>
        <CardHeader
          title="All meetings"
          description={
            loading
              ? "Loading meetings…"
              : `${total} meeting${total === 1 ? " matches" : "s match"} this view`
          }
          action={
            hasActive ? (
              <span className="flex items-center gap-1.5 text-xs text-muted">
                <span className="size-1.5 animate-pulse rounded-full bg-accent" />
                Live updates
              </span>
            ) : undefined
          }
        />

        <div className="flex flex-col gap-3 border-b border-line px-5 py-4 lg:flex-row lg:items-center">
          <div className="relative flex-1">
            <Search
              aria-hidden="true"
              className="pointer-events-none absolute top-1/2 left-3 size-4 -translate-y-1/2 text-faint"
            />
            <label htmlFor="meeting-search" className="sr-only">
              Search meetings by title, filename or ID
            </label>
            <Input
              id="meeting-search"
              type="search"
              value={search}
              onChange={(event) => setSearch(event.target.value)}
              placeholder="Search by title, filename or meeting ID…"
              className="pl-9"
            />
          </div>

          <div className="flex flex-wrap items-center gap-2">
            <label htmlFor="meeting-status" className="sr-only">
              Filter by status
            </label>
            <Select
              id="meeting-status"
              value={statusFilter}
              onChange={(event) => setStatusFilter(event.target.value as StatusFilter)}
              className="w-auto min-w-[9.5rem]"
            >
              {STATUS_FILTERS.map((option) => (
                <option key={option.value} value={option.value}>
                  {option.label}
                </option>
              ))}
            </Select>

            <label htmlFor="meeting-sort" className="sr-only">
              Sort meetings
            </label>
            <Select
              id="meeting-sort"
              value={sortChoice}
              onChange={(event) => setSortChoice(event.target.value as SortChoice)}
              className="w-auto min-w-[9.5rem]"
            >
              {Object.entries(SORTS).map(([value, option]) => (
                <option key={value} value={value}>
                  {option.label}
                </option>
              ))}
            </Select>

            {hasFilters ? (
              <Button variant="ghost" size="sm" onClick={clearFilters}>
                <X aria-hidden="true" className="size-3.5" />
                Clear
              </Button>
            ) : null}
          </div>
        </div>

        {error ? (
          <div className="p-5">
            <ErrorState
              title="Could not load meetings"
              message={errorMessage(error)}
              hint={errorHint(error)}
              onRetry={reload}
            />
          </div>
        ) : loading && items.length === 0 ? (
          <Table caption="Meetings loading">
            <TableHead>
              <TableRow>
                <Th>Meeting</Th>
                <Th>Status</Th>
                <Th align="right">Speakers</Th>
                <Th>Duration</Th>
                <Th>Date</Th>
                <Th align="right">Actions</Th>
              </TableRow>
            </TableHead>
            <TableBody>
              <TableSkeleton rows={6} columns={6} />
            </TableBody>
          </Table>
        ) : items.length === 0 ? (
          <div className="p-5">
            {hasFilters ? (
              <EmptyState
                icon={<CalendarSearch aria-hidden="true" className="size-5" />}
                title="No meetings match these filters"
                description="Try a different search term or status, or clear the filters to see the whole library."
                action={
                  <Button variant="secondary" size="sm" onClick={clearFilters}>
                    Clear filters
                  </Button>
                }
              />
            ) : (
              <EmptyState
                icon={<CalendarSearch aria-hidden="true" className="size-5" />}
                title="No meetings yet"
                description="Upload an MP3, WAV or M4A recording to create the first meeting in this workspace."
                action={
                  <ButtonLink href="/upload" size="sm">
                    <UploadCloud aria-hidden="true" className="size-4" />
                    Upload recording
                  </ButtonLink>
                }
              />
            )}
          </div>
        ) : (
          <>
            <Table caption="Meetings with status, duration and speaker count">
              <TableHead>
                <TableRow>
                  <Th>Meeting</Th>
                  <Th>Status</Th>
                  <Th align="right">Speakers</Th>
                  <Th>Duration</Th>
                  <Th>Date</Th>
                  <Th align="right">Actions</Th>
                </TableRow>
              </TableHead>
              <TableBody>
                {items.map((meeting) => {
                  const name = meetingName(meeting.filename, meeting.title);
                  const active = isActiveStatus(meeting.status);
                  return (
                    <TableRow key={meeting.meeting_id}>
                      <Td className="max-w-[24rem]">
                        <Link
                          href={`/meetings/${meeting.meeting_id}`}
                          className="block truncate font-medium text-ink hover:text-accent"
                        >
                          {name}
                        </Link>
                        <span className="block truncate font-mono text-[11px] text-faint">
                          {shortId(meeting.meeting_id)} · {meeting.filename}
                        </span>
                      </Td>
                      <Td>
                        <StatusBadge status={meeting.status} />
                        {active ? (
                          <span className="mt-1 block text-[11px] text-muted">
                            {stageLabel(meeting.stage)} · {meeting.progress}%
                          </span>
                        ) : meeting.status === "failed" ? (
                          <span
                            className="mt-1 block max-w-[15rem] truncate text-[11px] text-bad"
                            title={meeting.error ?? undefined}
                          >
                            {meeting.error ?? "Processing failed"}
                          </span>
                        ) : (
                          <span className="mt-1 block text-[11px] text-muted">
                            Analysis complete
                          </span>
                        )}
                      </Td>
                      <Td align="right" className="tabular-nums text-muted">
                        {meeting.status === "completed" ? meeting.speaker_count : "—"}
                      </Td>
                      <Td className="text-muted">{formatDuration(meeting.duration_seconds)}</Td>
                      <Td className="text-muted">
                        <span title={formatDateTime(meeting.created_at)}>
                          {formatDate(meeting.created_at)}
                        </span>
                      </Td>
                      <Td align="right">
                        <div className="flex items-center justify-end gap-1">
                          <Link
                            href={`/meetings/${meeting.meeting_id}`}
                            aria-label={`Open ${name}`}
                            className="inline-flex items-center gap-0.5 rounded-md px-2 py-1 text-xs font-semibold text-accent hover:bg-accent-soft"
                          >
                            View
                            <ChevronRight aria-hidden="true" className="size-3.5" />
                          </Link>
                          <button
                            type="button"
                            onClick={() => requestDelete(meeting)}
                            disabled={meeting.status === "processing"}
                            aria-label={`Delete ${name}`}
                            title={
                              meeting.status === "processing"
                                ? "A meeting cannot be deleted while it is processing"
                                : `Delete ${name}`
                            }
                            className="rounded-md p-1.5 text-faint transition-colors hover:bg-bad-soft hover:text-bad disabled:pointer-events-none disabled:opacity-40"
                          >
                            <Trash2 aria-hidden="true" className="size-4" />
                          </button>
                        </div>
                      </Td>
                    </TableRow>
                  );
                })}
              </TableBody>
            </Table>
            <Pagination
              offset={offset}
              limit={limit}
              total={total}
              onOffsetChange={setOffset}
              disabled={loading}
            />
          </>
        )}
      </Card>

      <ConfirmDialog
        open={deleteTarget !== null}
        title="Delete this meeting?"
        description={
          deleteTarget
            ? `“${meetingName(deleteTarget.filename, deleteTarget.title)}” and its recording, transcript, and minutes will be permanently deleted. This cannot be undone.`
            : ""
        }
        confirmLabel="Delete permanently"
        busy={deleting}
        error={deleteError}
        onCancel={() => {
          if (!deleting) {
            setDeleteTarget(null);
            setDeleteError(null);
          }
        }}
        onConfirm={confirmDelete}
      />
    </div>
  );
}
