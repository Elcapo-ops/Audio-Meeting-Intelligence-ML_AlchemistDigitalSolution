import { cn } from "@/lib/cn";

const TONES = {
  accent: "bg-accent",
  success: "bg-ok",
  warning: "bg-warn",
  danger: "bg-bad",
  navy: "bg-navy",
} as const;

export interface ProgressBarProps {
  value: number;
  label: string;
  tone?: keyof typeof TONES;
  showValue?: boolean;
  size?: "sm" | "md";
}

export function ProgressBar({
  value,
  label,
  tone = "accent",
  showValue = false,
  size = "md",
}: ProgressBarProps) {
  const clamped = Math.max(0, Math.min(100, Math.round(value)));

  return (
    <div>
      <div className="mb-1.5 flex items-center justify-between gap-3">
        <span className="text-xs font-medium text-muted">{label}</span>
        {showValue ? <span className="text-xs font-semibold text-ink">{clamped}%</span> : null}
      </div>
      <div
        role="progressbar"
        aria-label={label}
        aria-valuemin={0}
        aria-valuemax={100}
        aria-valuenow={clamped}
        aria-valuetext={`${clamped} percent`}
        className={cn(
          "w-full overflow-hidden rounded-full bg-surface-sunken",
          size === "sm" ? "h-1.5" : "h-2",
        )}
      >
        <div
          className={cn("h-full rounded-full transition-[width] duration-500", TONES[tone])}
          style={{ width: `${clamped}%` }}
        />
      </div>
    </div>
  );
}
