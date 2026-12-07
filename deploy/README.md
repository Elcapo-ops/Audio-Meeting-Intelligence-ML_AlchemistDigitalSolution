# Live demo deployment

Goal: a public URL a reviewer can open, upload the sample meeting, and see the
dashboard — without installing anything.

The backend is the hard part: it needs FFmpeg, ~2–3 GB of model weights and
several GB of RAM. A static host (Vercel, Netlify, GitHub Pages) cannot run it.
The cheapest working split is **backend on Hugging Face Spaces (Docker, 16 GB
RAM free) and frontend on Vercel (free)**.

## What the demo needs

| Piece | Value |
| --- | --- |
| Backend image | `deploy/backend.Dockerfile` (port 7860, inline queue, CPU int8) |
| Model weights | the 267 MB `intent-v1.1.0-model.tar.gz` release asset (see below) |
| Supabase | existing project; tables created with `backend/scripts/init_supabase.py` |
| Frontend | `frontend/` on Vercel with `NEXT_PUBLIC_API_BASE_URL=https://<api-host>` |

Environment variables for the backend host (add them as **secrets** in the host's
UI, never in the repository):

```dotenv
SAMCI_APP_ENV=production
SAMCI_DATABASE_URL=postgresql://postgres.<ref>:<password>@aws-1-<region>.pooler.supabase.com:6543/postgres?sslmode=require
SAMCI_SUPABASE_URL=https://<ref>.supabase.co
SAMCI_SUPABASE_SERVICE_ROLE_KEY=<service-role-key>
SAMCI_SUPABASE_STORAGE_BUCKET=meeting-audio
SAMCI_HF_TOKEN=<hugging-face-read-token>
SAMCI_DIARIZATION_BACKEND=pyannote
SAMCI_QUEUE_BACKEND=inline
SAMCI_INTENT_BACKEND=hybrid
SAMCI_INTENT_MODEL_VERSION=v1.1.0
SAMCI_ASR_DEVICE=cpu
SAMCI_ASR_COMPUTE_TYPE=int8
SAMCI_ASR_VAD_FILTER=false
# only if the demo should skip the 1.2 GB DistilBART download on first use
# SAMCI_MOM_ABSTRACTIVE=false
```

`SAMCI_QUEUE_BACKEND=inline` removes the Redis requirement: the pipeline runs in a
background thread of the API process and the dashboard still polls
`/api/meetings/{id}/status`. With Redis available, use `redis` plus a second
process running `python -m app.workers.worker` instead.

## Option A — Hugging Face Spaces + Vercel (recommended)

1. Create a **Docker** Space (CPU basic, free).
2. Push this repository into the Space (or clone the Space and copy the project):
   ```bash
   git clone https://huggingface.co/spaces/<user>/<space>
   cd <space>
   cp -r /path/to/Smart_Audio_Meeting_Intelligence/* .
   cp deploy/backend.Dockerfile Dockerfile
   ```
3. Add this frontmatter at the top of the Space's `README.md`:
   ```yaml
   ---
   title: Smart Audio Meeting Intelligence
   sdk: docker
   app_port: 7860
   ---
   ```
4. Spaces → Settings → **Variables and secrets**: add the block above.
5. Build arguments: set `INTENT_MODEL_URL` to the release asset URL so the
   checkpoint is fetched during the build (or set `SAMCI_INTENT_MODEL_URL` as a
   runtime variable and run the fetch script on first boot).
6. Deploy the frontend to Vercel: import `frontend/`, set
   `NEXT_PUBLIC_API_BASE_URL=https://<user>-<space>.hf.space`, redeploy.
7. Open the Vercel URL → Upload → *Use sample meeting*.

Notes: the first meeting after a cold start pays the model downloads (Whisper
~140 MB, pyannote gated, RoBERTa ~470 MB, DistilBART ~1.2 GB) and can take
several minutes; later meetings are ~3–4 minutes on 2 vCPU. Spaces' disk is
ephemeral — meeting rows stay in Supabase, but `/data/recordings` is lost on
restart, so the audio endpoint may 404 for older meetings unless a persistent
disk is mounted.

## Option B — Render (API + worker + Redis)

One Docker web service (`deploy/backend.Dockerfile`, `SAMCI_QUEUE_BACKEND=redis`),
one background worker from the same image running `python -m app.workers.worker`,
and Render Redis; point `SAMCI_REDIS_URL` at it. Pick an instance with ≥ 4 GB RAM
(Whisper + pyannote + RoBERTa + DistilBART in one process). Frontend on Vercel as
above.

## Option C — same-day demo from this laptop

If hosting is not ready in time, expose the running stack through a tunnel:

```bash
# API
cloudflared tunnel --url http://127.0.0.1:8010
# frontend (second terminal)
cloudflared tunnel --url http://127.0.0.1:3000
```

Then set `NEXT_PUBLIC_API_BASE_URL` in `frontend/.env.local` to the API tunnel URL
and rebuild. The tunnel dies when the laptop sleeps, so use it only for a live
walkthrough.

## Model weights (release asset)

GitHub rejects files over 100 MB, so `backend/artifacts/intent/v1.1.0/transformer/model.safetensors`
(267 MB) is not committed. Create the asset once from the machine that trained it:

```bash
cd backend
./.venv/Scripts/python.exe scripts/fetch_intent_model.py --pack ../intent-v1.1.0-model.tar.gz
```

Upload `intent-v1.1.0-model.tar.gz` to **Releases → Draft a new release → Attach
binaries**, then use the resulting
`https://github.com/<your-user>/Audio-Meeting-Intelligence-ML_AlchemistDigitalSolution/releases/download/<tag>/intent-v1.1.0-model.tar.gz`
as `INTENT_MODEL_URL`. Reviewers who clone the repo run:

```bash
cd backend && ./.venv/Scripts/python.exe scripts/fetch_intent_model.py --url <that-url>
```

Without the checkpoint the API still runs, but only with the TF-IDF fallback
(`SAMCI_INTENT_BACKEND=tfidf_logreg`, `SAMCI_INTENT_MODEL_VERSION=v1.0.0`), which
scores macro F1 0.29 on the held-out split.
