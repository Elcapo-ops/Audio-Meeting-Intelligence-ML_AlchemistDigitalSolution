"use client";

import {
  ResponsiveContainer,
  PieChart,
  Pie,
  Tooltip,
  Legend,
  Cell,
} from "recharts";

import { EmptyState } from "@/components/ui/EmptyState";
import { Badge } from "@/components/ui/Badge";
import type { ComputedMeeting } from "@/lib/analytics/calculations";

const SENTIMENT_COLORS: Record<string, string> = {
  positive: "#16a34a",
  neutral: "#94a3b8",
  negative: "#dc2626",
};

const SENTIMENT_LABELS: Record<string, string> = {
  positive: "Positive",
  neutral: "Neutral",
  negative: "Negative",
};

interface SentimentDistributionChartProps {
  meeting: ComputedMeeting;
}

export function SentimentDistributionChart({ meeting }: SentimentDistributionChartProps) {
  const { counts, analysedSegments } = meeting.sentiment;

  if (analysedSegments === 0 || Object.keys(counts).length === 0) {
    return (
      <EmptyState
        icon={<Badge tone="neutral">No sentiment</Badge>}
        title="No sentiment data"
        description="Sentiment analysis is not available for this meeting."
      />
    );
  }

  const series = [
    { name: "positive", value: counts.positive ?? 0 },
    { name: "neutral", value: counts.neutral ?? 0 },
    { name: "negative", value: counts.negative ?? 0 },
  ];

  const total = series.reduce((sum, item) => sum + item.value, 0);

  return (
    <div className="w-full h-[360px] flex flex-col">
      <ResponsiveContainer width="100%" height="100%">
        <PieChart>
          <Tooltip
            content={({ active, payload }: any) => {
              if (active && payload && payload.length) {
                const entry = payload[0].payload as any;
                const pct = total > 0 ? ((entry.value / total) * 100).toFixed(1) : "0";
                return (
                  <div className="p-2 border border-line bg-surface text-sm">
                    <p className="font-medium text-ink">{SENTIMENT_LABELS[entry.name]}</p>
                    <p className="text-muted">{entry.value} segment{entry.value === 1 ? "" : "s"} · {pct}%</p>
                  </div>
                );
              }
              return null;
            }}
          />
          <Legend />
          <Pie
            data={series}
            dataKey="value"
            nameKey="name"
            cx="50%"
            cy="50%"
            innerRadius={70}
            outerRadius={90}
            fill="#888"
            label
          >
            {series.map((entry) => (
              <Cell key={entry.name} fill={SENTIMENT_COLORS[entry.name]} />
            ))}
          </Pie>
        </PieChart>
      </ResponsiveContainer>
      <div className="mt-4 grid grid-cols-3 gap-2 text-xs">
        {series.map((entry) => (
          <div key={entry.name} className="flex items-center gap-2 p-1.5 rounded border border-line bg-surface/50">
            <span className="size-3 rounded-full" style={{ backgroundColor: SENTIMENT_COLORS[entry.name] }} aria-hidden="true" />
            <span className="font-medium text-ink">{SENTIMENT_LABELS[entry.name]}</span>
            <span className="ml-auto tabular-nums text-muted">{entry.value}</span>
          </div>
        ))}
      </div>
      <p className="mt-2 text-xs text-muted">
        {analysedSegments} analysed segment{analysedSegments === 1 ? "" : "s"} ·
        {total > 0 ? "0 shown as zero, not omitted" : "no sentiment segments"}
      </p>
    </div>
  );
}
