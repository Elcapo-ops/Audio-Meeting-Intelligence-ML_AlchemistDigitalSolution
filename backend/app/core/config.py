"""Typed application settings.

Every value comes from the process environment or ``backend/.env`` (which is
git-ignored). Nothing here has a production default that could silently expose
the application, and secrets have no defaults at all.
"""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import Field, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

BACKEND_DIR = Path(__file__).resolve().parents[2]

LogLevel = Literal["DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"]
AppEnv = Literal["development", "test", "staging", "production"]


class Settings(BaseSettings):
    """Application configuration.

    Values are read from environment variables first, then from ``backend/.env``.
    Unknown variables are ignored so a shared ``.env`` can carry settings that
    later modules (ML, persistence) will consume.
    """

    # Variables are namespaced (SAMCI_PORT, SAMCI_APP_ENV, ...) because generic
    # names such as PORT, HOST and DEBUG are commonly injected by IDEs, shells
    # and hosting tooling. An ambient PORT=0 previously crashed startup during
    # validation; the prefix makes configuration explicit and collision-free.
    model_config = SettingsConfigDict(
        env_prefix="SAMCI_",
        env_file=str(BACKEND_DIR / ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )

    # --- Application -----------------------------------------------------
    app_name: str = "Smart Audio Meeting & Call Intelligence Engine"
    app_version: str = "0.1.0"
    app_env: AppEnv = "development"
    debug: bool = False
    api_v1_prefix: str = "/api/v1"
    host: str = "127.0.0.1"
    port: int = Field(default=8000, ge=1, le=65535)

    # --- Logging ---------------------------------------------------------
    log_level: LogLevel = "INFO"
    log_json: bool = True

    # --- CORS ------------------------------------------------------------
    # Comma-separated list. A wildcard is rejected: credentials + "*" is an
    # unsafe combination and the frontend always has a known origin.
    cors_origins: str = "http://localhost:3000,http://127.0.0.1:3000"
    cors_allow_credentials: bool = False

    # --- Uploads (enforced from the ingestion module) --------------------
    max_upload_mb: int = Field(default=500, ge=1, le=4096)
    allowed_audio_mime_types: str = "audio/mpeg,audio/wav,audio/x-wav,audio/mp4,audio/x-m4a"

    # --- Audio ingestion / preprocessing ---------------------------------
    data_dir: Path = BACKEND_DIR / "data"
    ffmpeg_dir: str | None = None
    audio_target_sample_rate: int = Field(default=16000, ge=8000, le=48000)
    audio_target_peak_dbfs: float = Field(default=-1.0, ge=-30.0, le=0.0)
    audio_max_gain_db: float = Field(default=20.0, ge=0.0, le=60.0)
    audio_min_duration_s: float = Field(default=1.0, gt=0, le=600)
    audio_short_duration_s: float = Field(default=10.0, gt=0, le=3600)
    audio_noise_reduction: bool = False
    audio_noise_reduction_db: float = Field(default=12.0, ge=1.0, le=40.0)

    # --- ASR (Faster-Whisper, module M2) ---------------------------------
    # Model size or a local path. "base" keeps CPU inference usable on a laptop;
    # "small" is more accurate. Models download on first inference only.
    asr_model: str = "base"
    asr_device: Literal["auto", "cpu", "cuda"] = "auto"
    asr_compute_type: str = "auto"
    # None = detect the language per recording. Empty values become None.
    asr_language: str | None = None
    asr_beam_size: int = Field(default=5, ge=1, le=10)
    asr_vad_filter: bool = True
    asr_word_timestamps: bool = False
    # 0 = CTranslate2 picks a sensible thread count.
    asr_cpu_threads: int = Field(default=0, ge=0, le=64)
    asr_num_workers: int = Field(default=1, ge=1, le=8)
    # true = never contact the Hugging Face Hub (offline/air-gapped runs).
    asr_local_files_only: bool = False
    # Default: <data_dir>/models. Empty values become None.
    model_cache_dir: str | None = None

    # --- Intent classification (sentence-level meeting intent) -----------
    # "tfidf_logreg" is the default backend (TF-IDF + logistic regression);
    # "distilbert" uses the optional fine-tuned transformer and needs
    # transformers/torch installed; "hybrid" blends both models.
    intent_backend: Literal["tfidf_logreg", "distilbert", "hybrid"] = "tfidf_logreg"
    # Root that holds one directory per trained model version.
    intent_model_root: Path = BACKEND_DIR / "artifacts" / "intent"
    # The model version used for inference.
    intent_model_version: str = "v1.0.0"
    # Promote explicit decision statements ("we decided to ...") to
    # KEY_DECISION when the model already gives that class some probability.
    intent_decision_cues: bool = True
    # Labelled dataset used by the training CLI.
    intent_dataset_path: Path = BACKEND_DIR / "datasets" / "intent" / "ami_intent_dev.jsonl"

    # --- Minutes of meeting (summarisation) -------------------------------
    # Supabase table holding one upserted document per meeting; the row
    # columns are documented in app/repositories/minutes.py.
    mom_table: str = Field(default="meeting_minutes", min_length=1, max_length=128)
    # Long transcripts are processed in chunks of at most this many characters.
    mom_max_chunk_chars: int = Field(default=6000, ge=200, le=200_000)
    # Abstractive summarisation rewrites each excerpt with a local seq2seq
    # checkpoint; with it off every summary sentence stays extractive.
    mom_abstractive: bool = False
    # Checkpoint for the abstractive summary; empty uses the service default
    # (sshleifer/distilbart-cnn-12-6).
    mom_summarizer_model: str | None = None
    mom_summarizer_device: str = "cpu"
    mom_request_timeout_s: float = Field(default=10.0, gt=0, le=120)

    # --- Meetings API and processing pipeline ---------------------------
    # When unset the API is open in development/test and refuses to start
    # requests in production (see app.api.deps.require_api_key).
    api_key: str | None = None
    # Where the meetings resource is mounted (the contract is /api/meetings).
    meetings_api_prefix: str = "/api"
    # Total attempts per meeting, including the first one.
    job_max_attempts: int = Field(default=2, ge=1, le=5)
    # none = no speaker attribution (UnconfiguredDiarizer).
    # pyannote = real diarization via pyannote.audio; requires SAMCI_HF_TOKEN and
    # accepted model terms on Hugging Face.
    diarization_backend: Literal["none", "pyannote"] = "none"
    pyannote_model: str = "pyannote/speaker-diarization-3.1"
    hf_token: str | None = None
    supabase_storage_bucket: str = Field(
        default="meeting-audio", min_length=1, max_length=100
    )
    supabase_storage_timeout_s: float = Field(default=30.0, gt=0, le=300)

    # --- Redis / background workers --------------------------------------
    redis_url: str = "redis://127.0.0.1:6379/0"
    redis_socket_timeout: float = Field(default=5.0, gt=0, le=60)
    queue_backend: Literal["redis", "inline"] = "redis"
    queue_namespace: str = "samci"

    # --- Supabase / PostgreSQL (consumed by the persistence module) -------
    # Optional at this stage so the foundation boots without a database.
    supabase_url: str | None = None
    supabase_anon_key: str | None = None
    supabase_service_role_key: str | None = None
    # PostgreSQL (Supabase pooler or any PostgreSQL) used by the meeting
    # repository when set; local JSON files are used otherwise.
    database_url: str | None = None
    postgres_table: str = Field(
        default="meetings", min_length=1, max_length=63, pattern=r"^[a-z_][a-z0-9_]*$"
    )

    @field_validator("log_level", mode="before")
    @classmethod
    def _normalise_log_level(cls, value: object) -> object:
        """Accept ``debug`` as well as ``DEBUG``."""
        return value.strip().upper() if isinstance(value, str) else value

    @field_validator(
        "asr_language", "model_cache_dir", "api_key", "hf_token", mode="before"
    )
    @classmethod
    def _blank_optional_string_to_none(cls, value: object) -> object:
        """Treat ``SAMCI_ASR_LANGUAGE=`` in .env as "not set", not as ""."""
        return None if isinstance(value, str) and not value.strip() else value

    @property
    def is_production(self) -> bool:
        return self.app_env == "production"

    @property
    def cors_origin_list(self) -> list[str]:
        """Parsed, de-duplicated origins in declaration order."""
        origins: list[str] = []
        for raw in self.cors_origins.split(","):
            origin = raw.strip().rstrip("/")
            if origin and origin not in origins:
                origins.append(origin)
        return origins

    @property
    def allowed_audio_mime_list(self) -> list[str]:
        return [mime.strip().lower() for mime in self.allowed_audio_mime_types.split(",") if mime.strip()]

    @property
    def recordings_dir(self) -> Path:
        """Root of the local recording store (originals + processed artifacts)."""
        return Path(self.data_dir) / "recordings"

    @property
    def models_dir(self) -> Path:
        """Where Faster-Whisper downloads and caches models."""
        return Path(self.model_cache_dir) if self.model_cache_dir else Path(self.data_dir) / "models"

    @property
    def intent_model_dir(self) -> Path:
        """Directory of the configured intent model version."""
        return Path(self.intent_model_root) / self.intent_model_version

    @model_validator(mode="after")
    def _validate_security_posture(self) -> Settings:
        origins = self.cors_origin_list
        if not origins:
            raise ValueError("CORS_ORIGINS must list at least one origin.")

        for origin in origins:
            if origin == "*":
                raise ValueError(
                    "CORS_ORIGINS must not contain '*': list the exact frontend origins instead."
                )
            if not origin.startswith(("http://", "https://")):
                raise ValueError(f"CORS origin {origin!r} must start with http:// or https://.")

        if self.is_production and self.debug:
            raise ValueError("DEBUG must be false when APP_ENV=production.")

        return self

    def safe_summary(self) -> dict[str, object]:
        """Configuration that is safe to log or return over HTTP (no secrets)."""
        return {
            "app_env": self.app_env,
            "app_version": self.app_version,
            "debug": self.debug,
            "log_level": self.log_level,
            "queue_backend": self.queue_backend,
            "redis_configured": bool(self.redis_url),
            "cors_origins": self.cors_origin_list,
            "supabase_configured": bool(self.supabase_url),
            "database_configured": bool(self.database_url),
            "diarization_backend": self.diarization_backend,
            "api_key_configured": bool(self.api_key),
        }


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Process-wide settings singleton."""
    return Settings()
