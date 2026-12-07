"use client";

import { Search, Users, X } from "lucide-react";
import { useEffect, useMemo, useRef, useState, type ReactNode } from "react";

import { Badge, type BadgeTone } from "@/components/ui/Badge";
import { Button } from "@/components/ui/Button";
import { Card, CardHeader } from "@/components/ui/Card";
import { Input } from "@/components/ui/Field";
import { cn } from "@/lib/cn";
import { formatTimestamp } from "@/lib/format";
import type { SpeakerStatistics, TranscriptSegment } from "@/types/api";

const SENTIMENT_TONE: Record<string, BadgeTone> = {
  positive: "success",
  neutral: "neutral",
  negative: "danger",
};

const SPEAKER_COLORS = [
  {
    badge: "bg-accent-soft text-accent ring-indigo-100",
    dot: "bg-accent",
  },
  {
    badge: "bg-ok-soft text-ok ring-green-100",
    dot: "bg-ok",
  },
  {
    badge: "bg-warn-soft text-warn ring-amber-100",
    dot: "bg-warn",
  },
  {
    badge: "bg-info-soft text-info ring-blue-100",
    dot: "bg-info",
  },
  {
    badge: "bg-navy text-white ring-navy",
    dot: "bg-white/80",
  },
] as const;

const UNASSIGNED_COLOR = {
  badge: "bg-surface-muted text-muted ring-line",
  dot: "bg-faint",
} as const;

function speakerColor(key: string) {
  if (key === "unassigned") return UNASSIGNED_COLOR;
  let hash = 0;
  for (let index = 0; index < key.length; index += 1) {
    hash = (hash * 31 + key.charCodeAt(index)) >>> 0;
  }
  return SPEAKER_COLORS[hash % SPEAKER_COLORS.length] ?? UNASSIGNED_COLOR;
}

function speakerKey(segment: TranscriptSegment): string {
  return segment.speaker_id ?? "unassigned";
}

function speakerLabel(
  segment: TranscriptSegment,
  names: Map<string, string>,
): string {
  if (!segment.speaker_id) return segment.speaker_label?.trim() || "Unassigned speaker";
  return (
    segment.speaker_label?.trim() ||
    names.get(segment.speaker_id) ||
    segment.speaker_id
  );
}

function humanizeIntent(intent: string): string {
  return intent.replaceAll("_", " ").toLowerCase();
}

function highlightText(text: string, query: string) {
  const needle = query.trim();
  if (!needle) return text;

  const lowerText = text.toLowerCase();
  const lowerNeedle = needle.toLowerCase();
  const parts: Array<string | ReactNode> = [];
  let cursor = 0;
  let match = lowerText.indexOf(lowerNeedle);

  while (match !== -1) {
    if (match > cursor) parts.push(text.slice(cursor, match));
    parts.push(
      <mark key={`${match}-${cursor}`} className="rounded bg-warn-soft px-0.5 text-ink">
        {text.slice(match, match + needle.length)}
      </mark>,
    );
    cursor = match + needle.length;
    match = lowerText.indexOf(lowerNeedle, cursor);
  }
  if (cursor < text.length) parts.push(text.slice(cursor));
  return parts;
}

export interface TranscriptPanelProps {
  segments: TranscriptSegment[];
  speakers: SpeakerStatistics[];
  currentTime: number;
  /** Omitted when playback is unavailable, which disables seek-on-click. */
  onSeek?: (seconds: number) => void;
}

