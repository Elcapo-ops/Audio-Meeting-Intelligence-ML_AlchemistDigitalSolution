"use client";

import {
  CheckCircle2,
  FileAudio,
  Info,
  RotateCcw,
  Settings2,
  UploadCloud,
  Wand2,
  X,
} from "lucide-react";
import Link from "next/link";
import { useEffect, useRef, useState, type DragEvent } from "react";

import { Alert } from "@/components/ui/Alert";
import { Badge } from "@/components/ui/Badge";
import { Button, ButtonLink } from "@/components/ui/Button";
import { Card, CardBody, CardHeader } from "@/components/ui/Card";
import { Field, Input, Textarea } from "@/components/ui/Field";
import { PageHeader } from "@/components/ui/PageHeader";
import { ProcessingTimeline } from "@/components/ui/ProcessingTimeline";
import { ProgressBar } from "@/components/ui/ProgressBar";
import { StatusBadge } from "@/components/ui/StatusBadge";
import { ApiError } from "@/lib/api/client";
import { meetingsApi } from "@/lib/api/endpoints";
import { errorHint, errorMessage } from "@/lib/errors";
import { formatBytes, meetingName, shortId, stageLabel } from "@/lib/format";
import { isActiveStatus, PROCESSING_PHASES } from "@/lib/processing";
import type { AnalyzeResponse, MeetingStatusResponse } from "@/types/api";

const ACCEPTED_EXTENSIONS = [".mp3", ".wav", ".m4a"];
const MAX_UPLOAD_MB = 500;
const SAMPLE_URL = "/samples/strategy-sync.wav";
const SAMPLE_FILENAME = "quarterly-planning-sample.wav";
const POLL_INTERVAL_MS = 3000;

type Phase = "idle" | "uploading" | "processing";

function validateFile(file: File): string | null {
  const extension = `.${file.name.split(".").pop()?.toLowerCase() ?? ""}`;
  if (!ACCEPTED_EXTENSIONS.includes(extension)) {
    return "Unsupported format. Upload an MP3, WAV or M4A recording.";
  }
  if (file.size === 0) return "That file is empty.";
  if (file.size > MAX_UPLOAD_MB * 1024 * 1024) {
    return `The file is larger than the ${MAX_UPLOAD_MB} MB limit.`;
  }
  return null;
}

