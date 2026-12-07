import { Loader2 } from "lucide-react";

import { Badge, type BadgeTone } from "@/components/ui/Badge";
import type { MeetingStatus } from "@/types/api";

const STATUS: Record<MeetingStatus, { label: string; tone: BadgeTone }> = {
  pending: { label: "Pending", tone: "neutral" },
  queued: { label: "Queued", tone: "info" },
  processing: { label: "Processing", tone: "accent" },
  completed: { label: "Completed", tone: "success" },
  failed: { label: "Failed", tone: "danger" },
};

export function StatusBadge({ status }: { status: MeetingStatus }) {
  const meta = STATUS[status];
  return (
    <Badge tone={meta.tone} dot={status !== "processing"}>
      {status === "processing" ? (
        <Loader2 aria-hidden="true" className="size-3 animate-spin" />
      ) : null}
      {meta.label}
    </Badge>
  );
}

export function statusLabel(status: MeetingStatus): string {
  return STATUS[status].label;
}
