---
title: Smart Audio Meeting Intelligence API
emoji: 🎙️
colorFrom: indigo
colorTo: purple
sdk: docker
app_port: 7860
pinned: false
short_description: FastAPI backend for transcript, diarization and MoM intelligence
---

# Smart Audio Meeting Intelligence — API

FastAPI backend for the Smart Audio Meeting & Call Intelligence Engine: audio
preprocessing, Whisper ASR, pyannote diarization, sentence-level intent and
sentiment, and the Minutes-of-Meeting generator.

This Space runs the API in `inline` queue mode (`SAMCI_QUEUE_BACKEND=inline`), so
no Redis is needed: the pipeline runs in a background thread of the API process
and the dashboard polls `/api/meetings/{id}/status`.

Copy this file over the Space repository's `README.md` (the YAML frontmatter is
what makes Hugging Face treat the repository as a Docker Space). The image is
built from `deploy/backend.Dockerfile`, renamed `Dockerfile` at the Space root.

Required secrets (Space settings → *Variables and secrets*):

- `SAMCI_DATABASE_URL`
- `SAMCI_SUPABASE_URL`
- `SAMCI_SUPABASE_SERVICE_ROLE_KEY`
- `SAMCI_HF_TOKEN`
- `SAMCI_DIARIZATION_BACKEND=pyannote`
- `SAMCI_INTENT_BACKEND=hybrid`
- `SAMCI_INTENT_MODEL_VERSION=v1.1.0`
- `SAMCI_QUEUE_BACKEND=inline`

Build argument (Settings → *Variables* is not enough for build args; add it as a
Space *variable* named `INTENT_MODEL_URL` if the image is built with it, or run
`python scripts/fetch_intent_model.py --url <url>` once in the Space shell).

Health check: `GET /healthz`. API docs: `GET /docs`.
