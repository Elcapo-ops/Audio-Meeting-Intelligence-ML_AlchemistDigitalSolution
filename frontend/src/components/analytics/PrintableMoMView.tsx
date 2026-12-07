"use client";

import { formatDateTime, formatDuration } from "@/lib/format";
import type { ComputedMeeting } from "@/lib/analytics/calculations";
import type { MeetingDetailResponse } from "@/types/api";

interface PrintableMoMViewProps {
  meeting: ComputedMeeting;
  detail: MeetingDetailResponse;
}

function speakerName(speakerId: string | null, speakers: { speaker_id: string; speaker_name: string | null }[]): string {
  if (!speakerId) return "Unknown speaker";
  const match = speakers.find((s) => s.speaker_id === speakerId);
  return (match && match.speaker_name) ? match.speaker_name : match ? match.speaker_id : "Unknown speaker";
}

function formatConfidence(value: number | null): string {
  if (value === null || value === undefined) return "—";
  return `${Math.round(value * 100)}%`;
}

export function PrintableMoMView({ meeting, detail }: PrintableMoMViewProps) {
  const {
    title, filename, durationSeconds, wordCount, speakerCount,
    unattributedSegmentCount, segmentCount, speakers, sentiment,
    summary, decisions, actionItems, questions, blockers,
    unresolvedIssues,     followUpRecommendations,
  } = meeting;

  const allQuestionsAndBlockers = [...questions, ...blockers];

  const discussionPoints = detail.transcript.filter(
    (segment) => segment.intent_label && segment.intent_label.trim().length > 0,
  );

  return (
    <div className="max-w-[720px] mx-auto p-6 text-ink" data-printable>
      <header className="mb-8 border-b-2 border-navy pb-4">
        <h1 className="text-2xl font-bold text-navy tracking-tight">Minutes of Meeting</h1>
        <p className="mt-1 text-sm text-muted">
          {meetingName(title, filename)} &nbsp;·&nbsp; Meeting ID&nbsp;
          {meeting.meetingId}
        </p>
      </header>

      <div className="mb-6 space-y-2 text-sm">
        <p><span className="font-semibold text-muted">Status:</span> {meeting.status}</p>
        <p><span className="font-semibold text-muted">Exported:</span> {new Date().toLocaleString()}</p>
        <p><span className="font-semibold text-muted">Duration:</span> {formatDuration(durationSeconds)}</p>
        <p><span className="font-semibold text-muted">Word count:</span> {wordCount}</p>
        <p><span className="font-semibold text-muted">Transcript segments:</span> {segmentCount}</p>
        <p><span className="font-semibold text-muted">Detected speakers:</span> {speakerCount}</p>
        {unattributedSegmentCount > 0 && (
          <p><span className="font-semibold text-muted">Unattributed segments:</span> {unattributedSegmentCount}</p>
        )}
      </div>

      <section className="mb-6">
        <h2 className="text-lg font-semibold text-navy mb-2 border-b border-line pb-1">Sentiment</h2>
        <div className="text-sm space-y-1">
          {sentiment.analysedSegments > 0 ? (
            <>
              <p><span className="font-semibold text-muted">Analysed segments:</span> {sentiment.analysedSegments}</p>
              {Object.entries(sentiment.counts).map(([label, count]) => (
                <p key={label} className="pl-4">
                  <span className="font-semibold text-muted">{capitalize(label)}:</span>{" "}
                  {count}
                </p>
              ))}
              {sentiment.modelVersion && (
                <p className="pl-4"><span className="font-semibold text-muted">Model:</span> {sentiment.modelVersion}</p>
              )}
            </>
          ) : (
            <p className="text-muted">No sentiment analysis available for this meeting.</p>
          )}
        </div>
      </section>

      <section className="mb-6">
        <h2 className="text-lg font-semibold text-navy mb-2 border-b border-line pb-1">Speakers and talk time</h2>
        {speakers.length > 0 ? (
          <table className="w-full text-sm border-collapse border border-line">
            <thead>
              <tr className="border-b border-line text-left text-xs text-muted">
                <th className="p-2">Speaker</th>
                <th className="p-2 text-right">Talk time</th>
                <th className="p-2 text-right">Share</th>
                <th className="p-2 text-right">Turns</th>
                <th className="p-2 text-right">Words</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-line">
              {speakers.map((speaker) => (
                <tr key={speaker.speaker_id}>
                  <td className="p-2">{speakerName(speaker.speaker_id, speakers)}</td>
                  <td className="p-2 text-right tabular-nums">{formatDuration(speaker.speaking_time_s)}</td>
                  <td className="p-2 text-right tabular-nums text-muted">{speaker.share_percent}%</td>
                  <td className="p-2 text-right tabular-nums">{speaker.turnCount}</td>
                  <td className="p-2 text-right tabular-nums">{speaker.wordCount}</td>
                </tr>
              ))}
            </tbody>
          </table>
        ) : (
          <p className="text-muted">No speaker attribution available.</p>
        )}
      </section>

      <section className="mb-6">
        <h2 className="text-lg font-semibold text-navy mb-2 border-b border-line pb-1">Executive summary</h2>
        {summary && summary.text.trim().length > 0 ? (
          <div className="text-sm leading-relaxed whitespace-pre-line">{summary.text}</div>
        ) : (
          <p className="text-muted">No executive summary was generated.</p>
        )}
      </section>

      <section className="mb-6">
        <h2 className="text-lg font-semibold text-navy mb-2 border-b border-line pb-1">Key discussion points</h2>
        {discussionPoints.length > 0 ? (
          <ul className="text-sm space-y-2 list-disc pl-5">
            {discussionPoints.map((segment) => (
              <li key={segment.segment_id} className="leading-relaxed">
                {segment.text}
              </li>
            ))}
          </ul>
        ) : (
          <p className="text-muted">No discussion points were detected.</p>
        )}
      </section>

      <section className="mb-6">
        <h2 className="text-lg font-semibold text-navy mb-2 border-b border-line pb-1">Decisions</h2>
        {decisions.length > 0 ? (
          <ul className="text-sm space-y-2 list-disc pl-5">
            {decisions.map((decision) => (
              <li key={decision.source_segment_ids.join("-")} className="leading-relaxed">
                {decision.decision}
                <br />
                <span className="text-xs text-muted">
                  Speaker: {speakerName(decision.speaker, speakers)} · source segments: {decision.source_segment_ids.join(", ") || "none"}
                </span>
              </li>
            ))}
          </ul>
        ) : (
          <p className="text-muted">No confirmed decisions were detected.</p>
        )}
      </section>

      <section className="mb-6">
        <h2 className="text-lg font-semibold text-navy mb-2 border-b border-line pb-1">Action items</h2>
        {actionItems.length > 0 ? (
          <table className="w-full text-sm border-collapse border border-line">
            <thead>
              <tr className="border-b border-line text-left text-xs text-muted">
                <th className="p-2">Task</th>
                <th className="p-2">Owner</th>
                <th className="p-2">Deadline</th>
                <th className="p-2">Status</th>
                <th className="p-2 text-right">Source segments</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-line">
              {actionItems.map((item) => (
                <tr key={item.source_segment_ids.join("-")}>
                  <td className="p-2">{item.task}</td>
                  <td className="p-2">{item.owner ?? "Unassigned"}</td>
                  <td className="p-2">{item.deadline ?? "No deadline"}</td>
                  <td className="p-2">{item.status}</td>
                  <td className="p-2 text-right text-xs text-muted font-mono">{item.source_segment_ids.join(", ") || "none"}</td>
                </tr>
              ))}
            </tbody>
          </table>
        ) : (
          <p className="text-muted">No action items were captured.</p>
        )}
      </section>

      <section className="mb-6">
        <h2 className="text-lg font-semibold text-navy mb-2 border-b border-line pb-1">Questions and blockers</h2>
        {allQuestionsAndBlockers.length > 0 ? (
          <ul className="text-sm space-y-2 list-disc pl-5">
            {allQuestionsAndBlockers.map((item) => (
              <li key={item.source_segment_ids.join("-")} className="leading-relaxed">
                [{item.kind}] {item.text}
                <br />
                <span className="text-xs text-muted">
                  Speaker: {speakerName(item.speaker, speakers)} · source segments: {item.source_segment_ids.join(", ") || "none"}
                </span>
              </li>
            ))}
          </ul>
        ) : (
          <p className="text-muted">No questions or blockers were raised.</p>
        )}
      </section>

      <section className="mb-6">
        <h2 className="text-lg font-semibold text-navy mb-2 border-b border-line pb-1">Unresolved issues</h2>
        {unresolvedIssues.length > 0 ? (
          <ul className="text-sm space-y-2 list-disc pl-5">
            {unresolvedIssues.map((issue) => (
              <li key={issue.source_segment_ids.join("-")} className="leading-relaxed">
                {issue.issue}
                <br />
                <span className="text-xs text-muted">
                  Speaker: {speakerName(issue.speaker, speakers)} · source segments: {issue.source_segment_ids.join(", ") || "none"}
                </span>
              </li>
            ))}
          </ul>
        ) : (
          <p className="text-muted">No unresolved issues were recorded.</p>
        )}
      </section>

      <section className="mb-6">
        <h2 className="text-lg font-semibold text-navy mb-2 border-b border-line pb-1">Source transcript</h2>
        {detail.transcript.length > 0 ? (
          <table className="w-full text-sm border-collapse border border-line">
            <thead>
              <tr className="border-b border-line text-left text-xs text-muted">
                <th className="p-2">Time</th>
                <th className="p-2">Speaker</th>
                <th className="p-2">Segment</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-line">
              {detail.transcript.map((segment) => (
                <tr key={segment.segment_id}>
                  <td className="p-2 font-mono text-xs tabular-nums">{formatTime(segment.start_time)}</td>
                  <td className="p-2">{speakerName(segment.speaker_id, speakers)}</td>
                  <td className="p-2 whitespace-pre-wrap">{segment.text}</td>
                </tr>
              ))}
            </tbody>
          </table>
        ) : (
          <p className="text-muted">No transcript available.</p>
        )}
      </section>

      <footer className="mt-8 pt-4 border-t border-line text-xs text-muted">
        Generated from the Smart Audio Meeting Intelligence pipeline. All content is derived from the
        meeting's processed transcript and analysis — nothing is simulated.
      </footer>

      <style>{`
        @media print {
          body { -webkit-print-color-adjust: exact; print-color-adjust: exact; }
          [data-printable] { width: 100%; max-width: none; padding: 0; }
          header, section, footer { break-inside: avoid; }
        }
      `}</style>
    </div>
  );
}

function capitalize(value: string): string {
  return value.charAt(0).toUpperCase() + value.slice(1);
}

function meetingName(title: string | null, filename: string): string {
  return (
    title?.trim() ||
    filename.replace(/\.[^.]+$/, "").replace(/[_-]+/g, " ") ||
    "Untitled meeting"
  );
}

function formatTime(seconds: number): string {
  const safe = Math.max(0, Math.floor(seconds));
  const minutes = Math.floor(safe / 60);
  const remainder = safe % 60;
  return `${String(minutes).padStart(2, "0")}:${String(remainder).padStart(2, "0")}`;
}
