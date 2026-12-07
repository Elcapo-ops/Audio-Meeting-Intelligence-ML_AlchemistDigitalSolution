# Smart Audio Meeting & Call Intelligence Engine

Upload a recording and get back a structured meeting record: transcript with
timestamps, speaker attribution, per-segment intent and sentiment, engagement
metrics, and a minutes-of-meeting document with decisions, action items,
owners and deadlines.

**Status: working end to end.** The API, the RQ worker, Redis, PostgreSQL
(Supabase), Supabase Storage and the Next.js dashboard are wired together and
verified on a real recording:

| Check | Result |
| --- | --- |
| Backend test suite | 432 collected, 415 passed, 17 skipped, 0 failures (`pytest`) |
| Frontend test suite | 21 passed (`node --test`) |
| `scripts/preflight.py` | exit 0 — DB, PostgREST, Storage bucket, Redis, worker |
| Full pipeline run | completed; ASR 14 s, diarization 4.2 s, sentiment 4.4 s, MoM 1.6 s, persistence 4.2 s |
| Diarization | `backend: pyannote`, 3 intervals on a 10 s clip (17.5 s cold, 4.2 s warm); a two-speaker clip split into `SPEAKER_00` / `SPEAKER_01` |
| Abstractive minutes | `method: abstractive` on a 3-speaker `.m4a` and on a 10 s clip; MoM stage 8.4 s with the model cached |
| Inference metrics | `metrics.transcription.word_count`, `metrics.counts.speaker_count`, `metrics.stage_timings_s` stored in Supabase |
| Browser walkthrough | dashboard, meetings list, detail, analytics, settings, upload |

The table above describes the full configuration (Redis plus the RQ worker). The
supervisor runbook below uses the private environment files, which run the same
pipeline inline in the API process; the stages, artifacts and results are
identical.

## Contents