export default function UploadPage() {
  const [file, setFile] = useState<File | null>(null);
  const [title, setTitle] = useState("");
  const [description, setDescription] = useState("");
  const [phase, setPhase] = useState<Phase>("idle");
  const [progress, setProgress] = useState(0);
  const [fileError, setFileError] = useState<string | null>(null);
  const [submitError, setSubmitError] = useState<{
    message: string;
    hint?: string;
    retryable: boolean;
  } | null>(null);
  const [result, setResult] = useState<AnalyzeResponse | null>(null);
  const [status, setStatus] = useState<MeetingStatusResponse | null>(null);
  const [statusError, setStatusError] = useState<string | null>(null);
  const [sampleLoading, setSampleLoading] = useState(false);
  const [dragging, setDragging] = useState(false);
  const inputRef = useRef<HTMLInputElement>(null);
  const abortRef = useRef<AbortController | null>(null);

  useEffect(() => () => abortRef.current?.abort(), []);

  // Poll the real status endpoint until the pipeline reaches a terminal state.
  useEffect(() => {
    if (!result) return;
    let cancelled = false;
    let timer: ReturnType<typeof setTimeout> | undefined;

    const check = async () => {
      try {
        const next = await meetingsApi.status(result.meeting_id);
        if (cancelled) return;
        setStatus(next);
        setStatusError(null);
        if (isActiveStatus(next.status)) timer = setTimeout(check, POLL_INTERVAL_MS);
      } catch (cause) {
        if (cancelled) return;
        setStatusError(errorMessage(cause));
        // Keep trying; a transient poll failure should not strand the page.
        timer = setTimeout(check, 5000);
      }
    };

    void check();
    return () => {
      cancelled = true;
      if (timer) clearTimeout(timer);
    };
  }, [result]);

  function chooseFile(next: File | null) {
    setFileError(null);
    setSubmitError(null);
    setProgress(0);
    if (!next) {
      setFile(null);
      return;
    }
    const validationError = validateFile(next);
    if (validationError) {
      setFile(null);
      setFileError(validationError);
      if (inputRef.current) inputRef.current.value = "";
      return;
    }
    setFile(next);
  }

  function onDrop(event: DragEvent<HTMLLabelElement>) {
    event.preventDefault();
    setDragging(false);
    if (phase === "uploading") return;
    chooseFile(event.dataTransfer.files?.[0] ?? null);
  }

  async function loadSample() {
    setSampleLoading(true);
    setFileError(null);
    setSubmitError(null);
    try {
      const response = await fetch(SAMPLE_URL);
      if (!response.ok) {
        throw new Error(`Sample returned HTTP ${response.status}`);
      }
      const blob = await response.blob();
      const sample = new File([blob], SAMPLE_FILENAME, {
        type: blob.type || "audio/wav",
      });
      chooseFile(sample);
      if (!title.trim()) setTitle("Quarterly planning review");
      if (!description.trim()) {
        setDescription(
          "Sample meeting used to test upload, transcription and meeting history.",
        );
      }
    } catch {
      setFileError(
        "The sample recording could not be loaded. Check that the dashboard is running and try again.",
      );
    } finally {
      setSampleLoading(false);
    }
  }

  async function submit() {
    if (!file || phase === "uploading") return;

    const controller = new AbortController();
    abortRef.current = controller;
    setPhase("uploading");
    setProgress(0);
    setSubmitError(null);
    setFileError(null);
    setResult(null);
    setStatus(null);
    setStatusError(null);

    try {
      const response = await meetingsApi.analyze(file, {
        title,
        description,
        signal: controller.signal,
        onProgress: setProgress,
      });
      setResult(response);
      setPhase("processing");
    } catch (cause) {
      if (cause instanceof ApiError && cause.code === "aborted") {
        setPhase("idle");
        setProgress(0);
        return;
      }
      const status = cause instanceof ApiError ? cause.status : 0;
      const retryable = status === 0 || status === 408 || status === 429 || status >= 500;
      const message = errorMessage(cause).replace(
        /\s*Details:\s*(?:[A-Za-z]:\\|\/)[^\n]*/i,
        "",
      );
      setSubmitError({ message, hint: errorHint(cause), retryable });
      setPhase("idle");
    } finally {
      abortRef.current = null;
    }
  }

  function cancelUpload() {
    abortRef.current?.abort();
    setPhase("idle");
    setProgress(0);
  }

  function resetAll() {
    setFile(null);
    setTitle("");
    setDescription("");
    setPhase("idle");
    setProgress(0);
    setFileError(null);
    setSubmitError(null);
    setResult(null);
    setStatus(null);
    setStatusError(null);
    if (inputRef.current) inputRef.current.value = "";
  }

  const accepted = phase === "processing" && result !== null;
  const statusValue = status?.status ?? result?.status ?? "queued";
  const stage = status?.stage ?? "uploaded";
  const liveProgress = status?.progress ?? 0;
  const displayName =
    title.trim() || (file ? meetingName(file.name, null) : "Untitled meeting");

  return (
    <div className="space-y-6">
      <PageHeader
        eyebrow="New recording"
        title="Upload a meeting recording"
        description="Add an audio file to the workspace. It is validated and stored, then transcribed and analysed by the background pipeline."
        actions={
          <ButtonLink href="/meetings" variant="secondary" size="sm">
            View meetings
          </ButtonLink>
        }
      />

      <div className="grid gap-6 xl:grid-cols-[minmax(0,1.6fr)_minmax(0,1fr)]">
        <Card>
          <CardHeader
            title={accepted ? "Processing" : "Recording details"}
            description={
              accepted
                ? "Live status from the pipeline. This page updates automatically."
                : "MP3, WAV or M4A up to 500 MB."
            }
            action={accepted ? <StatusBadge status={statusValue} /> : undefined}
          />

          <CardBody className="space-y-5">
            {accepted && result ? (
              <div className="space-y-5">
                {result.duplicate ? (
                  <Alert tone="info" title="This recording is already queued">
                    Identical audio is already being processed, so the existing meeting was
                    reused instead of creating a duplicate.
                  </Alert>
                ) : null}

                <div className="rounded-xl border border-line bg-surface-muted/50 px-4 py-3">
                  <p className="truncate text-sm font-semibold text-ink">{displayName}</p>
                  <p className="mt-0.5 text-xs text-muted">
                    {file ? `${file.name} · ${formatBytes(file.size)} · ` : null}
                    Meeting {shortId(result.meeting_id)}
                  </p>
                  {description.trim() ? (
                    <p className="mt-2 line-clamp-2 text-xs leading-relaxed text-muted">
                      {description.trim()}
                    </p>
                  ) : null}
                </div>

                <div className="space-y-2">
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <p className="text-sm font-semibold text-ink">
                      {statusValue === "completed"
                        ? "Analysis complete"
                        : statusValue === "failed"
                          ? "Processing stopped"
                          : stageLabel(stage)}
                    </p>
                    <Badge tone={statusValue === "failed" ? "danger" : "accent"}>
                      {statusValue === "completed" ? "100%" : `${liveProgress}% complete`}
                    </Badge>
                  </div>
                  <ProgressBar
                    value={statusValue === "completed" ? 100 : liveProgress}
                    label="Processing progress"
                    showValue
                  />
                  <p className="text-xs text-muted" aria-live="polite">
                    {isActiveStatus(statusValue)
                      ? "This page refreshes automatically every few seconds. You can also follow progress from the meeting page."
                      : "Processing has finished. Open the meeting to review the transcript and minutes."}
                  </p>
                </div>

                <ProcessingTimeline status={statusValue} stage={stage} />

                {statusError ? (
                  <Alert tone="warning" title="Status update delayed">
                    {statusError} The page will keep retrying.
                  </Alert>
                ) : null}

                {statusValue === "failed" ? (
                  <Alert tone="error" title="Processing failed">
                    <p>
                      {status?.error ??
                        "The pipeline stopped before the meeting could be analysed."}
                    </p>
                    <p className="mt-1 text-xs">
                      {status?.attempts
                        ? `${status.attempts} attempt${status.attempts === 1 ? "" : "s"} made. `
                        : ""}
                      You can retry the upload with the same recording.
                    </p>
                    <div className="mt-3 flex flex-wrap gap-2">
                      {file ? (
                        <Button size="sm" variant="secondary" onClick={submit}>
                          <RotateCcw aria-hidden="true" className="size-3.5" />
                          Retry upload
                        </Button>
                      ) : null}
                      <ButtonLink href="/upload" variant="ghost" size="sm">
                        Start a new upload
                      </ButtonLink>
                    </div>
                  </Alert>
                ) : null}

                {statusValue === "completed" ? (
                  <Alert tone="success" title="Meeting ready">
                    The transcript, speakers, decisions and action items are available in the
                    meeting workspace.
                  </Alert>
                ) : null}

                <div className="flex flex-wrap gap-2 border-t border-line pt-4">
                  <ButtonLink href={`/meetings/${result.meeting_id}`}>
                    Open meeting
                  </ButtonLink>
                  <Button variant="secondary" onClick={resetAll}>
                    Upload another
                  </Button>
                </div>
              </div>
            ) : (
              <>
                <div className="space-y-3">
                  <label
                    htmlFor="recording-file"
                    onDragOver={(event) => {
                      event.preventDefault();
                      if (phase !== "uploading") setDragging(true);
                    }}
                    onDragLeave={() => setDragging(false)}
                    onDrop={onDrop}
                    className={`flex cursor-pointer flex-col items-center justify-center rounded-xl border-2 border-dashed px-6 py-10 text-center transition-colors focus-within:border-accent focus-within:ring-2 focus-within:ring-accent/30 ${
                      phase === "uploading"
                        ? "pointer-events-none border-line bg-surface-muted/40 opacity-60"
                        : dragging
                          ? "border-accent bg-accent-soft"
                          : "border-line-strong bg-surface-muted/40 hover:border-accent hover:bg-accent-soft/40"
                    }`}
                  >
                    <span className="grid size-12 place-items-center rounded-xl bg-surface text-accent shadow-card">
                      {file ? (
                        <FileAudio aria-hidden="true" className="size-6" />
                      ) : (
                        <UploadCloud aria-hidden="true" className="size-6" />
                      )}
                    </span>
                    <span className="mt-3 text-sm font-semibold text-ink">
                      {file ? file.name : "Drop an audio file here, or browse"}
                    </span>
                    <span className="mt-1 text-xs text-muted">
                      {file
                        ? `${formatBytes(file.size)} · ready to upload`
                        : `MP3, WAV or M4A · up to ${MAX_UPLOAD_MB} MB`}
                    </span>
                    <input
                      ref={inputRef}
                      id="recording-file"
                      type="file"
                      accept={ACCEPTED_EXTENSIONS.join(",")}
                      className="sr-only"
                      disabled={phase === "uploading"}
                      onChange={(event) => chooseFile(event.target.files?.[0] ?? null)}
                    />
                  </label>

                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <p className="text-xs text-muted">
                      No recording handy? The sample is a real audio file uploaded through the
                      API.
                    </p>
                    <Button
                      variant="secondary"
                      size="sm"
                      onClick={loadSample}
                      loading={sampleLoading}
                      disabled={phase === "uploading" || sampleLoading}
                    >
                      {!sampleLoading ? (
                        <Wand2 aria-hidden="true" className="size-3.5" />
                      ) : null}
                      Use sample recording
                    </Button>
                  </div>
                </div>

                {file ? (
                  <div className="flex items-center justify-between gap-3 rounded-lg border border-line bg-surface px-3 py-2 text-sm">
                    <span className="min-w-0 truncate text-muted">
                      {file.name} · {formatBytes(file.size)}
                    </span>
                    <button
                      type="button"
                      onClick={() => {
                        chooseFile(null);
                        if (inputRef.current) inputRef.current.value = "";
                      }}
                      disabled={phase === "uploading"}
                      aria-label="Remove selected file"
                      className="rounded-md p-1 text-faint hover:bg-surface-muted hover:text-ink disabled:pointer-events-none disabled:opacity-50"
                    >
                      <X aria-hidden="true" className="size-4" />
                    </button>
                  </div>
                ) : null}

                {fileError ? (
                  <Alert tone="error" title="File not accepted">
                    {fileError}
                  </Alert>
                ) : null}

                <Field
                  label="Recording title"
                  htmlFor="meeting-title"
                  optional
                  hint="Shown in the library instead of the filename."
                >
                  <Input
                    id="meeting-title"
                    value={title}
                    maxLength={200}
                    onChange={(event) => setTitle(event.target.value)}
                    placeholder="e.g. Weekly product sync"
                    disabled={phase === "uploading"}
                    aria-describedby="meeting-title-hint"
                  />
                </Field>

                <Field
                  label="Meeting description"
                  htmlFor="meeting-description"
                  optional
                  hint={`${description.length}/1000 characters. Optional context for this recording.`}
                >
                  <Textarea
                    id="meeting-description"
                    value={description}
                    maxLength={1000}
                    rows={3}
                    onChange={(event) => setDescription(event.target.value)}
                    placeholder="Agenda, attendees or anything worth remembering about this meeting…"
                    disabled={phase === "uploading"}
                    aria-describedby="meeting-description-hint"
                  />
                </Field>

                {submitError ? (
                  <Alert
                    tone="error"
                    title={submitError.retryable ? "Upload failed" : "Recording rejected"}
                  >
                    <p>{submitError.message}</p>
                    {submitError.hint ? (
                      <p className="mt-1 font-mono text-xs">{submitError.hint}</p>
                    ) : null}
                    <div className="mt-3 flex flex-wrap gap-2">
                      {submitError.retryable ? (
                        <Button
                          variant="secondary"
                          size="sm"
                          onClick={submit}
                          disabled={!file || phase === "uploading"}
                        >
                          <RotateCcw aria-hidden="true" className="size-3.5" />
                          Retry upload
                        </Button>
                      ) : (
                        <Button
                          variant="secondary"
                          size="sm"
                          onClick={() => {
                            chooseFile(null);
                            inputRef.current?.click();
                          }}
                        >
                          Choose another file
                        </Button>
                      )}
                      <Link href="/settings" className="self-center text-xs font-semibold underline">
                        API settings
                      </Link>
                    </div>
                  </Alert>
                ) : null}

                {phase === "uploading" ? (
                  <div className="space-y-2">
                    <ProgressBar
                      value={progress}
                      label={progress < 100 ? "Uploading recording" : "Validating and queueing"}
                      showValue
                    />
                    <div className="flex flex-wrap items-center justify-between gap-2">
                      <p className="text-xs text-muted" aria-live="polite">
                        Keep this tab open until the upload finishes. Analysis continues in the
                        background afterwards.
                      </p>
                      <Button variant="ghost" size="sm" onClick={cancelUpload}>
                        Cancel upload
                      </Button>
                    </div>
                  </div>
                ) : null}

                <div className="flex flex-wrap items-center gap-2 border-t border-line pt-4">
                  <Button
                    onClick={submit}
                    disabled={!file || phase === "uploading"}
                    loading={phase === "uploading"}
                  >
                    {!file || phase !== "uploading" ? (
                      <UploadCloud aria-hidden="true" className="size-4" />
                    ) : null}
                    {phase === "uploading" ? "Uploading…" : "Upload and analyse"}
                  </Button>
                  <Button
                    variant="ghost"
                    disabled={
                      phase === "uploading" ||
                      (!file && !title && !description && !fileError && !submitError)
                    }
                    onClick={resetAll}
                  >
                    Reset
                  </Button>
                </div>
              </>
            )}
          </CardBody>
        </Card>

        <div className="space-y-6">
          <Card>
            <CardHeader
              title="Processing stages"
              description="Exactly what the backend reports while the pipeline runs."
            />
            <CardBody>
              <ol className="space-y-2.5">
                {PROCESSING_PHASES.map((step, index) => (
                  <li key={step.key} className="flex gap-3 text-sm">
                    <span className="grid size-6 shrink-0 place-items-center rounded-full bg-accent-soft text-xs font-semibold text-accent">
                      {index + 1}
                    </span>
                    <span className="min-w-0">
                      <span className="block font-medium text-ink">{step.label}</span>
                      <span className="block text-xs leading-relaxed text-muted">
                        {step.description}
                      </span>
                    </span>
                  </li>
                ))}
              </ol>
              <p className="mt-4 flex items-start gap-2 rounded-lg bg-surface-muted px-3 py-2 text-xs leading-relaxed text-muted">
                <Info aria-hidden="true" className="mt-0.5 size-4 shrink-0" />
                Failed jobs report the exact error and can be retried by uploading the same
                recording again.
              </p>
            </CardBody>
          </Card>

          <Card>
            <CardHeader title="Requirements" />
            <CardBody className="space-y-2 text-sm text-muted">
              <p className="flex items-center gap-2">
                <CheckCircle2 aria-hidden="true" className="size-4 text-ok" />
                MP3, WAV or M4A container
              </p>
              <p className="flex items-center gap-2">
                <CheckCircle2 aria-hidden="true" className="size-4 text-ok" />
                At least one second of clear speech
              </p>
              <p className="flex items-center gap-2">
                <CheckCircle2 aria-hidden="true" className="size-4 text-ok" />
                Under {MAX_UPLOAD_MB} MB
              </p>
              <Link
                href="/settings"
                className="mt-3 inline-flex items-center gap-1.5 text-xs font-semibold text-accent hover:text-accent-hover"
              >
                <Settings2 aria-hidden="true" className="size-3.5" />
                Check API connection
              </Link>
            </CardBody>
          </Card>
        </div>
      </div>
    </div>
  );
}
