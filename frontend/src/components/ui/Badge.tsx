import type { ReactNode } from "react";

import { cn } from "@/lib/cn";

export type BadgeTone = "neutral" | "info" | "success" | "warning" | "danger" | "accent" | "navy";

const TONES: Record<BadgeTone, string> = {
  neutral: "bg-surface-muted text-muted ring-line",
  info: "bg-info-soft text-info ring-blue-100",
  success: "bg-ok-soft text-ok ring-green-100",
  warning: "bg-warn-soft text-warn ring-amber-100",
  danger: "bg-bad-soft text-bad ring-red-100",
  accent: "bg-accent-soft text-accent ring-indigo-100",
  navy: "bg-navy text-white ring-navy",
};

export interface BadgeProps {
  tone?: BadgeTone;
  className?: string;
  children: ReactNode;
  dot?: boolean;
}

export function Badge({ tone = "neutral", className, children, dot = false }: BadgeProps) {
  return (
    <span
      className={cn(
        "inline-flex items-center gap-1.5 rounded-full px-2.5 py-0.5 text-xs font-medium whitespace-nowrap ring-1 ring-inset",
        TONES[tone],
        className,
      )}
    >
      {dot ? <span aria-hidden="true" className="size-1.5 rounded-full bg-current" /> : null}
      {children}
    </span>
  );
}
