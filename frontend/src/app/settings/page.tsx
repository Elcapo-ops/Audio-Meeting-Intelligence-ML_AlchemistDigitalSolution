"use client";

import { CheckCircle2, Eye, EyeOff, PlugZap, RotateCcw, Save } from "lucide-react";
import { useEffect, useState } from "react";

import { Alert, type AlertTone } from "@/components/ui/Alert";
import { Avatar } from "@/components/ui/Avatar";
import { Button } from "@/components/ui/Button";
import { Card, CardBody, CardHeader } from "@/components/ui/Card";
import { Field, Input, Select } from "@/components/ui/Field";
import { PageHeader } from "@/components/ui/PageHeader";
import { Spinner } from "@/components/ui/Spinner";
import {
  DEFAULT_SETTINGS,
  PAGE_SIZE_OPTIONS,
  loadRuntimeSettings,
  resetRuntimeSettings,
  saveRuntimeSettings,
  validateApiBaseUrl,
  type RuntimeSettings,
} from "@/lib/settings";

interface TestResult {
  tone: AlertTone;
  title: string;
  message: string;
}

export default function SettingsPage() {
  const [form, setForm] = useState<RuntimeSettings>(DEFAULT_SETTINGS);
  const [baseline, setBaseline] = useState<RuntimeSettings>(DEFAULT_SETTINGS);
  const [showKey, setShowKey] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [testing, setTesting] = useState(false);
  const [testResult, setTestResult] = useState<TestResult | null>(null);

  useEffect(() => {
    const stored = loadRuntimeSettings();
    setForm(stored);
    setBaseline(stored);
  }, []);

  function update<K extends keyof RuntimeSettings>(key: K, value: RuntimeSettings[K]) {
    setForm((current) => ({ ...current, [key]: value }));
    setNotice(null);
    setError(null);
  }

  function save() {
    const urlError = validateApiBaseUrl(form.apiBaseUrl);
    if (urlError) {
      setError(urlError);
      return;
    }
    if (!form.displayName.trim()) {
      setError("Enter a display name for the profile area.");
      return;
    }

    const persisted = saveRuntimeSettings(form);
    setForm(persisted);
    setBaseline(persisted);
    setError(null);
    setNotice("Settings saved. New API requests use these values immediately.");
  }

  function reset() {
    const defaults = resetRuntimeSettings();
    setForm(defaults);
    setBaseline(defaults);
    setError(null);
    setTestResult(null);
    setNotice("Settings reset to defaults.");
  }

  async function testConnection() {
    const urlError = validateApiBaseUrl(form.apiBaseUrl);
    if (urlError) {
      setError(urlError);
      return;
    }

    setTesting(true);
    setTestResult(null);
    const controller = new AbortController();
    const timer = setTimeout(() => controller.abort(), 8000);

    try {
      const base = form.apiBaseUrl.trim().replace(/\/+$/, "");
      const response = await fetch(`${base}/healthz`, {
        headers: {
          Accept: "application/json",
          ...(form.apiKey ? { "X-API-Key": form.apiKey } : {}),
        },
        signal: controller.signal,
        cache: "no-store",
      });

      if (response.status === 401) {
        setTestResult({
          tone: "error",
          title: "Authentication failed",
          message: "The API is reachable but rejected the API key.",
        });
        return;
      }
      if (!response.ok) {
        setTestResult({
          tone: "error",
          title: "API responded with an error",
          message: `HTTP ${response.status} ${response.statusText}`,
        });
        return;
      }

      const body = (await response.json()) as {
        service?: string;
        version?: string;
        environment?: string;
      };
      setTestResult({
        tone: "success",
        title: "Connected",
        message: `${body.service ?? "API"} v${body.version ?? "?"} · ${body.environment ?? "unknown environment"}`,
      });
    } catch {
      setTestResult({
        tone: "error",
        title: "Could not reach the API",
        message: `No response from ${form.apiBaseUrl}. Start the FastAPI backend and try again.`,
      });
    } finally {
      clearTimeout(timer);
      setTesting(false);
    }
  }

  const dirty = JSON.stringify(form) !== JSON.stringify(baseline);

  return (
    <div className="space-y-6">
      <PageHeader
        eyebrow="Workspace"
        title="Settings"
        description="Profile identity and the connection this dashboard uses. Preferences are stored in this browser only."
      />

      {notice ? (
        <Alert tone="success" title="Saved">
          {notice}
        </Alert>
      ) : null}

      {error ? (
        <Alert tone="error" title="Cannot save settings">
          {error}
        </Alert>
      ) : null}

      <div className="grid gap-6 xl:grid-cols-[minmax(0,1.4fr)_minmax(0,1fr)]">
        <div className="space-y-6">
          <Card>
            <CardHeader
              title="Profile"
              description="Used in the sidebar and the top-level workspace identity."
            />
            <CardBody className="space-y-5">
              <div className="flex items-center gap-4">
                <Avatar name={form.displayName} className="size-12 text-sm" />
                <div>
                  <p className="text-sm font-semibold text-ink">
                    {form.displayName || "Workspace admin"}
                  </p>
                  <p className="text-xs text-muted">Local workspace profile</p>
                </div>
              </div>
              <Field
                label="Display name"
                htmlFor="display-name"
                hint="Shown in the sidebar profile card."
              >
                <Input
                  id="display-name"
                  value={form.displayName}
                  maxLength={80}
                  onChange={(event) => update("displayName", event.target.value)}
                  placeholder="Your name"
                />
              </Field>
            </CardBody>
          </Card>

          <Card>
            <CardHeader
              title="API connection"
              description="The dashboard talks to the FastAPI service directly from this browser."
            />
            <CardBody className="space-y-5">
              <Field
                label="API base URL"
                htmlFor="api-base-url"
                hint="Absolute URL without a trailing slash, e.g. http://127.0.0.1:8000."
              >
                <Input
                  id="api-base-url"
                  type="url"
                  inputMode="url"
                  value={form.apiBaseUrl}
                  onChange={(event) => update("apiBaseUrl", event.target.value)}
                  placeholder="http://127.0.0.1:8000"
                  autoComplete="url"
                />
              </Field>

              <Field
                label="API key"
                htmlFor="api-key"
                optional
                hint="Required only when the backend sets SAMCI_API_KEY. Stored in this browser and sent as X-API-Key."
              >
                <div className="relative">
                  <Input
                    id="api-key"
                    type={showKey ? "text" : "password"}
                    value={form.apiKey}
                    onChange={(event) => update("apiKey", event.target.value)}
                    placeholder="Not configured"
                    autoComplete="off"
                    className="pr-10"
                  />
                  <button
                    type="button"
                    onClick={() => setShowKey((current) => !current)}
                    aria-label={showKey ? "Hide API key" : "Show API key"}
                    aria-pressed={showKey}
                    className="absolute top-1/2 right-2 -translate-y-1/2 rounded-md p-1.5 text-faint hover:bg-surface-muted hover:text-ink"
                  >
                    {showKey ? (
                      <EyeOff aria-hidden="true" className="size-4" />
                    ) : (
                      <Eye aria-hidden="true" className="size-4" />
                    )}
                  </button>
                </div>
              </Field>

              <Field
                label="Meetings per page"
                htmlFor="page-size"
                hint="Used by the meetings library pagination."
              >
                <Select
                  id="page-size"
                  value={form.pageSize}
                  onChange={(event) => update("pageSize", Number(event.target.value))}
                  className="w-40"
                >
                  {PAGE_SIZE_OPTIONS.map((size) => (
                    <option key={size} value={size}>
                      {size} meetings
                    </option>
                  ))}
                </Select>
              </Field>

              <div className="flex flex-wrap items-center gap-2 border-t border-line pt-4">
                <Button onClick={save} disabled={!dirty}>
                  <Save aria-hidden="true" className="size-4" />
                  Save settings
                </Button>
                <Button variant="secondary" onClick={testConnection} disabled={testing}>
                  {testing ? <Spinner /> : <PlugZap aria-hidden="true" className="size-4" />}
                  {testing ? "Testing…" : "Test connection"}
                </Button>
                <Button variant="ghost" onClick={reset}>
                  <RotateCcw aria-hidden="true" className="size-4" />
                  Reset
                </Button>
              </div>

              {testResult ? (
                <Alert tone={testResult.tone} title={testResult.title} onDismiss={() => setTestResult(null)}>
                  {testResult.message}
                </Alert>
              ) : null}
            </CardBody>
          </Card>
        </div>

        <div className="space-y-6">
          <Card>
            <CardHeader title="How the connection works" />
            <CardBody className="space-y-3 text-sm leading-relaxed text-muted">
              <p className="flex gap-2">
                <CheckCircle2 aria-hidden="true" className="mt-0.5 size-4 shrink-0 text-ok" />
                Requests go from this browser to the API base URL you configure here.
              </p>
              <p className="flex gap-2">
                <CheckCircle2 aria-hidden="true" className="mt-0.5 size-4 shrink-0 text-ok" />
                Settings are stored in this browser&apos;s local storage, not sent to a third
                party.
              </p>
              <p className="flex gap-2">
                <CheckCircle2 aria-hidden="true" className="mt-0.5 size-4 shrink-0 text-ok" />
                The backend CORS configuration must allow this dashboard&apos;s origin.
              </p>
            </CardBody>
          </Card>

          <Card>
            <CardHeader title="API surface" description="Endpoints used by the dashboard." />
            <CardBody>
              <dl className="space-y-2.5 text-sm">
                <div className="flex items-baseline justify-between gap-3">
                  <dt className="font-mono text-xs text-accent">POST</dt>
                  <dd className="text-right font-mono text-xs text-muted">/api/meetings/analyze</dd>
                </div>
                <div className="flex items-baseline justify-between gap-3">
                  <dt className="font-mono text-xs text-accent">GET</dt>
                  <dd className="text-right font-mono text-xs text-muted">/api/meetings</dd>
                </div>
                <div className="flex items-baseline justify-between gap-3">
                  <dt className="font-mono text-xs text-accent">GET</dt>
                  <dd className="text-right font-mono text-xs text-muted">
                    /api/meetings/&#123;id&#125;
                  </dd>
                </div>
                <div className="flex items-baseline justify-between gap-3">
                  <dt className="font-mono text-xs text-accent">GET</dt>
                  <dd className="text-right font-mono text-xs text-muted">
                    /api/meetings/&#123;id&#125;/status
                  </dd>
                </div>
                <div className="flex items-baseline justify-between gap-3">
                  <dt className="font-mono text-xs text-bad">DELETE</dt>
                  <dd className="text-right font-mono text-xs text-muted">
                    /api/meetings/&#123;id&#125;
                  </dd>
                </div>
                <div className="flex items-baseline justify-between gap-3">
                  <dt className="font-mono text-xs text-accent">GET</dt>
                  <dd className="text-right font-mono text-xs text-muted">/healthz</dd>
                </div>
              </dl>
            </CardBody>
          </Card>
        </div>
      </div>
    </div>
  );
}