- **Supervisor:** [Runbook](#supervisor-runbook) · [Check the task](#5-check-the-task-in-the-dashboard) · [Troubleshooting](#troubleshooting)
- **Understand:** [How a recording flows](#how-a-recording-flows) · [System specification](#system-specification) · [API](#api)
- **Reference:** [Requirements](#requirements) · [Repository layout and model weights](#repository-layout-and-model-weights) · [Configuration reference](#configuration-reference) · [Speaker attribution (diarization)](#speaker-attribution-diarization)
- **Review:** [Task 3 specification coverage](#task-3-specification-coverage) · [Deployment status](#deployment-status) · [Known limitations](#known-limitations)
- **Develop:** [Manual setup](#manual-setup-development) · [Manual run](#manual-run-four-processes) · [Verify the installation](#verify-the-installation)

## Supervisor runbook

Everything needed to check the project is in this file. Allow 45–60 minutes for
the first run (most of it downloads); later runs take 2–5 minutes.

### 0. What you need

| Requirement | How to get it |
| --- | --- |
| Windows 10/11 with PowerShell 5.1 | built in — use the commands below, not `cmd` |
| Python 3.14 | `winget install Python.Python.3.14` |
| Node.js 20+ (includes npm) | `winget install OpenJS.NodeJS.LTS` |
| FFmpeg on `PATH` | `winget install Gyan.FFmpeg` |
| Free disk space, ~8 GB | dependencies plus model caches |
| Internet on the first run | model downloads |
| The two private files | sent separately by the author (step 2) |

No GPU, Redis, Supabase account, Hugging Face account or cloud account is
required. The launcher and the private environment files cover all of it.

### 1. Clone the repository

```bash
git clone <repository-url>
cd Smart_Audio_Meeting_Intelligence
```

### 2. Put the two private files in place

The author sends two files privately (they contain credentials and are never
committed). Save them anywhere, then copy them over the repository files:

| Sent file | Replace this file |
| --- | --- |
| `backend.env` | `backend\.env` |
| `frontend.env.local` | `frontend\.env.local` |

```powershell
Copy-Item <path-to-sent-files>\backend.env        backend\.env
Copy-Item <path-to-sent-files>\frontend.env.local frontend\.env.local
```

Do this **before** step 3. `backend.env` is already configured with
`SAMCI_QUEUE_BACKEND=inline` (no Redis or worker), `SAMCI_HOST=127.0.0.1`,
`SAMCI_PORT=8010`, the Supabase settings and the Hugging Face token. The
frontend file only sets `NEXT_PUBLIC_API_BASE_URL=http://127.0.0.1:8010`.

The author keeps these files in `_private_submission/` (gitignored). If they are
missing, the launcher still starts the system with fallbacks — local JSON
storage instead of Supabase, diarization off and the bundled TF-IDF intent
model — so the pipeline, dashboard and exports remain reviewable.

### 3. Run the launcher (one command)

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File scripts\start-demo.ps1
```

or double-click **`start-demo.cmd`**.

It performs these steps in order:

1. checks Python 3.14, Node 20+, npm and FFmpeg;
2. creates `backend\.venv` and installs `requirements-dev.txt` and
   `requirements-ml.txt` (first run only);
3. keeps an existing `backend\.env`, otherwise writes a demo-safe one;
4. installs `frontend\node_modules` and keeps or writes `frontend\.env.local`;
5. starts the API on `127.0.0.1:8010` (and the worker only when
   `SAMCI_QUEUE_BACKEND=redis`);
6. uploads `frontend\public\samples\strategy-sync.wav` through the real pipeline
   and waits for it to complete, which warms every model;
7. runs `npm run build` and starts the dashboard on `127.0.0.1:3000`;
8. prints `==> Ready` and opens the browser.

The first run downloads about 2 GB (Whisper `base` ≈140 MB, sentiment RoBERTa
≈800 MB, DistilBART ≈1.2 GB) and takes 15–30 minutes. Later runs take minutes.
`-SkipWarm` skips step 6 and those downloads.

Expected console milestones:

```
==> Checking prerequisites
  [ok] Python 3.14.x
  [ok] Node v...
  [ok] npm ...
  [ok] FFmpeg present ...
==> Configuring backend\.env
  [ok] backend\.env already exists; leaving it untouched
==> Starting the API on http://127.0.0.1:8010
  [ok] API healthy (pid ...)
  [i]  inline queue: no worker or Redis needed
==> Warming the models with the bundled sample
  [ok] uploaded the sample as meeting ...
  queued / preprocessing / asr / diarization / sentiment / mom / completed
  [ok] warm-up meeting completed
  [ok] transcript words: 47; speakers: 1
==> Building and starting the dashboard on http://127.0.0.1:3000
  [ok] dashboard healthy (pid ...)
==> Ready
  dashboard : http://127.0.0.1:3000
  API docs  : http://127.0.0.1:8010/docs
  health    : http://127.0.0.1:8010/healthz
```

Leave the launcher window open; it keeps the processes alive and stops them on
Ctrl+C.

### 4. Confirm the system is ready

In a second PowerShell window, from the repository root:

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File scripts\check-demo.ps1
```

Expected output (exit code `0`):

```
Smart Audio Meeting Intelligence - readiness check
  [PASS] API /healthz status=ok version=0.1.0
  [PASS] API /api/v1/meta queue=inline
  [PASS] API /readyz HTTP 200
  [PASS] Dashboard HTTP 200
  [PASS] Sample recording ...\frontend\public\samples\strategy-sync.wav

All checks passed.
```

With the fallback configuration `/readyz` may print
`[i] API /readyz not ready in local mode` instead; that line is informational and
does not fail the check. The ports are **API 8010**, **dashboard 3000** and, only
for the `redis` queue, **Redis 6379**.

### 5. Check the task in the dashboard

1. Open <http://127.0.0.1:3000>.
2. Go to **Upload** and press **Use sample meeting** (or drop an `.mp3`, `.wav`
   or `.m4a`; 500 MB limit).
3. Watch the stage change from `queued` through `preprocessing`, `asr`,
   `diarization`, `intent`, `sentiment`, `mom` to `completed`.
4. Open the meeting. Check the synced audio player, the transcript with
   timestamps, the speaker labels, per-segment intent and sentiment, the
   talk-time chart, the sentiment timeline, and the decisions/action items.
5. Open **Analytics** and use **Download Markdown** and **Download JSON**.
6. Open **Meetings**, **Analytics** and **Settings** to confirm the other pages
   load.

The bundled sample is 9.9 s and produces 47 words in 5 segments, with one
speaker; its decisions and action items are sparse, which is expected for a
short clip. Upload a longer recording (a few minutes of real conversation) to
see multiple speakers, decisions and owners. With the private environment files
the run is also persisted to Supabase and diarization is enabled.

### 6. Stop the system

Press **Ctrl+C** in the launcher window — it stops the API, worker and dashboard.
From another window you can also run:

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File scripts\stop-demo.ps1
powershell -NoProfile -ExecutionPolicy Bypass -File scripts\stop-demo.ps1 -Force
```

`-Force` stops whatever listens on 8010/3000 when no PID file exists. Logs and
recorded PIDs are in `backend\logs\demo\` (gitignored).

### 7. If the launcher stops

The full table is in [Troubleshooting](#troubleshooting). The most common:

| Message | Fix |
| --- | --- |
| `Python 3.14 was not found` | `winget install Python.Python.3.14`, then open a new terminal |
| `Node.js 20+ was not found` | `winget install OpenJS.NodeJS.LTS`, then open a new terminal |
| `FFmpeg is not on PATH` | `winget install Gyan.FFmpeg` or set `SAMCI_FFMPEG_DIR` |
| `port 8010 is in use` | run `stop-demo.ps1 -Force`, or pass `-ApiPort`/`-WebPort` |
| `API failed to start` | read `backend\logs\demo\api.err.log` (the tail is printed) |
| `pip install failed` | check the first error; `-ForceSetup` rebuilds the venv |
| Warm-up takes very long | first-run model downloads; wait, or use `-SkipWarm` |

### 8. Launcher flags

| Flag | Effect |
| --- | --- |
| `-SkipWarm` | skip the sample run and the model downloads |
| `-NoBrowser` | do not open the browser |
| `-NoFrontend` | start only the API |
| `-ForceSetup` | recreate `backend\.venv` and reinstall Python dependencies |
| `-ApiPort <port>` / `-WebPort <port>` | use different ports |

### 9. What is not in the repository

| Excluded | Why | Consequence |
| --- | --- | --- |
| `backend\.env`, `frontend\.env.local` | secrets | generated with demo fallbacks, or sent privately |
| `model.safetensors` for intent `v1.1.0` (267 MB) | GitHub's 100 MB limit | the bundled TF-IDF model is used; restore the release asset for the hybrid model |
| `backend\.venv`, `frontend\node_modules`, model caches | large, reproducible | installed or downloaded by the launcher |
| `backend\data\` | runtime recordings | created by the warm-up and uploads |

The private files and every credential are listed in
[Configuration reference → credential sources](#credential-sources).

## How a recording flows

```
POST /api/meetings/analyze
  └─ ingestion: validate + store original (Supabase Storage)
       └─ RQ job (samci:pipeline)
            ├─ preprocessing  FFmpeg decode → 16 kHz mono WAV, Librosa QA
            ├─ asr            Faster-Whisper, segment + word timestamps
            ├─ diarization    pyannote.audio (enabled, needs SAMCI_HF_TOKEN)
            ├─ alignment      diarization turns → transcript segments
            ├─ intent         TF-IDF + logistic regression
            ├─ sentiment      cardiffnlp/twitter-roberta-base-sentiment-latest
            ├─ mom            extractive + abstractive minutes (decisions/actions/owners)
            └─ persistence    meetings row + meeting_minutes document
```

The API returns immediately with a `meeting_id`; the dashboard polls
`/api/meetings/{id}/status` for stage and progress. With
`SAMCI_QUEUE_BACKEND=inline` (the supervisor configuration) the same eight stages
run in a thread pool inside the API process; the stages, artifacts and results
are identical.

## Requirements

| Component | Version / note |
| --- | --- |
| Python | 3.14 (the venv in `backend/.venv`) |
| Node.js | 20+ (frontend uses Next.js 16.5) |
| FFmpeg | 9.1 — `winget install Gyan.FFmpeg`; must be on `PATH` or set `SAMCI_FFMPEG_DIR` |
| Redis | optional — Memurai or `docker run -d -p 127.0.0.1:6379:6379 redis:7-alpine`; the submission quick start uses the inline queue |
| Supabase project | free tier is enough: one Postgres DB + one private bucket |
| Git | to clone/submit the project |

Ports used by this setup: **API 8010**, **frontend 3000**, **Redis 6379**.
Port 8000 is left alone (WAMP's PHP server owns it on the original machine).

## Repository layout and model weights

Public repository: **`Audio-Meeting-Intelligence-ML_AlchemistDigitalSolution`**.
The deployment recipe in [`deploy/`](deploy/README.md) targets a container host
for the API and Vercel for the dashboard, but the project is not currently
deployed anywhere public (see [Deployment status](#deployment-status)).

Not everything can live in git. The split below is deliberate: the repository
stays small enough to clone in seconds, and the one large checkpoint travels as a
release asset.

| In the repository | Size | Why |
| --- | --- | --- |
| `backend/app`, `backend/tests`, `backend/scripts` | ~1.2 MB | application, 415 passing tests, setup/preflight/training CLIs |
| `backend/datasets/intent/ami_intent_dev.jsonl` | 216 KB | the hand-labelled AMI subset (636 utterances) used for training and evaluation |
| `backend/artifacts/intent/v1.0.0/` | 264 KB | TF-IDF fallback model; works with no download |
| `backend/artifacts/intent/v1.1.0/` (without the transformer weights) | ~300 KB | hybrid TF-IDF half, `model.joblib`, metadata, evaluation reports |
| `frontend/src`, `frontend/package.json`, lockfile | ~2 MB | the dashboard and its same-origin API proxy |
| `README.md`, `deploy/` | — | specification, coverage tables, deployment recipe |
| `frontend/public/samples/strategy-sync.wav` | 706 KB | the sample-meeting button |

| Kept out of git | Size | How it travels |
| --- | --- | --- |
| `backend/artifacts/intent/v1.1.0/transformer/model.safetensors` | **267 MB** | GitHub **Release asset** `intent-v1.1.0-model.tar.gz` (GitHub rejects files over 100 MB) |
| `backend/.cache/distilbert-base-uncased/` | 268 MB | re-downloaded from the Hugging Face Hub when training |
| `backend/data/` (recordings and JSON artifacts) | 236 MB | produced at runtime, never committed |
| `backend/.venv`, `frontend/node_modules`, `frontend/.next` | 1.8 GB / 491 MB / 52 MB | reinstalled by `pip` / `npm` |
| `backend/.env`, `frontend/.env.local` | secrets | sent privately (see [runbook step 2](#2-put-the-two-private-files-in-place)) |
| `backend/logs/`, caches, `.cloud-attachments/` | — | local only |

Create the release asset once, on the machine that trained the model:

```bash
cd backend
./.venv/Scripts/python.exe scripts/fetch_intent_model.py --pack ../intent-v1.1.0-model.tar.gz
```

Attach `intent-v1.1.0-model.tar.gz` to a GitHub release, then restore it after
cloning (or set `INTENT_MODEL_URL` when building the Docker image):

```bash
cd backend
./.venv/Scripts/python.exe scripts/fetch_intent_model.py --url \
  https://github.com/<org>/<repo>/releases/download/<tag>/intent-v1.1.0-model.tar.gz
./.venv/Scripts/python.exe scripts/fetch_intent_model.py --check   # present: ... (255 MB)
```

Without the checkpoint the API still starts on the TF-IDF fallback
(`SAMCI_INTENT_BACKEND=tfidf_logreg`, `SAMCI_INTENT_MODEL_VERSION=v1.0.0`, the
`.env.example` defaults), which scores macro F1 0.29 instead of 0.57.

## Manual setup (development)

### 1. Supabase

1. Create a project at <https://supabase.com>.
2. Project Settings → Database → copy the **connection string** (use the
   *transaction pooler*, port 6543 — the direct 5432 endpoint is not reachable
   from every network).
3. Project Settings → API → copy the **project URL** and the
   **`service_role`** key.
4. Fill them into `backend/.env` (see step 2), then create the schema once:

   ```bash
   cd backend
   ./.venv/Scripts/python.exe scripts/init_supabase.py
   ```

   This creates the `meetings` table, the `meeting_minutes` table and the
   private `meeting-audio` bucket. It is idempotent; `--print-sql` prints the
   DDL if you would rather paste it into the SQL editor.

### 2. Backend

```bash
cd backend
py -3.14 -m venv .venv
./.venv/Scripts/python.exe -m pip install -r requirements-dev.txt
cp .env.example .env
```

Edit `backend/.env` and set at least:

```dotenv
SAMCI_APP_ENV=development
SAMCI_PORT=8010
SAMCI_DATABASE_URL=postgresql://postgres.<ref>:<password>@aws-1-<region>.pooler.supabase.com:6543/postgres?sslmode=require
SAMCI_SUPABASE_URL=https://<ref>.supabase.co
SAMCI_SUPABASE_SERVICE_ROLE_KEY=<service-role-key>
SAMCI_SUPABASE_STORAGE_BUCKET=meeting-audio
SAMCI_QUEUE_BACKEND=redis
SAMCI_REDIS_URL=redis://127.0.0.1:6379/0
SAMCI_ASR_DEVICE=cpu
SAMCI_ASR_COMPUTE_TYPE=int8
```

`SAMCI_QUEUE_BACKEND=inline` runs the pipeline inside the API process instead
(no worker needed) — convenient for a quick demo, but the pipeline then shares
the request process and cannot be retried independently.

The two ASR lines matter on any machine without CUDA 12 cuBLAS/cuDNN: CTranslate2
cannot load `cublas64_12.dll` there, and a second CUDA attempt inside the
long-lived worker can hang instead of falling back.

### 3. Redis

```bash
docker run -d --name samci-redis -p 127.0.0.1:6379:6379 redis:7-alpine
# or start the Memurai service on Windows
```

### 4. Frontend

```bash
cd frontend
npm install
cp .env.example .env.local      # NEXT_PUBLIC_API_BASE_URL=http://127.0.0.1:8010
```

## Manual run (four processes)

Four processes. Open one terminal per process:

```bash
# 1. Redis (service or container, above)

# 2. API
cd backend
./.venv/Scripts/python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8010

# 3. Worker (four queues: samci:pipeline, samci:asr, samci:diarize, samci:nlp)
cd backend
./.venv/Scripts/python.exe -m app.workers.worker

# 4. Frontend — build then serve
cd frontend
npm run build
npm run start
```

Open <http://127.0.0.1:3000>. API docs: <http://127.0.0.1:8010/docs>.

Use `npm run build && npm run start`, not `npm run dev`: with `next dev` on a
cold compile the streamed Suspense boundary can leave the dashboard shell empty
until a reload. The production build has no such stall.

## Verify the installation

```bash
cd backend
./.venv/Scripts/python.exe scripts/preflight.py     # exit 0 = every external service OK
./.venv/Scripts/python.exe -m pytest tests/ -q      # 432 collected, 415 passed, 17 skipped
cd ../frontend && npm test                          # 21 passed
```

`preflight.py` checks the Postgres connection and schema, PostgREST, the
Storage bucket, the Redis ping, listening workers and the HF token, and prints a
`fix:` hint for anything missing.

## Task 3 specification coverage

Every requirement of the brief, where it lives, and how it was checked.

| # | Requirement | Implementation | Status |
| --- | --- | --- | --- |
| 1 | Ingest `.mp3`, `.wav`, `.m4a`; normalise and resample to 16 kHz mono | `app/ml/preprocessing.py`: FFmpeg decode → mono 16 kHz WAV, gain normalisation, optional `afftdn` denoise | Verified with `.wav` and `.m4a` uploads |
| 2 | Whisper ASR with timestamps | `app/ml/asr.py`: faster-whisper `base`, segment and word timestamps, VAD | Verified on every run |
| 3 | Speaker diarization labelled Speaker 1, 2, … | `app/services/diarization.py` (pyannote 3.1) + `app/services/alignment.py`; the dashboard renders “Speaker 1” | Verified: 3 speakers on a real `.m4a`, 2-speaker clip split `SPEAKER_00`/`SPEAKER_01` |
| 4 | Sentence-level intent classifier (action item / decision / question-blocker / general) | `app/services/intent.py` + `app/ml/intent_hybrid.py` (TF-IDF + logistic regression blended with a class-weighted DistilBERT, artifact `artifacts/intent/v1.1.0`, trained on AMI); explicit decision verbs are promoted to `KEY_DECISION` in the service (`DECISION_CUE`) | Implemented and wired. Pooled meeting-disjoint CV (636 utterances): accuracy 0.77, macro F1 0.57 — `GENERAL_DISCUSSION` F1 0.86, `QUESTION_BLOCKER` 0.63, `ACTION_ITEM` 0.48, `KEY_DECISION` 0.32. Fixed held-out AMI test (95 utterances): accuracy 0.84, macro F1 0.59 — `ACTION_ITEM` F1 0.50, `KEY_DECISION` 0.33 |
| 5 | Per-speaker sentiment and talk-time ratio | `app/services/sentiment.py` (`twitter-roberta-base-sentiment-latest`); talk time from aligned turns | Verified: sentiment timeline and talk-time chart populated |
| 6 | Extractive **and** abstractive summary with decisions and action items | `app/services/mom.py` (extraction, owners, deadlines) + `app/services/summarizer.py` (distilbart-cnn-12-6) | Verified: `method: abstractive` on a 3-speaker recording |
| 7 | `POST /api/meetings/analyze` with background job handling | `app/api/routes/meetings.py` + RQ queues `samci:pipeline`, `samci:asr`, `samci:diarize`, `samci:nlp` | Verified: `meeting_id` returned immediately, stages polled to `done` |
| 8 | `GET /api/meetings/:id` (transcript, talk time, sentiment timeline, action items) and `GET /api/meetings` | same router | Verified |
| 9 | Persist metadata, JSON insights and inference metrics (processing time, word count, detected speakers) in Supabase | `meetings` + `meeting_minutes` tables; `metrics.stage_timings_s`, `metrics.transcription.word_count`, `metrics.counts.speaker_count` | Verified: `word_count` and `speaker_count` stored and returned |
| 10 | Audio upload dropzone + sample meeting button | upload page in `frontend/src/app` | Verified in the browser |
| 11 | Synced audio player, clickable transcript that seeks, colour-coded speakers | `AudioPlayer` + transcript list with `speakerColor()` | Verified: clicking the 00:14 segment set the player to 14.1 s and played |
| 12 | Talk-time chart, sentiment timeline, decision/action cards, one-click Markdown/JSON export | `/meetings/[id]/analytics` (`generateMoMMarkdown`, `generateInsightsJson`) | Verified: both buttons produced downloads (`MoM-<id>.md`, `insights-<id>.json`) |

### Documentation requirements of the brief

| # | Requirement | Where | Status |
| --- | --- | --- | --- |
| 13 | ML pipeline architecture diagram | [System specification → Architecture](#architecture) | Present |
| 14 | Model evaluation metrics (intent precision/recall/F1) and ASR runtime benchmarks | [Model evaluation](#model-evaluation-intent-classifier), [Measured runtime](#measured-runtime-asr-benchmark) | Present, measured on this machine |
| 15 | Supabase SQL schema | [Supabase SQL schema](#supabase-sql-schema) | Present, generated from `app/repositories/schema.py` |
| 16 | Live deployment link (HuggingFace Spaces / Render / Vercel) | [Deployment status](#deployment-status) | **Not met** — the engine is deployed locally only, no public URL |
| 17 | `.env.example` setup instructions | [Manual setup](#manual-setup-development), `backend/.env.example`, `frontend/.env.example` | Present |

## System specification

### Platform

| Item | Specification |
| --- | --- |
| Host OS / shell | Windows 11, Git Bash; no container runtime required (Redis is the only service) |
| Python | CPython 3.14 in `backend/.venv`; every pin resolves to a cp314 win_amd64 wheel |
| Node.js | 20+ (the dashboard is Next.js 16.5.0 / React 19.3.1) |
| FFmpeg | 9.1 shared build on `PATH`, or `SAMCI_FFMPEG_DIR` (decode, resample, optional `afftdn`) |
| Inference hardware | CPU only, no CUDA: `SAMCI_ASR_DEVICE=cpu`, `SAMCI_ASR_COMPUTE_TYPE=int8` |
| Broker | Redis 7 on `127.0.0.1:6379` (RQ 3.0.1), queues `samci:pipeline`, `samci:asr`, `samci:diarize`, `samci:nlp` |
| Database | Supabase PostgreSQL via the transaction pooler (port 6543), `psycopg` 3.2.12 + `psycopg_pool` |
| Object storage | Supabase Storage private bucket `meeting-audio`; local fallback `backend/data/recordings/{id}/` |
| Ports | API `8010`, dashboard `3000`, Redis `6379` (port 8000 is left free) |

### Architecture

```
┌──────────────────────────── Next.js 16 dashboard — 127.0.0.1:3000 ─────────────────────────────┐
│  /   /meetings   /meetings/[id]   /meetings/[id]/analytics   /analytics   /upload   /settings   │
│  same-origin proxy  /backend-api/[...path]  ──►  http://127.0.0.1:8010/api/*                    │
└──────────────────────────────────────────────┬─────────────────────────────────────────────────┘
                                               │ multipart upload · JSON polling
                             ┌─────────────────▼──────────────────────┐
                             │ FastAPI 0.165 — 127.0.0.1:8010         │
                             │  POST /api/meetings/analyze            │
                             │  GET  /api/meetings/{id}, /status,     │
                             │       /audio, /api/meetings            │
                             │  GET  /healthz  /readyz  /api/v1/meta  │
                             └───┬───────────────────────────┬────────┘
                                 │ enqueue RQ job            │ read/write
                   ┌─────────────▼───────────┐   ┌───────────▼──────────────────┐
                   │ Redis 7 :6379 (RQ)      │   │ Supabase PostgreSQL          │
                   │ samci:pipeline          │   │  meetings                    │
                   │ samci:asr               │   │  meeting_minutes             │
                   │ samci:diarize           │   └──────────────────────────────┘
                   │ samci:nlp               │   ┌──────────────────────────────┐
                   └─────────────┬───────────┘   │ Supabase Storage (private)   │
                                 │               │  meeting-audio bucket        │
                   ┌─────────────▼───────────┐   └──────────────────────────────┘
                   │ RQ worker               │
                   │ preprocessing → asr →   │
                   │ diarization → alignment │
                   │ → intent → sentiment →  │
                   │ mom → persistence       │
                   └─────────────────────────┘
```

The API answers immediately with a `meeting_id` and `job_id`; the worker runs the
eight stages in order and writes one JSON artifact per stage into
`backend/data/recordings/{meeting_id}/` (`preprocessing.json`,
`transcription.json`, `aligned_transcript.json`, `analysis.json`), plus the
`meetings` row and the `meeting_minutes` document in Supabase.

### Components and versions

| Layer | Components (exact versions) |
| --- | --- |
| API | `fastapi==0.165.0`, `uvicorn==0.55.0`, `pydantic==2.14.4`, `pydantic-settings==2.16.3`, `python-multipart==0.0.34`, `structlog==26.1.0` |
| Jobs / IO | `rq==3.0.1`, `redis==8.2.0`, `httpx==0.29.0`, `psycopg[binary]==3.2.12`, `psycopg_pool==3.2.6` |
| Audio | `numpy==2.5.5`, `librosa==1.0.1`, `soundfile==0.14.0`, FFmpeg 9.1 |
| ML | `faster-whisper==1.2.1` (CTranslate2 4.9.1), `pyannote.audio==4.1.1`, `torch==2.15.0`, `torchaudio==2.11.1`, `torchcodec==1.0.0`, `transformers==4.57.6`, `scikit-learn==1.9.1`, `pandas==3.0.6` |
| Frontend | `next==16.5.0`, `react==19.3.1`, `recharts==3.11.3`, `lucide-react==0.545.0`, `tailwindcss==4.3.5`, `typescript==5.9.3` |
| Tests | `pytest==9.2.0`, `ruff==0.17.6`, `node --test` for the frontend |

`backend/requirements-ml.txt` documents the optional ML set; `backend/requirements.txt`
is what the running venv installs.

### Models

| Stage | Model | Notes |
| --- | --- | --- |
| ASR | OpenAI Whisper `base` through `faster-whisper` | CTranslate2 CPU `int8`, beam size 5, language auto-detected per recording, segment timestamps (+ optional word timestamps), VAD optional |
| Diarization | `pyannote/speaker-diarization-3.1` (`segmentation-3.0` + `wespeaker-voxceleb-resnet34-LM` embedding, agglomerative clustering) | Gated repos, needs `SAMCI_HF_TOKEN`; pyannote.audio 4.1.1 with an in-memory `soundfile` decode; output labelled `Speaker 1, 2, …` |
| Intent | Hybrid artifact `artifacts/intent/v1.1.0` | TF-IDF word 1–2 grams (C=1.0, `class_weight=balanced`) blended 0.8/0.2 with a fine-tuned `distilbert-base-uncased` (3 epochs, lr 5e-5, max_len 128, weighted cross-entropy power 1.0, label smoothing 0.05); explicit decision verbs are promoted by `app.services.intent.DECISION_CUE` |
| Sentiment | `cardiffnlp/twitter-roberta-base-sentiment-latest` | 3 classes (positive / neutral / negative) per speaker turn; ~800 MB on first download, ~9 s warm for a 22 s clip |
| Summariser | `sshleifer/distilbart-cnn-12-6` | Abstractive rewrite of extractive excerpts, with the extractive path as fallback (`SAMCI_MOM_ABSTRACTIVE=false`); ~1.2 GB |
| Intent dataset | AMI Meeting Corpus (`edinburghcstr/ami`, CC BY 4.0) | 636 hand-annotated utterances from 46 meetings: 471 general, 91 question/blocker, 50 action item, 24 decision. Splits grouped by meeting: train 446 / 32 meetings, validation 95 / 7, test 95 / 7; the shipped model is fitted on train+validation (541) |

### Measured runtime (ASR benchmark)

All numbers were measured on this machine with the configuration above (Whisper
`base`, CPU `int8`, warm model cache unless marked *first load*). They come from
the persisted `metrics.stage_timings_s` of real runs.

| Recording | Audio | ASR | ASR ÷ audio | Diarization | Intent | Sentiment | MoM | Persistence |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| `strategy-sync.wav` | 9.9 s | 13.4–16.3 s | 1.35–1.64× | 0.00 s (disabled) | 0.05 s | 1.4–9.2 s | 1.2–2.9 s | 4.5–7.6 s |
| `strategy-sync.wav` | 22.1 s | 28.1–32.9 s | 1.27–1.49× | 22.1 s warm / 105.6–181.0 s *first load* | 0.06 s warm / 2.0–5.9 s *first load* | 6.5–13.4 s | 2.1 s extractive / 23.1–36.6 s *first load* | 1.4–4.5 s |
| 3-speaker `.m4a` | 41.2 s | 19.8 s | 0.47× | 34.4 s | 0.04 s | 9.0 s | 12.2 s | 1.6 s |

Whisper runs at roughly 0.5–1.6× real time on CPU depending on cache warmth and
recording length; the 22 s sample produced 47 words and the 41 s three-speaker
recording 89 words. **Word error rate is not reported**: the sample recordings
have no reference transcript, so ASR quality was checked by reading the output,
not by a WER benchmark.

### Model evaluation: intent classifier

Two protocols, both measured after the decision-cue promotion described above.

**Fixed held-out split** — 95 utterances from 7 meetings the model never saw
(`evaluation_report.json` of `v1.1.0`; one decision recovered by the promotion):

| Class | Precision | Recall | F1 | Support |
| --- | --- | --- | --- | --- |
| `GENERAL_DISCUSSION` | 0.909 | 0.897 | **0.903** | 78 |
| `QUESTION_BLOCKER` | 0.500 | 0.875 | **0.636** | 8 |
| `ACTION_ITEM` | 0.667 | 0.400 | **0.500** | 5 |
| `KEY_DECISION` | 0.500 | 0.250 | **0.333** | 4 |
| overall | — | — | accuracy 0.842, macro F1 **0.595** | 95 |

For comparison, the original TF-IDF model on the same split scored accuracy
0.7895, macro F1 0.2913, with `ACTION_ITEM` and `KEY_DECISION` at 0.00.

**Pooled meeting-disjoint cross-validation** — all 636 utterances, 3 grouped
folds (the more stable estimate, since the fixed split holds only 4 decisions):

| Class | Precision | Recall | F1 | Support |
| --- | --- | --- | --- | --- |
| `GENERAL_DISCUSSION` | 0.856 | 0.856 | **0.856** | 471 |
| `QUESTION_BLOCKER` | 0.608 | 0.648 | **0.628** | 91 |
| `ACTION_ITEM` | 0.462 | 0.480 | **0.475** | 50 |
| `KEY_DECISION` | 0.350 | 0.292 | **0.318** | 24 |
| overall | — | — | accuracy 0.774, macro F1 **0.569** | 636 |

Without the promotion the same CV is macro F1 0.551 (`KEY_DECISION` 0.250).
A class-weighted loss with `KEY_DECISION` ×2 was measured and rejected (macro
0.529, `ACTION_ITEM` 0.410).

### Supabase SQL schema

Generated from `app/repositories/schema.py` (`scripts/init_supabase.py --print-sql`
prints the same text). Everything is idempotent.

```sql
CREATE TABLE IF NOT EXISTS meetings (
    meeting_id        text PRIMARY KEY,
    recording_id      text NOT NULL,
    filename          text NOT NULL,
    sha256            text NOT NULL,
    size_bytes        bigint NOT NULL,
    status            text NOT NULL,
    stage             text NOT NULL,
    progress          integer NOT NULL DEFAULT 0,
    job_id            text,
    attempts          integer NOT NULL DEFAULT 0,
    error             text,
    title             text,
    description       text,
    duration_s        double precision,
    language          text,
    storage_backend   text NOT NULL DEFAULT 'local',
    audio_object_key  text,
    warnings          jsonb NOT NULL DEFAULT '[]'::jsonb,
    metrics           jsonb NOT NULL DEFAULT '{}'::jsonb,
    created_at        timestamptz NOT NULL,
    updated_at        timestamptz NOT NULL,
    started_at        timestamptz,
    completed_at      timestamptz,
    schema_version    integer NOT NULL DEFAULT 1
);

CREATE INDEX IF NOT EXISTS meetings_sha256_idx ON meetings (sha256);
CREATE INDEX IF NOT EXISTS meetings_status_idx ON meetings (status);
CREATE INDEX IF NOT EXISTS meetings_created_at_idx ON meetings (created_at DESC);

CREATE TABLE IF NOT EXISTS meeting_minutes (
    meeting_id        text PRIMARY KEY,
    generated_at      timestamptz NOT NULL,
    schema_version    integer NOT NULL,
    payload           jsonb NOT NULL
);

CREATE INDEX IF NOT EXISTS meeting_minutes_generated_at_idx ON meeting_minutes (generated_at DESC);
```

The audio itself is not in PostgreSQL: it goes to the private Storage bucket (or
to `backend/data/recordings/{meeting_id}/original.*` in local mode), and
`meeting_minutes.payload` holds the whole MoM document (overview, summary,
discussion points, decisions, action items, questions, unresolved issues,
follow-ups, coverage, warnings).

### Per-meeting record returned by `GET /api/meetings/{id}`

`meeting` (status, stage, progress, duration, language, timestamps),
`transcript` (segment_id, start/end, text, `speaker_label`, `intent_label`,
`intent_confidence`, `sentiment`), `speakers` (`speaker_id`, `speaker_name`,
`segment_count`, `speaking_time_s`, `share_percent`), `sentiment` (counts,
timeline, model_version), `overview` (counts, participants, sentiment summary),
`summary` (text, method, source_segment_ids), `decisions`, `action_items`
(task, owner, deadline, confidence), `questions`, `unresolved_issues`,
`follow_up_recommendations`, `metrics` (stage timings, word count, speaker count,
model versions, warnings).

### Dashboard routes

| Route | Purpose |
| --- | --- |
| `/` | Overview: counts, recent meetings, pipeline status |
| `/upload` | Dropzone for `.mp3/.wav/.m4a`, title/description, sample-meeting button |
| `/meetings` | Meeting list with status, duration, decisions/action counts |
| `/meetings/[id]` | Synced audio player, clickable colour-coded transcript, speaker talk time, sentiment, decisions/action cards |
| `/meetings/[id]/analytics` | Talk-time chart, sentiment timeline, Markdown/JSON MoM export |
| `/analytics` | Cross-meeting analytics |
| `/settings` | Runtime configuration readout |

## Deployment status

**No public deployment.** The engine runs on this machine (API `:8010`,
dashboard `:3000`) and is verified end to end there; there is no Hugging Face
Spaces, Render or Vercel URL, which is the one documentation item of the brief
that is not met.

It is not a one-click static deploy: the API needs FFmpeg, roughly 2–3 GB of
model weights and CPU minutes per meeting, and it must share Redis with a
separate RQ worker process.

| Piece | Host requirement |
| --- | --- |
| Backend API | Container/VM: `uvicorn app.main:app --host 0.0.0.0 --port $PORT` + FFmpeg in the image |
| RQ worker | Same image, separate process: `python -m app.workers.worker` |
| Redis | Render Redis, Upstash, or any managed Redis with a TLS URL |
| Supabase | Moves unchanged (already hosted); re-run `scripts/init_supabase.py` only for a new project |
| Frontend | Vercel as-is; set `NEXT_PUBLIC_API_BASE_URL` to the public API origin |

Minimal path that keeps every feature: Render Web Service (API) + Render
Background Worker (same image) + Render Redis, with `SAMCI_QUEUE_BACKEND=redis`
and `SAMCI_REDIS_URL` pointing at the managed instance; then Vercel for
`frontend/` with `NEXT_PUBLIC_API_BASE_URL=https://<api-host>`. The persistent
caches worth keeping are the Hugging Face model cache (mount a disk, or accept
the first-run download) and `SAMCI_DATA_DIR` for local audio.

## API

Meeting endpoints live under `/api` (not `/api/v1`):

| Method | Path | Purpose |
| --- | --- | --- |
| `POST` | `/api/meetings/analyze` | multipart upload (`file`, `title`, `description`) → `meeting_id` |
| `GET` | `/api/meetings` | list meetings |
| `GET` | `/api/meetings/{id}` | full record: transcript, speakers, sentiment, minutes |
| `GET` | `/api/meetings/{id}/status` | `status`, `stage`, `progress`, `error` |
| `GET` | `/api/meetings/{id}/audio` | original recording |
| `GET` | `/healthz`, `/readyz` | liveness / dependency readiness |
| `GET` | `/api/v1/meta` | build, queue and config summary |

The dashboard reaches the API through its own same-origin proxy
(`frontend/src/app/backend-api/[...path]`), so there is no CORS setup to do in
the browser.

## Configuration reference

Everything is namespaced `SAMCI_` and read from the environment or
`backend/.env`. The full annotated list is in `backend/.env.example`; the
values that change behaviour most:

| Variable | Default | Meaning |
| --- | --- | --- |
| `SAMCI_PORT` | `8010` | API bind port |
| `SAMCI_DATABASE_URL` | empty | PostgreSQL DSN; without it meetings are stored as local JSON |
| `SAMCI_QUEUE_BACKEND` | `redis` | `redis` (RQ worker) or `inline` (thread pool in the API) |
| `SAMCI_ASR_MODEL` | `base` | Whisper size (`base`, `small`, or a local path) |
| `SAMCI_ASR_DEVICE` | `cpu` here | `auto` / `cpu` / `cuda` |
| `SAMCI_ASR_COMPUTE_TYPE` | `int8` here | `auto`, `int8`, `float16`, … |
| `SAMCI_DIARIZATION_BACKEND` | `none` | `pyannote` here (verified); `none` disables the stage |
| `SAMCI_HF_TOKEN` | empty | Hugging Face read token for pyannote |
| `SAMCI_MOM_ABSTRACTIVE` | `true` here | rewrite excerpts with a local seq2seq model, else extractive only |
| `SAMCI_MOM_SUMMARIZER_MODEL` | `sshleifer/distilbart-cnn-12-6` | checkpoint used when abstractive is on |
| `SAMCI_MOM_SUMMARIZER_DEVICE` | `cpu` | `cpu` or `cuda` for the summariser |
| `SAMCI_API_KEY` | empty | when set, every API call must send it |
| `SAMCI_MAX_UPLOAD_MB` | `500` | upload size limit |

### Credential sources

Only needed if you are regenerating the environment files instead of using the
ones sent with the submission. The browser never talks to Supabase, only to this
API; `NEXT_PUBLIC_*` values are the only ones exposed to it.

| Variable | Where it comes from | Secret? |
| --- | --- | --- |
| `SAMCI_DATABASE_URL` | Supabase → Settings → Database → connection string (transaction pooler, :6543) | yes |
| `SAMCI_SUPABASE_URL` | Supabase → Settings → API → Project URL | no |
| `SAMCI_SUPABASE_SERVICE_ROLE_KEY` | Supabase → Settings → API → `service_role` | **yes** |
| `SAMCI_REDIS_URL` | local Redis (`redis://127.0.0.1:6379/0`); unused with the inline queue | no |
| `SAMCI_HF_TOKEN` | Hugging Face → Settings → Access Tokens (read token); accept the three pyannote model terms | **yes** |
| `SAMCI_API_KEY` | any value you choose; when set, every API call must send it | **yes** |
| `NEXT_PUBLIC_API_BASE_URL` | the API origin, no trailing slash (default `http://127.0.0.1:8010`) | no |

Rotate the Supabase service-role key and the Hugging Face token after the review
if the private files were shared widely.

## Speaker attribution (diarization)

Enabled and verified on this machine: `SAMCI_DIARIZATION_BACKEND=pyannote` with a
Hugging Face read token in `SAMCI_HF_TOKEN`. A 10 s clip produced 3 speaker
intervals (`backend: pyannote`, 17.5 s on the first load, 4.2 s with the model
warm), the transcript segments carry the attributed speaker, and a two-speaker
test clip split cleanly into `SPEAKER_00` / `SPEAKER_01`.

To set it up elsewhere:

1. Accept the terms at <https://huggingface.co/pyannote/speaker-diarization-3.1>,
   <https://huggingface.co/pyannote/segmentation-3.0> and
   <https://huggingface.co/pyannote/wespeaker-voxceleb-resnet34-LM>
   (all gated; they are granted instantly).
2. Create a **read** token at <https://huggingface.co/settings/tokens>.
3. In `backend/.env`:
   ```dotenv
   SAMCI_DIARIZATION_BACKEND=pyannote
   SAMCI_HF_TOKEN=hf_xxx
   ```
4. Restart the API and the worker, then re-run a meeting.

**Optional quality upgrade.** pyannote.audio 4.x resolves the 3.1 configuration
through <https://huggingface.co/pyannote/speaker-diarization-community-1> for the
PLDA weights. If that repository is not accessible for the token, the diarizer
loads the same published 3.1 configuration (segmentation, embedding, clustering
threshold) with an unused PLDA placeholder: agglomerative clustering never calls
it, so attribution still works. Accepting the `community-1` terms removes the
"Could not download xvec_transform.npz" notice from the worker log.

Without the token the pipeline still completes; the diarization stage reports
`backend: none` and the record says speaker attribution is unavailable.

## Known limitations

* **No GPU inference.** The CUDA 12 cuBLAS/cuDNN DLLs are absent on the
  reference machine, so ASR runs CPU `int8` (~15 s for a 10 s clip). Pin
  `SAMCI_ASR_DEVICE=cpu`: a second CUDA attempt inside the worker can hang
  instead of raising.
* **Windows Smart App Control** blocks two wheels on the reference machine:
  `pandas` 3.1.x (`_libs/tslibs/conversion`) and `transformers` 5.x (its
  `kernels` dependency ships a Rust `_rust.pyd`). The pins reflect that:
  `pandas==3.0.6`, `transformers==4.57.6`.
* **PostgREST adds ~0.5 s to a meeting page.** PostgreSQL is pooled
  (`psycopg_pool`, one connection per process) and the minutes REST client is now
  shared per endpoint (`httpx.Client` keep-alive), which took a minutes read from
  ~1.6–1.9 s down to ~0.5 s warm. What is left is Supabase's own latency from
  this region, not connection setup.
* **Sentiment model download.** `twitter-roberta-base-sentiment-latest` is
  cached under `~/.cache/huggingface` on first use (~800 MB); that first run
  takes ~6 minutes, later runs ~9 s.
* **Diarization decodes in memory.** pyannote.audio 4.x reads files through
  `torchcodec`, whose DLLs do not load against this machine's FFmpeg build
  (`libtorchcodec_core4.dll`). The diarizer therefore decodes the preprocessed
  16 kHz WAV with `soundfile` and passes pyannote a waveform dictionary.
* **Intent classification is still the weak model.** The retrained hybrid
  (`artifacts/intent/v1.1.0`: TF-IDF + logistic regression blended with a
  class-weighted DistilBERT) lifts the pooled meeting-disjoint CV to macro F1 0.57
  (`ACTION_ITEM` F1 0.48, `KEY_DECISION` F1 0.32) and the fixed 95-utterance
  held-out test to macro F1 0.59 (`ACTION_ITEM` F1 0.50, `KEY_DECISION` F1 0.33, up
  from 0.00). The decision numbers include a measured post-processing promotion: a
  sentence naming an explicit decision verb ("we decided to ...") becomes
  `KEY_DECISION` when the model already gives that class at least 0.10 probability
  (`SAMCI_INTENT_DECISION_CUES=false` disables it). It is needed because AMI's
  decision labels are mostly bare agreements ("that's fine"), so the model never
  ranked clean declarative decisions first. `KEY_DECISION` is still the weakest
  class (24 of 636 utterances; 74% of the corpus is general discussion), and
  action-item recall on clean prose lags — "Sarah will prepare the budget summary"
  is still missed. More minority-class utterances are the main lever;
  `python -m app.cli.train_intent --backend hybrid` retrains and re-evaluates.
* **The abstractive model downloads on first use.**
  `sshleifer/distilbart-cnn-12-6` is ~1.2 GB in the HF cache; the first meeting
  after enabling it spends the download inside the MoM stage (18 minutes on the
  reference line) and later ones take ~8 s. Set `SAMCI_MOM_ABSTRACTIVE=false`
  for pure extractive minutes, or point `SAMCI_MOM_SUMMARIZER_MODEL` at a
  checkpoint you already have.
* **Abstractive summaries are grounded.** Every generated sentence is checked
  against the transcript; if the model introduces a name, number or fact that is
  not in the excerpt, the minutes fall back to the extractive summary and the
  record carries a warning saying why. Very short excerpts (<20 s) hit this
  often because there is little for the model to paraphrase.
* **`next dev` cold start** can leave the dashboard shell empty until a reload;
  the production build does not.
* **Single-user development mode.** No login: the dashboard is one workspace, and
  the API is open when `SAMCI_API_KEY` is empty.

## Troubleshooting

| Symptom | Cause / fix |
| --- | --- |
| `Python 3.14 was not found` | Install it with `winget install Python.Python.3.14` and open a new terminal so `py` is on `PATH`. |
| `Node.js 20+ was not found` | Install it with `winget install OpenJS.NodeJS.LTS` and open a new terminal. |
| `FFmpeg is not on PATH` | `winget install Gyan.FFmpeg`, or set `SAMCI_FFMPEG_DIR` to the folder containing `ffmpeg.exe`. The launcher warns but continues. |
| `pip install failed` | Scroll to the first error. `-ForceSetup` recreates `backend\.venv` and reinstalls both requirements files. |
| `npm run build failed` | Read the first error above; run `npm install` in `frontend\` and retry. |
| `the worker exited immediately` | Only used with `SAMCI_QUEUE_BACKEND=redis`; Redis is not running at `SAMCI_REDIS_URL`. The inline queue needs no worker. |
| `Port 8010 is already in use` | Another API instance is running. Find it with `netstat -ano \| grep 8010`, then stop that PID. |
| Dashboard says "Backend unreachable" | API not running, or `NEXT_PUBLIC_API_BASE_URL` wrong. Changing it needs a frontend rebuild. |
| Meeting stuck at `queued` | No worker on `samci:pipeline`. Start `python -m app.workers.worker`; `preflight.py` reports the listening count. |
| Production pages show only the skeleton | A **root-level** `src/app/loading.tsx` makes Next 16.5 prerender the shell and never resolve the page segment. The skeleton now lives at `src/app/meetings/loading.tsx`, which builds and renders correctly; keep `loading.tsx` out of `src/app/` itself. |
| `Experiments (use with caution): ⨯ agentUpgrade` on dev start | Expected: `experimental.agentUpgrade: false` in `next.config.ts` stops Next writing an upgrade-reminder `AGENTS.md` into the repo. Removing the flag makes Next 16 create that file on the next dev run. |
| Meeting stuck at `processing` after a crash | The row keeps its claim. Reset it with `UPDATE meetings SET status='failed', attempts=0 WHERE id='<id>';`, then upload again (a duplicate upload while a row is still `processing` returns the existing id with `duplicate: true`). |
| `RuntimeError: Library cublas64_12.dll is not found` | Set `SAMCI_ASR_DEVICE=cpu` and `SAMCI_ASR_COMPUTE_TYPE=int8`. |
| `An Application Control policy has blocked this file` | Windows Smart App Control refused a wheel; use the pinned versions above instead of upgrading pandas/transformers. |
| `psycopg` connect timeouts | Use the Supabase **transaction pooler** (:6543) DSN. The direct :5432 endpoint is unreachable on some networks. |
| Blank page in `npm run dev` | Cold-compile streaming quirk — reload, or use `npm run build && npm run start`. |
