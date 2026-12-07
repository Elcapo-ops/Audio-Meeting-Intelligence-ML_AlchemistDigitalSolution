import { Check, Circle, Loader2, X } from "lucide-react";

import { cn } from "@/lib/cn";
import { PROCESSING_PHASES, processingPhaseIndex } from "@/lib/processing";
import type { MeetingStatus, ProcessingStage } from "@/types/api";

export interface ProcessingTimelineProps {
  status: MeetingStatus;
  stage: ProcessingStage;
  className?: string;
}

/**
 * The eight user-facing pipeline phases, driven entirely by the API's
 * `status` and `stage`. No phase advances on a timer.
 */
export function ProcessingTimeline({ status, stage, className }: ProcessingTimelineProps) {
  const current = processingPhaseIndex(status, stage);
  const failed = status === "failed";
  const completed = status === "completed";

  return (
    <ol
      aria-label="Processing stages"
      className={cn("grid gap-2 sm:grid-cols-2", className)}
    >
      {PROCESSING_PHASES.map((phase, index) => {
        const done = completed || (!failed && index < current);
        const active = !failed && !completed && index === current;
        const failedHere = failed && index === current;
        const state = failedHere ? "failed" : active ? "active" : done ? "done" : "pending";

        return (
          <li
            key={phase.key}
            aria-current={active ? "step" : undefined}
            className={cn(
              "flex items-start gap-2.5 rounded-lg border px-3 py-2",
              state === "done" && "border-line bg-surface",
              state === "active" && "border-accent/30 bg-accent-soft/60",
              state === "failed" && "border-bad/30 bg-bad-soft",
              state === "pending" && "border-transparent bg-surface-muted/50",
            )}
          >
            <span
              className={cn(
                "mt-0.5 grid size-5 shrink-0 place-items-center rounded-full",
                state === "done" && "bg-ok-soft text-ok",
                state === "active" && "bg-accent text-white",
                state === "failed" && "bg-bad text-white",
                state === "pending" && "bg-surface text-faint",
              )}
            >
              {state === "done" ? (
                <Check aria-hidden="true" className="size-3" />
              ) : state === "active" ? (
                <Loader2 aria-hidden="true" className="size-3 animate-spin" />
              ) : state === "failed" ? (
                <X aria-hidden="true" className="size-3" />
              ) : (
                <Circle aria-hidden="true" className="size-2.5" />
              )}
            </span>
            <span className="min-w-0">
              <span
                className={cn(
                  "block text-xs font-semibold",
                  state === "failed" ? "text-bad" : state === "pending" ? "text-faint" : "text-ink",
                )}
              >
                {phase.label}
              </span>
              <span className="mt-0.5 block text-[11px] leading-snug text-muted">
                {failedHere ? "Stopped at this stage" : phase.description}
              </span>
            </span>
          </li>
        );
      })}
    </ol>
  );
}
