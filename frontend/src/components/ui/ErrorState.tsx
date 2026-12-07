"use client";

import { AlertTriangle } from "lucide-react";

import { Button } from "@/components/ui/Button";

export interface ErrorStateProps {
  title: string;
  message: string;
  hint?: string;
  onRetry?: () => void;
  retryLabel?: string;
}

export function ErrorState({
  title,
  message,
  hint,
  onRetry,
  retryLabel = "Try again",
}: ErrorStateProps) {
  return (
    <div
      role="alert"
      className="rounded-xl border border-red-200 bg-bad-soft px-5 py-4"
    >
      <div className="flex items-start gap-3">
        <AlertTriangle aria-hidden="true" className="mt-0.5 size-5 shrink-0 text-bad" />
        <div className="min-w-0 space-y-1">
          <p className="text-sm font-semibold text-bad">{title}</p>
          <p className="text-sm leading-relaxed text-red-800">{message}</p>
          {hint ? (
            <p className="pt-1 font-mono text-xs break-words text-red-700/80">{hint}</p>
          ) : null}
          {onRetry ? (
            <div className="pt-3">
              <Button size="sm" variant="secondary" onClick={onRetry}>
                {retryLabel}
              </Button>
            </div>
          ) : null}
        </div>
      </div>
    </div>
  );
}
