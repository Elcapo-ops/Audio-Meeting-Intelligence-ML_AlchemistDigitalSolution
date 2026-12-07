"use client";

import { Clock3, User } from "lucide-react";

import { Badge } from "@/components/ui/Badge";
import { Button } from "@/components/ui/Button";
import { Card, CardBody, CardHeader } from "@/components/ui/Card";
import { EmptyState } from "@/components/ui/EmptyState";
import {
  Table,
  TableBody,
  TableHead,
  TableRow,
  Td,
  Th,
} from "@/components/ui/Table";
import type { ActionItem } from "@/types/api";
import type { ComputedMeeting } from "@/lib/analytics/calculations";

interface ActionBoardProps {
  meeting: ComputedMeeting;
  onExportMarkdown?: () => void;
}

const STATUS_TONE: Record<string, "neutral" | "info" | "success" | "warning" | "danger" | "accent" | "navy"> = {
  pending: "warning",
  completed: "success",
  in_progress: "info",
  blocked: "danger",
  cancelled: "neutral",
};

function SegmentRefs({ ids }: { ids: string[] }) {
  if (ids.length === 0) return null;
  return (
    <span className="mt-1 flex flex-wrap gap-1">
      {ids.map((id) => (
        <span
          key={id}
          className="rounded bg-surface-muted px-1.5 py-0.5 font-mono text-[10px] text-faint"
        >
          seg {id}
        </span>
      ))}
    </span>
  );
}

export function ActionBoard({ meeting, onExportMarkdown }: ActionBoardProps) {
  const items = meeting.actionItems;

  if (items.length === 0) {
    return (
      <Card>
        <CardHeader title="Action board" description="Captured commitments and their status." />
        <CardBody>
          <EmptyState
            title="No action items"
            description="No action items were captured in this meeting."
          />
        </CardBody>
      </Card>
    );
  }

  return (
    <Card className="space-y-0">
      <CardHeader
        title="Action board"
        description="Commitments from the meeting, with owner, deadline and source transcript reference."
        action={
          <div className="flex items-center gap-2">
            <Badge tone="neutral">{items.length}</Badge>
            {onExportMarkdown ? (
              <Button size="sm" variant="secondary" onClick={onExportMarkdown}>
                Export MoM
              </Button>
            ) : null}
          </div>
        }
      />
      <CardBody className="p-0">
        <Table caption="Action items: task, owner, deadline, status and source segment reference">
          <TableHead>
            <TableRow>
              <Th>Task</Th>
              <Th>Owner</Th>
              <Th>Deadline</Th>
              <Th>Status</Th>
              <Th align="right">Confidence</Th>
              <Th>Source transcript</Th>
            </TableRow>
          </TableHead>
          <TableBody>
            {items.map((item, index) => (
              <TableRow key={`${item.source_segment_ids.join("-")}-${index}`}>
                <Td className="max-w-[26rem] whitespace-normal">
                  <p className="text-sm text-ink">{item.task}</p>
                </Td>
                <Td className="text-muted flex items-center gap-2">
                  <User className="size-3.5" aria-hidden="true" />
                  {item.owner ?? "Unassigned"}
                </Td>
                <Td className="text-muted">
                  {item.deadline ? (
                    <>
                      <Clock3 className="size-3.5 mr-1.5" aria-hidden="true" />
                      {item.deadline}
                    </>
                  ) : (
                    "No deadline"
                  )}
                </Td>
                <Td>
                  <Badge tone={STATUS_TONE[item.status] ?? "neutral"}>
                    {item.status}
                  </Badge>
                </Td>
                <Td align="right" className="tabular-nums text-muted">
                  {item.confidence !== null ? `${Math.round(item.confidence * 100)}%` : "—"}
                </Td>
                <Td>
                  <SegmentRefs ids={item.source_segment_ids} />
                </Td>
              </TableRow>
            ))}
          </TableBody>
        </Table>
      </CardBody>
    </Card>
  );
}
