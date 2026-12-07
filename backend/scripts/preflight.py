"""Check that every external service the backend needs is ready.

Run from ``backend/``::

    python scripts/preflight.py

It reads ``backend/.env`` (or the process environment) and verifies, without
changing anything:

* the PostgreSQL/Supabase database and the tables/indexes from the shared schema
* Supabase REST with the service role key, plus the private storage bucket
* Redis, the queue backend setting and listening RQ workers
* the Hugging Face token and access to the configured pyannote model

Exit code ``0`` means every required service is usable; ``1`` means something is
missing or broken, with the exact fix printed below the check list.
"""

from __future__ import annotations

import sys
from pathlib import Path

# Make ``app`` importable when the script is run as ``python scripts/...``.
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.core.config import BACKEND_DIR, Settings  # noqa: E402
from app.preflight import run_preflight  # noqa: E402


def main(argv: list[str] | None = None) -> int:
    # No arguments today; the signature keeps argv for future flags.
    del argv
    settings = Settings()
    report = run_preflight(settings)

    env_file = Path(str(settings.model_config.get("env_file") or BACKEND_DIR / ".env"))
    print(f"SAMCI preflight - reading {env_file}")
    print(f"database={settings.postgres_table!r} minutes={settings.mom_table!r} "
          f"bucket={settings.supabase_storage_bucket!r} queue={settings.queue_backend}")
    print()
    print(report.render())
    return 0 if report.ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
