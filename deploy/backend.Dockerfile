# Backend image for the hosted demo (Hugging Face Spaces, Render, Fly.io).
#
#   docker build -f deploy/backend.Dockerfile -t samci-api .
#   docker run --rm -p 7860:7860 --env-file backend/.env samci-api
#
# Build from the repository root so the COPY paths resolve. Runtime settings come
# from environment variables; nothing secret is baked into the image.

FROM python:3.14-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    HF_HOME=/data/hf \
    SAMCI_HOST=0.0.0.0 \
    SAMCI_PORT=7860 \
    SAMCI_DATA_DIR=/data/recordings \
    SAMCI_QUEUE_BACKEND=inline \
    SAMCI_ASR_DEVICE=cpu \
    SAMCI_ASR_COMPUTE_TYPE=int8 \
    SAMCI_ASR_VAD_FILTER=false

RUN apt-get update \
 && apt-get install -y --no-install-recommends ffmpeg libsndfile1 curl \
 && rm -rf /var/lib/apt/lists/*

WORKDIR /app

# Heavy ML stack first so the layer caches across source edits.
COPY backend/requirements.txt backend/requirements-ml.txt ./
RUN pip install -r requirements.txt -r requirements-ml.txt

COPY backend/app ./app
COPY backend/artifacts ./artifacts
COPY backend/datasets ./datasets
COPY backend/scripts ./scripts

# The 267 MB fine-tuned checkpoint is a release asset, not a commit.
ARG INTENT_MODEL_URL=""
RUN if [ -n "$INTENT_MODEL_URL" ]; then \
        python scripts/fetch_intent_model.py --url "$INTENT_MODEL_URL"; \
    fi

# Hugging Face Spaces runs the container as uid 1000.
RUN useradd -m -u 1000 app && mkdir -p /data && chown -R app:app /data /app
USER app

EXPOSE 7860
CMD ["python", "-m", "uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "7860"]
