# Meetings API

Turn an uploaded recording into a transcript, speaker-attributed insights and
Minutes of Meeting. Model inference always runs in a worker; the API only
validates, stores and reports state.

Run from `backend/`:

```bash
uvicorn app.main:app --host 127.0.0.1 --port 8000   # docs at /docs
python -m app.workers.worker                         # RQ worker (needs Redis)
```

## Authentication

Every meeting endpoint requires the service key configured with `SAMCI_API_KEY`,
sent as `X-API-Key` or `Authorization: Bearer <key>`:

```bash
curl -H "X-API-Key: $SAMCI_API_KEY" http://127.0.0.1:8000/api/meetings
```

If `SAMCI_API_KEY` is unset the API is open in `development`/`test` and refuses
meeting requests in `production` (500 `configuration_error`). The key is compared
in constant time and is never logged or returned.

## Endpoints

| Method | Path | Purpose |
| --- | --- | --- |
| `POST` | `/api/meetings/analyze` | Multipart upload (`file`, optional `title`, optional `description`); validates, stores and queues. `202` with `meeting_id`, `job_id`, `duplicate`. |
| `GET` | `/api/meetings` | Paginated history: `search`, repeatable `status`, `sort`, `order`, `limit`, `offset`. |
| `GET` | `/api/meetings/{id}` | Transcript, speakers, sentiment timeline, decisions, action items, summary, metrics. |
| `GET` | `/api/meetings/{id}/status` | `status`, `stage`, `progress`, `attempts`, `error`. |
| `GET` | `/api/meetings/{id}/audio` | Original recording with byte-range support; authenticated like every other meeting call. |
| `DELETE` | `/api/meetings/{id}` | Hard delete (record, artifacts, minutes, stored audio). `409` while processing. |

Supported uploads: MP3, WAV, M4A, up to `SAMCI_MAX_UPLOAD_MB` (default 500 MB).
The file is validated before a meeting exists: extension, declared MIME type,
size, and actual container/codec via ffprobe. Rejected uploads leave no files.

Identical audio (same SHA-256) that is already `pending`, `queued` or
`processing` is not queued again; the existing meeting is returned with
`duplicate: true`. A failed or completed meeting can be uploaded again.

```bash
curl -X POST -H "X-API-Key: $SAMCI_API_KEY" \
     -F "file=@meeting.mp3" -F "title=Weekly sync" \
     -F "description=Roadmap, hiring and customer feedback" \
     http://127.0.0.1:8000/api/meetings/analyze

curl -H "X-API-Key: $SAMCI_API_KEY" \
     "http://127.0.0.1:8000/api/meetings?search=weekly&status=completed&sort=created_at&order=desc&limit=20&offset=0"

curl -H "X-API-Key: $SAMCI_API_KEY" \
     http://127.0.0.1:8000/api/meetings/<id>/status

curl -H "X-API-Key: $SAMCI_API_KEY" \
     http://127.0.0.1:8000/api/meetings/<id>/audio --output recording.wav
```

## Pipeline

Queued by `RQJobRunner` on the Redis `pipeline` queue, executed by
`python -m app.workers.worker`, or on a thread pool when
`SAMCI_QUEUE_BACKEND=inline` (development/tests). Only the meeting id is sent
through Redis.

```
preprocessing -> ASR -> diarization -> alignment -> intent -> sentiment -> MoM -> persistence
```

Progress by stage: preprocessing 2, ASR 10 -> 55, diarization 60, alignment 68,
intent 76, sentiment 85, MoM 92, persistence 97, done 100.

Each stage transition is persisted in the meeting record before the stage runs,
so `/status` is truthful even if the worker dies.

### Retries and recovery

- `claim` moves `queued`/retryable `failed` to `processing` atomically and refuses
  a second claim while one is running, or after `SAMCI_JOB_MAX_ATTEMPTS`
  (default 2).
- Transient failures (model/runtime errors) re-raise, so RQ schedules the retry
  with backoff (`Retry(max=attempts-1, interval=[10, 60])`).
- Unrecoverable failures (corrupt audio, missing intent model, invalid minutes)
  end the job immediately with `status=failed`, the failing stage and the error.
- Retries are idempotent: an existing transcript is reused instead of running ASR
  again, and preprocessing recreates `processed/audio.wav` from the stored
  original if it is missing.
- The RQ job id is derived from the meeting id (`meeting-<id>`), so a duplicate
  enqueue returns the existing active job.

### Diarization

No diarization model ships enabled. `NoDiarizer` returns no intervals and a
warning; alignment then marks segments unassigned rather than inventing speakers.
`SpeakerInterval` output is the integration point for pyannote (see
`requirements-ml.txt` and `HF_TOKEN`).

## Storage

- Local always: `<data_dir>/recordings/<meeting_id>/` holds the original,
  processed audio, transcript, alignment, analysis and minutes; the meeting
  record is `<data_dir>/meetings/<meeting_id>/meeting.json`.
- Supabase Storage when `SAMCI_SUPABASE_URL` and
  `SAMCI_SUPABASE_SERVICE_ROLE_KEY` are set: the original is uploaded to
  `<bucket>/<meeting_id>/original.<ext>` (bucket default `meeting-audio`).
- Minutes go to the `meeting_minutes` table when Supabase is configured,
  otherwise to `<recordings>/<meeting_id>/minutes_of_meeting.json`.
- A half-configured Supabase is a startup error, never a silent local fallback.

`DELETE` removes the local recording tree, the Supabase object and the minutes
row. If remote deletion fails the meeting is kept and `503` is returned, so the
delete can be retried; it is never a fake success.

## Errors

All non-2xx responses use one envelope:

```json
{"error": {"code": "not_found", "message": "Meeting not found.", "details": null, "request_id": "..."}}
```

Common codes: `unauthenticated` (401), `not_found` (404), `conflict` (409),
`invalid_input` / `invalid_request` (422), `dependency_unavailable` (503),
`configuration_error` (500).