export function TranscriptPanel({
  segments,
  speakers,
  currentTime,
  onSeek,
}: TranscriptPanelProps) {
  const [query, setQuery] = useState("");
  const [speakerFilter, setSpeakerFilter] = useState("all");
  const itemRefs = useRef(new Map<string, HTMLLIElement>());

  const names = useMemo(() => {
    const map = new Map<string, string>();
    speakers.forEach((speaker) => {
      map.set(speaker.speaker_id, speaker.speaker_name ?? speaker.speaker_id);
    });
    return map;
  }, [speakers]);

  const speakerOptions = useMemo(() => {
    const options = new Map<string, string>();
    speakers.forEach((speaker) => {
      options.set(speaker.speaker_id, speaker.speaker_name ?? speaker.speaker_id);
    });
    segments.forEach((segment) => {
      const key = speakerKey(segment);
      if (!options.has(key)) options.set(key, speakerLabel(segment, names));
    });
    return Array.from(options, ([key, label]) => ({ key, label }));
  }, [segments, speakers, names]);

  const unassignedOnly =
    segments.length > 0 &&
    segments.every((segment) => !segment.speaker_id && !segment.speaker_label);

  const needle = query.trim().toLowerCase();
  const filtered = useMemo(() => {
    return segments.filter((segment) => {
      if (speakerFilter !== "all" && speakerKey(segment) !== speakerFilter) {
        return false;
      }
      if (!needle) return true;
      return (
        segment.text.toLowerCase().includes(needle) ||
        speakerLabel(segment, names).toLowerCase().includes(needle) ||
        (segment.intent_label ?? "").toLowerCase().includes(needle)
      );
    });
  }, [segments, speakerFilter, needle, names]);

  const activeSegments = useMemo(
    () =>
      filtered.filter(
        (segment) =>
          currentTime >= segment.start_time && currentTime < segment.end_time,
      ),
    [filtered, currentTime],
  );
  const activeIds = new Set(activeSegments.map((segment) => segment.segment_id));
  const activeKey = activeSegments.map((segment) => segment.segment_id).join("|");

  // Follow the active segment inside the transcript's own scroll container.
  useEffect(() => {
    if (!activeKey) return;
    const firstId = activeSegments[0]?.segment_id;
    if (!firstId) return;
    itemRefs.current.get(firstId)?.scrollIntoView({
      block: "nearest",
      behavior: "auto",
    });
    // `activeKey` is the stable identity of the current set of active segments.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [activeKey]);

  const hasFilters = needle.length > 0 || speakerFilter !== "all";

  function resetFilters() {
    setQuery("");
    setSpeakerFilter("all");
  }

  return (
    <Card>
      <CardHeader
        title="Transcript"
        description={
          segments.length > 0
            ? `${filtered.length} of ${segments.length} segments${
                onSeek ? " · click a segment to play from its timestamp" : ""
              }`
            : "Speaker-attributed segments with timestamps and intent."
        }
        action={
          activeSegments.length > 1 ? (
            <Badge tone="info">Overlapping speech</Badge>
          ) : null
        }
      />

      <div className="space-y-3 border-b border-line px-5 py-4">
        <div className="relative">
          <Search
            aria-hidden="true"
            className="pointer-events-none absolute top-1/2 left-3 size-4 -translate-y-1/2 text-faint"
          />
          <label htmlFor="transcript-search" className="sr-only">
            Search transcript
          </label>
          <Input
            id="transcript-search"
            type="search"
            value={query}
            onChange={(event) => setQuery(event.target.value)}
            placeholder="Search words, speakers or intent…"
            className="pl-9"
          />
          {query ? (
            <button
              type="button"
              onClick={() => setQuery("")}
              aria-label="Clear transcript search"
              className="absolute top-1/2 right-2 -translate-y-1/2 rounded-md p-1 text-faint hover:bg-surface-muted hover:text-ink"
            >
              <X aria-hidden="true" className="size-4" />
            </button>
          ) : null}
        </div>

        {speakerOptions.length > 0 ? (
          <div
            role="group"
            aria-label="Filter transcript by speaker"
            className="flex flex-wrap items-center gap-1.5"
          >
            <button
              type="button"
              onClick={() => setSpeakerFilter("all")}
              aria-pressed={speakerFilter === "all"}
              className={cn(
                "inline-flex items-center gap-1.5 rounded-full px-2.5 py-1 text-xs font-medium ring-1 ring-inset transition-colors",
                speakerFilter === "all"
                  ? "bg-navy text-white ring-navy"
                  : "bg-surface text-muted ring-line hover:bg-surface-muted",
              )}
            >
              <Users aria-hidden="true" className="size-3.5" />
              All speakers
            </button>
            {speakerOptions.map((option) => {
              const color = speakerColor(option.key);
              const selected = speakerFilter === option.key;
              return (
                <button
                  key={option.key}
                  type="button"
                  onClick={() => setSpeakerFilter(option.key)}
                  aria-pressed={selected}
                  className={cn(
                    "inline-flex items-center gap-1.5 rounded-full px-2.5 py-1 text-xs font-medium ring-1 ring-inset transition-colors",
                    selected
                      ? color.badge
                      : "bg-surface text-muted ring-line hover:bg-surface-muted",
                  )}
                >
                  <span
                    aria-hidden="true"
                    className={cn("size-1.5 rounded-full", color.dot)}
                  />
                  {option.label}
                </button>
              );
            })}
            {hasFilters ? (
              <Button variant="ghost" size="sm" onClick={resetFilters}>
                Clear
              </Button>
            ) : null}
          </div>
        ) : null}
      </div>

      {unassignedOnly ? (
        <p className="border-b border-line bg-surface-muted/60 px-5 py-2.5 text-xs leading-relaxed text-muted">
          Speaker attribution is unavailable for this recording, so every segment is shown as
          unassigned.
        </p>
      ) : null}

      {segments.length === 0 ? (
        <p className="px-5 py-8 text-center text-sm text-muted">
          The transcript appears when speech recognition completes.
        </p>
      ) : filtered.length === 0 ? (
        <div className="space-y-3 px-5 py-8 text-center">
          <p className="text-sm text-muted">No transcript segments match this search.</p>
          <Button variant="secondary" size="sm" onClick={resetFilters}>
            Clear filters
          </Button>
        </div>
      ) : (
        <ol
          className="max-h-[36rem] divide-y divide-line overflow-y-auto scrollbar-thin"
          data-testid="transcript-list"
          aria-label="Transcript segments"
        >
          {filtered.map((segment) => {
            const key = speakerKey(segment);
            const color = speakerColor(key);
            const label = speakerLabel(segment, names);
            const isActive = activeIds.has(segment.segment_id);
            const content = (
              <>
                <span className="w-12 shrink-0 pt-0.5 font-mono text-xs text-faint tabular-nums">
                  {formatTimestamp(segment.start_time)}
                </span>
                <span className="min-w-0 flex-1">
                  <span className="flex flex-wrap items-center gap-2">
                    <span
                      className={cn(
                        "inline-flex items-center gap-1.5 rounded-full px-2 py-0.5 text-[11px] font-semibold ring-1 ring-inset",
                        color.badge,
                      )}
                    >
                      <span
                        aria-hidden="true"
                        className={cn("size-1.5 rounded-full", color.dot)}
                      />
                      {label}
                    </span>
                    {segment.intent_label ? (
                      <span className="text-[11px] tracking-wide text-faint uppercase">
                        {humanizeIntent(segment.intent_label)}
                      </span>
                    ) : null}
                    {segment.sentiment ? (
                      <Badge tone={SENTIMENT_TONE[segment.sentiment] ?? "neutral"}>
                        {segment.sentiment}
                      </Badge>
                    ) : null}
                    {isActive && activeSegments.length > 1 ? (
                      <Badge tone="info">overlap</Badge>
                    ) : null}
                  </span>
                  <span className="mt-1 block text-sm leading-relaxed text-ink">
                    {highlightText(segment.text, query)}
                  </span>
                </span>
              </>
            );

            return (
              <li
                key={segment.segment_id}
                ref={(node) => {
                  if (node) itemRefs.current.set(segment.segment_id, node);
                  else itemRefs.current.delete(segment.segment_id);
                }}
                className={cn(
                  "border-l-2 transition-colors",
                  isActive ? "border-accent bg-accent-soft/50" : "border-transparent",
                )}
              >
                {onSeek ? (
                  <button
                    type="button"
                    onClick={() => onSeek(segment.start_time)}
                    aria-current={isActive ? "true" : undefined}
                    title={`Play from ${formatTimestamp(segment.start_time)}`}
                    className="flex w-full items-start gap-4 px-5 py-3.5 text-left transition-colors hover:bg-surface-muted/60 focus-visible:outline-2 focus-visible:-outline-offset-2 focus-visible:outline-accent"
                  >
                    {content}
                  </button>
                ) : (
                  <div className="flex items-start gap-4 px-5 py-3.5">{content}</div>
                )}
              </li>
            );
          })}
        </ol>
      )}
    </Card>
  );
}
