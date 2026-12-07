"use client";

import { CheckCircle2, Info, X, XCircle } from "lucide-react";
import type { ReactNode } from "react";

import { cn } from "@/lib/cn";

export type AlertTone = "success" | "error" | "info" | "warning";

const TONES: Record<AlertTone, { wrapper: string; icon: ReactNode }> = {
  success: {
    wrapper: "border-green-200 bg-ok-soft text-green-900",
    icon: <CheckCircle2 aria-hidden="true" className="size-5 shrink-0 text-ok" />,
  },
  error: {
    wrapper: "border-red-200 bg-bad-soft text-red-900",
    icon: <XCircle aria-hidden="true" className="size-5 shrink-0 text-bad" />,
  },
  info: {
    wrapper: "border-blue-200 bg-info-soft text-blue-900",
    icon: <Info aria-hidden="true" className="size-5 shrink-0 text-info" />,
  },
  warning: {
    wrapper: "border-amber-200 bg-warn-soft text-amber-900",
    icon: <Info aria-hidden="true" className="size-5 shrink-0 text-warn" />,
  },
};

export interface AlertProps {
  tone?: AlertTone;
  title?: string;
  children: ReactNode;
  onDismiss?: () => void;
  className?: string;
}

export function Alert({ tone = "info", title, children, onDismiss, className }: AlertProps) {
  return (
    <div
      role={tone === "error" ? "alert" : "status"}
      aria-live={tone === "error" ? "assertive" : "polite"}
      className={cn(
        "flex items-start gap-3 rounded-xl border px-4 py-3.5 text-sm",
        TONES[tone].wrapper,
        className,
      )}
    >
      {TONES[tone].icon}
      <div className="min-w-0 flex-1 space-y-0.5">
        {title ? <p className="font-semibold">{title}</p> : null}
        <div className="leading-relaxed">{children}</div>
      </div>
      {onDismiss ? (
        <button
          type="button"
          onClick={onDismiss}
          aria-label="Dismiss message"
          className="rounded-md p-1 text-current/70 transition-colors hover:bg-black/5 hover:text-current focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-current"
        >
          <X aria-hidden="true" className="size-4" />
        </button>
      ) : null}
    </div>
  );
}
