"use client";

import {
  ResponsiveContainer,
  BarChart,
  Bar,
  XAxis,
  YAxis,
  CartesianGrid,
  Tooltip,
  Legend,
  Cell,
  LabelList,
} from "recharts";

import { EmptyState } from "@/components/ui/EmptyState";
import { Badge } from "@/components/ui/Badge";
import { formatDuration } from "@/lib/format";
import type { ComputedSpeaker } from "@/lib/analytics/calculations";

interface SpeakingTurnsChartProps {
  speakers: ComputedSpeaker[];
}

export function SpeakingTurnsChart({ speakers }: SpeakingTurnsChartProps) {
  const visible = speakers.filter((s) => s.turnCount > 0);

  if (visible.length === 0) {
    return (
      <EmptyState
        icon={<Badge tone="neutral">No turns</Badge>}
        title="No speaking turns"
        description="Speaker turns cannot be computed without attributed transcript segments."
      />
    );
  }

  const data = visible.map((speaker) => ({
    name: speaker.speaker_name ?? "Unknown speaker",
    value: speaker.turnCount,
    color: speaker.color,
    totalSeconds: speaker.speaking_time_s,
    avgSeconds: speaker.averageTurnLengthSeconds,
  }));

  const max = Math.max(...data.map((d) => d.value), 1);

  return (
    <div className="w-full h-[320px]">
      <ResponsiveContainer width="100%" height="100%">
        <BarChart data={data} margin={{ top: 20, right: 20, bottom: 40, left: 10 }}>
          <CartesianGrid strokeDasharray="3 3" className="text-line" vertical={false} />
          <XAxis
            dataKey="name"
            tick={{ fontSize: 11, fill: "#475569" }}
            axisLine={false}
            tickLine={false}
            padding={{ left: 5, right: 5 }}
          />
          <YAxis
            hide
            domain={["auto", Math.max(max, 1) * 1.15]}
            tick={{ fontSize: 10, fill: "#475569" }}
          />
          <Tooltip
            content={({ active, payload }: any) => {
              if (active && payload && payload.length) {
                const entry = payload[0].payload as any;
                return (
                  <div className="p-2 border border-line bg-surface text-sm">
                    <p className="font-medium text-ink">{entry.name}</p>
                    <p className="text-muted">
                      {entry.value} turn{entry.value === 1 ? "" : "s"} ·{" "}
                      {formatDuration(entry.totalSeconds)} total ·{" "}
                      {entry.avgSeconds !== null
                        ? `avg ${entry.avgSeconds.toFixed(0)}s/turn`
                        : "avg —"}
                    </p>
                  </div>
                );
              }
              return null;
            }}
          />
          <Legend verticalAlign="top" align="right" height={36} />
          <Bar dataKey="value" radius={[4, 4, 0, 0]}>
            {data.map((entry, index) => (
              <Cell key={index} fill={entry.color} />
            ))}
          </Bar>
          <LabelList
            dataKey="value"
            position="top"
            offset={4}
            fontSize={10}
            fill="#475569"
          />
        </BarChart>
      </ResponsiveContainer>
      <div className="mt-3 flex flex-wrap gap-2 text-xs text-muted">
        {data.map((entry) => (
          <span key={entry.name} className="flex items-center gap-1">
            <span className="size-1.5 rounded-full" style={{ backgroundColor: entry.color }} aria-hidden="true" />
            {entry.name}
          </span>
        ))}
      </div>
    </div>
  );
}
