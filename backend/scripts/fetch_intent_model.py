"""Move the fine-tuned intent weights in and out of git.

The hybrid intent model (``artifacts/intent/v1.1.0``) is a small TF-IDF pipeline
plus a 267 MB DistilBERT checkpoint. GitHub rejects files above 100 MB, so the
checkpoint travels as a release asset while the rest of the artifact stays in
the repository.

Pack it on the machine that trained it::

    python scripts/fetch_intent_model.py --pack ../intent-v1.1.0-model.tar.gz

Upload that file to a GitHub Release, then restore it after cloning::

    python scripts/fetch_intent_model.py --url https://github.com/<org>/<repo>/releases/download/<tag>/intent-v1.1.0-model.tar.gz

``--check`` reports whether the weights are present. The URL can also come from
``SAMCI_INTENT_MODEL_URL`` so a container image can fetch them at build time.
"""

from __future__ import annotations

import argparse
import os
import shutil
import sys
import tarfile
import tempfile
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parents[1]
ARTIFACTS_DIR = BACKEND_DIR / "artifacts" / "intent"
DEFAULT_VERSION = "v1.1.0"
WEIGHTS_NAME = "model.safetensors"


def weights_path(version: str) -> Path:
    """Path of the checkpoint inside this checkout."""
    return ARTIFACTS_DIR / version / "transformer" / WEIGHTS_NAME


def check(version: str) -> int:
    path = weights_path(version)
    if path.is_file():
        size = path.stat().st_size / (1024 * 1024)
        print(f"present: {path} ({size:.0f} MB)")
        return 0
    print(f"missing: {path}")
    print(f"restore it with: python scripts/fetch_intent_model.py --url <release-asset-url>")
    return 1


def pack(version: str, destination: Path) -> Path:
    """Write ``<version>/transformer/...`` as a .tar.gz for a release asset."""
    transformer = ARTIFACTS_DIR / version / "transformer"
    if not transformer.is_dir():
        raise SystemExit(f"no trained transformer at {transformer}")
    destination = destination.expanduser().resolve()
    destination.parent.mkdir(parents=True, exist_ok=True)
    with tarfile.open(destination, "w:gz") as archive:
        archive.add(transformer, arcname=f"{version}/transformer")
    size = destination.stat().st_size / (1024 * 1024)
    print(f"wrote {destination} ({size:.0f} MB)")
    print("upload it as a GitHub Release asset, then share the download URL.")
    return destination


def fetch(url: str, version: str) -> Path:
    """Download a packed artifact and extract only ``<version>/...`` entries."""
    import httpx

    target = ARTIFACTS_DIR / version
    target.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory() as tmp:
        archive_path = Path(tmp) / "intent-model.tar.gz"
        print(f"downloading {url}")
        with httpx.stream("GET", url, follow_redirects=True, timeout=120.0) as response:
            response.raise_for_status()
            with archive_path.open("wb") as handle:
                for chunk in response.iter_bytes():
                    handle.write(chunk)
        with tarfile.open(archive_path, "r:gz") as archive:
            for member in archive.getmembers():
                name = member.name.replace("\\", "/")
                if name.startswith("/") or ".." in Path(name).parts:
                    raise SystemExit(f"refusing unsafe archive member: {member.name}")
                if not (name == version or name.startswith(f"{version}/")):
                    continue
                archive.extract(member, path=target.parent, filter="data")
    path = weights_path(version)
    if not path.is_file():
        raise SystemExit(f"archive did not contain {version}/{WEIGHTS_NAME}")
    size = path.stat().st_size / (1024 * 1024)
    print(f"restored {path} ({size:.0f} MB)")
    return path


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--version", default=DEFAULT_VERSION, help="artifact version (default v1.1.0)")
    parser.add_argument("--check", action="store_true", help="report whether the weights exist")
    parser.add_argument("--pack", metavar="DEST", help="write a release tarball from this checkout")
    parser.add_argument("--url", help="download and extract a release tarball (or SAMCI_INTENT_MODEL_URL)")
    args = parser.parse_args(argv)

    if args.pack:
        pack(args.version, Path(args.pack))
        return 0
    if args.check:
        return check(args.version)
    url = args.url or os.environ.get("SAMCI_INTENT_MODEL_URL", "")
    if not url:
        parser.error("pass --url, --pack or --check")
    fetch(url, args.version)
    return 0


if __name__ == "__main__":
    sys.exit(main())
