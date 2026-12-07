import type { ReactNode } from "react";

import { cn } from "@/lib/cn";
import { Skeleton } from "@/components/ui/Skeleton";

const ICON_TONES = {
  accent: "bg-accent-soft text-accent",
  success: "bg-ok-soft text-ok",
  warning: "bg-warn-soft text-warn",
  danger: "bg-bad-soft text-bad",
  navy: "bg-navy text-white",
} as const;

export type StatTone = keyof typeof ICON_TONES;

export interface StatCardProps {
  label: string;
  value: ReactNode;
  hint?: string;
  icon?: ReactNode;
  tone?: StatTone;
  loading?: boolean;
}

export function StatCard({
  label,
  value,
  hint,
  icon,
  tone = "accent",
  loading = false,
}: StatCardProps) {
  return (
    <div className="rounded-xl border border-line bg-surface p-5 shadow-card">
      <div className="flex items-start justify-between gap-3">
        <p className="text-xs font-semibold tracking-wide text-muted uppercase">{label}</p>
        {icon ? (
          <span className={cn("grid size-9 place-items-center rounded-lg", ICON_TONES[tone])}>
            {icon}
          </span>
        ) : null}
      </div>
      {loading ? (
        <>
          <Skeleton className="mt-3 h-8 w-16" />
          <Skeleton className="mt-2.5 h-3 w-28" />
        </>
      ) : (
        <>
          <p className="mt-2 text-2xl font-semibold tracking-tight text-ink">{value}</p>
          {hint ? <p className="mt-1 text-xs leading-relaxed text-muted">{hint}</p> : null}
        </>
      )}
    </div>
  );
}
