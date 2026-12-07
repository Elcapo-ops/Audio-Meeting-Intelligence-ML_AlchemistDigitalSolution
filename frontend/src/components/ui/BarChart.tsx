import { cn } from "@/lib/cn";

const TONES = {
  accent: "bg-accent",
  success: "bg-ok",
  warning: "bg-warn",
  danger: "bg-bad",
  navy: "bg-navy",
} as const;

export interface BarDatum {
  label: string;
  value: number;
  tone?: keyof typeof TONES;
}

export interface BarChartProps {
  data: BarDatum[];
  title: string;
  valueSuffix?: string;
  emptyMessage?: string;
}

/**
 * Horizontal bar chart built from the design tokens. The summary is exposed to
 * assistive technology as text because the bars themselves are decorative.
 */
export function BarChart({
  data,
  title,
  valueSuffix = "",
  emptyMessage = "No data for this period.",
}: BarChartProps) {
  if (data.length === 0 || data.every((item) => item.value === 0)) {
    return <p className="py-6 text-center text-sm text-muted">{emptyMessage}</p>;
  }

  const max = Math.max(...data.map((item) => item.value), 1);

  return (
    <div
      role="img"
      aria-label={`${title}: ${data
        .map((item) => `${item.label} ${item.value}${valueSuffix}`)
        .join(", ")}`}
      className="space-y-3"
    >
      {data.map((item) => (
        <div key={item.label} className="grid grid-cols-[7.5rem_1fr_2.5rem] items-center gap-3">
          <span className="truncate text-xs text-muted" title={item.label}>
            {item.label}
          </span>
          <span className="h-2 overflow-hidden rounded-full bg-surface-sunken">
            <span
              className={cn("block h-full rounded-full", TONES[item.tone ?? "accent"])}
              style={{ width: `${Math.max(2, (item.value / max) * 100)}%` }}
            />
          </span>
          <span className="text-right text-xs font-semibold text-ink">
            {item.value}
            {valueSuffix}
          </span>
        </div>
      ))}
    </div>
  );
}
