# Submission notes — Smart Audio Meeting & Call Intelligence Engine

This repository is ready to submit and to be checked without any credentials.

## For the reviewer: one command

On Windows, from the repository root:

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File scripts\start-demo.ps1
```

or double-click **`start-demo.cmd`**.

The launcher:

1. verifies Python 3.14, Node 20+ and FFmpeg;
2. creates `backend\.venv` and installs `requirements-dev.txt` + `requirements-ml.txt` (first run only);
3. writes a demo-safe `backend\.env` when none exists:
   - `SAMCI_QUEUE_BACKEND=inline` — no Redis, no worker;
   - local JSON storage — no database or Supabase project;
   - `SAMCI_DIARIZATION_BACKEND=none` — no gated Hugging Face model;
   - CPU `int8` ASR;
   - the intent model version that matches the weights present in the clone;
4. installs `frontend\node_modules` and writes `frontend\.env.local`;
5. starts the API on `http://127.0.0.1:8010`;
6. warms every model by running `frontend\public\samples\strategy-sync.wav`
   through the real pipeline (first run downloads ~2 GB; `-SkipWarm` skips it);
7. builds and starts the dashboard on `http://127.0.0.1:3000` and opens it.

Leave the window open while reviewing. Press **Ctrl+C** to stop, or run:

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File scripts\stop-demo.ps1
```

## Readiness check

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File scripts\check-demo.ps1
```

Exit code `0` means the API, metadata endpoint, dashboard and sample recording
are all available.

## What to check on the dashboard

1. Open `http://127.0.0.1:3000`.
2. Go to **Upload** and press **Use sample meeting** (or drop an
   `.mp3` / `.wav` / `.m4a` file).
3. Wait for the stage progress to reach `completed`.
4. Open the meeting: transcript with timestamps, speaker labels, per-segment
   intent and sentiment, talk-time chart and sentiment timeline.
5. Open **Analytics** and export the minutes as Markdown/JSON.

## What is intentionally not in the repository

| Excluded | Why | How it is handled |
| --- | --- | --- |
| `backend\.env`, `frontend\.env.local` | contain secrets | launcher generates demo-safe files on a fresh clone |
| `backend\artifacts\intent\v1.1.0\transformer\model.safetensors` (267 MB) | GitHub's 100 MB file limit | the launcher falls back to the bundled TF-IDF v1.0.0 model; restore the release asset with `backend\scripts\fetch_intent_model.py --url <asset>` for the hybrid model |
| `backend\.venv`, `frontend\node_modules`, model caches | large, reproducible | installed/downloaded by the launcher |
| `backend\data\` | runtime recordings | produced by the demo |

## Flags

| Flag | Effect |
| --- | --- |
| `-SkipWarm` | skip the sample run and model download |
| `-NoBrowser` | do not open the browser |
| `-NoFrontend` | start only the API |
| `-ForceSetup` | recreate `backend\.venv` and reinstall Python dependencies |
| `-ApiPort` / `-WebPort` | use different ports |

Logs and recorded PIDs are written to `backend\logs\demo\` (gitignored).

## Known limitations

- **No public URL.** The system is verified locally only; the deployment
  platform guidance in `README.md` requires a paid host because the API needs
  FFmpeg, several GB of model weights and a worker.
- **Diarization is disabled by default** in the generated demo configuration
  (it needs a gated Hugging Face token). Set `SAMCI_DIARIZATION_BACKEND=pyannote`
  and `SAMCI_HF_TOKEN` in `backend\.env` to enable it.
- **First run is slow** because the sentiment and summarisation models are
  downloaded and cached; later meetings are much faster.
- **Intent quality** is reported honestly in `README.md` (macro F1 0.57 on
  meeting-disjoint CV for the hybrid model; lower for the TF-IDF fallback).
