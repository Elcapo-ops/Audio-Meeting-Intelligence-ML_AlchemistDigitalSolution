"use client";

import {
  ResponsiveContainer,
  LineChart,
  Line,
  XAxis,
  YAxis,
  CartesianGrid,
  Tooltip,
  ReferenceLine,
  Dot,
} from "recharts";

import { EmptyState } from "@/components/ui/EmptyState";
import { Badge } from "@/components/ui/Badge";
import { formatTimestamp } from "@/lib/format";
import type { ComputedMeeting } from "@/lib/analytics/calculations";

const SENTIMENT_COLORS: Record<string, string> = {
  positive: "#16a34a",
  neutral: "#94a3b8",
  negative: "#dc2626",
};

const SENTIMENT_SCORE: Record<string, number> = {
  positive: 1,
  neutral: 0,
  negative: -1,
};

interface SentimentTimelineChartProps {
  meeting: ComputedMeeting;
}

export function SentimentTimelineChart({ meeting }: SentimentTimelineChartProps) {
  const timeline = meeting.sentiment.timeline;

  if (timeline.length === 0) {
    return (
      <EmptyState
        icon={<Badge tone="neutral">No timeline</Badge>}
        title="No sentiment timeline"
        description="Chronological sentiment is not available for this meeting."
      />
    );
  }

  const data = timeline.map((point) => ({
    time: point.start_ms / 1000,
    score: SENTIMENT_SCORE[point.sentiment] ?? 0,
    sentiment: point.sentiment,
    speaker: point.speaker_id ?? "Unknown speaker",
    confidence: point.confidence,
    startMs: point.start_ms,
    endMs: point.end_ms,
  }));

  return (
    <div className="w-full h-[320px]">
      <ResponsiveContainer width="100%" height="100%">
        <LineChart data={data} margin={{ top: 20, right: 24, bottom: 40, left: 40 }}>
          <CartesianGrid strokeDasharray="3 3" className="text-line" />
          <XAxis
            dataKey="time"
            type="number"
            tick={{ fontSize: 10, fill: "#475569" }}
            axisLine={false}
            tickLine={false}
            label={{ value: "Meeting time", position: "insideBottomRight", offset: -10, fontSize: 11, fill: "#475569" }}
          />
          <YAxis
            domain={[-1.2, 1.2]}
            tick={{ fontSize: 10, fill: "#475569" }}
            tickFormatter={(value) => {
              if (value === 1) return "Positive";
              if (value === 0) return "Neutral";
              if (value === -1) return "Negative";
              return "";
            }}
            axisLine={false}
            tickLine={false}
          />
          <Tooltip
            content={({ active, payload }: any) => {
              if (active && payload && payload.length) {
                const entry = payload[0].payload as any;
                const conf = entry.confidence !== null ? `${Math.round(entry.confidence * 100)}%` : "—";
                return (
                  <div className="p-2 border border-line bg-surface text-sm">
                    <p className="font-medium text-ink">{entry.sentiment} at {formatTimestamp(entry.time)}s</p>
                    <p className="text-muted">
                      Speaker: {entry.speaker} · confidence {conf} ·{" "}
                      [{Math.round(entry.startMs / 1000)}s–{Math.round(entry.endMs / 1000)}s]
                    </p>
                  </div>
                );
              }
              return null;
            }}
          />
          <ReferenceLine y={0} stroke="#94a3b8" strokeDasharray="3 3" />
          {Object.entries(SENTIMENT_COLORS).map(([sentiment, color]) => {
            const points = data.filter((d) => d.sentiment === sentiment);
            if (points.length === 0) return null;
            return (
              <Line
                key={sentiment}
                type="natural"
                data={points}
                dataKey="score"
                stroke={color}
                strokeWidth={2}
                dot={{ fill: color, stroke: "#ffffff", strokeWidth: 1, r: 4 }}
                hide
              />
            );
          })}
        </LineChart>
      </ResponsiveContainer>
      <div className="mt-3 flex flex-wrap gap-2 text-xs text-muted">
        {Object.entries(SENTIMENT_COLORS).map(([sentiment, color]) => {
          const count = data.filter((d) => d.sentiment === sentiment).length;
          if (count === 0) return null;
          return (
            <span key={sentiment} className="flex items-center gap-1">
              <span className="size-1.5 rounded-full" style={{ backgroundColor: color }} aria-hidden="true" />
              {sentiment} {count}
            </span>
          );
        })}
      </div>
    </div>
  );
}
