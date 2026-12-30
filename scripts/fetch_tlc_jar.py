#!/usr/bin/env python3
"""SHA256-pinned TLC v1.7.4 installer and checksum verifier.

Anchors default destination to `<repo_root>/.tools/tla2tools.jar` via
`Path(__file__).resolve()` (never cwd, per ONT-GUARD-R001).
"""

from __future__ import annotations

import argparse
import hashlib
import sys
import urllib.request
from collections.abc import Sequence
from pathlib import Path

TLC_VERSION = "1.7.4"
TLC_URL = "https://github.com/tlaplus/tlaplus/releases/download/v1.7.4/tla2tools.jar"
TLC_SHA256 = "936a262061c914694dfd669a543be24573c45d5aa0ff20a8b96b23d01e050e88"

_REPO_ROOT = Path(__file__).resolve().parent.parent
_DEFAULT_DEST = _REPO_ROOT / ".tools" / "tla2tools.jar"
_CHUNK_BYTES = 65536


def verify_jar_sha256(jar_path: Path, expected_sha256: str = TLC_SHA256) -> bool:
    """Return True iff `jar_path` exists as a file and matches `expected_sha256`."""
    if not jar_path.is_file():
        return False
    digest = hashlib.sha256()
    with jar_path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(_CHUNK_BYTES), b""):
            digest.update(chunk)
    return digest.hexdigest().lower() == expected_sha256.lower()


def _download_atomic(url: str, dest_path: Path) -> Path:
    dest_path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = dest_path.with_suffix(".tmp")
    try:
        with urllib.request.urlopen(url, timeout=60) as resp, tmp_path.open("wb") as out:
            for chunk in iter(lambda: resp.read(_CHUNK_BYTES), b""):
                out.write(chunk)
    except OSError as exc:
        tmp_path.unlink(missing_ok=True)
        raise RuntimeError(f"Failed to download TLC {TLC_VERSION} from {url}: {exc}") from exc
    return tmp_path


def ensure_tlc_jar(dest_path: Path, verify_only: bool = False) -> Path:
    """Verify an existing TLC jar or atomically download and pin v1.7.4."""
    if dest_path.exists():
        if verify_jar_sha256(dest_path):
            return dest_path
        dest_path.unlink(missing_ok=True)
        raise RuntimeError(f"Checksum mismatch for {dest_path}; deleted corrupt jar.")
    if verify_only:
        raise RuntimeError(f"TLC jar not found at {dest_path} (verify-only mode).")
    tmp_path = _download_atomic(TLC_URL, dest_path)
    if not verify_jar_sha256(tmp_path):
        tmp_path.unlink(missing_ok=True)
        raise RuntimeError(f"Downloaded TLC jar failed SHA256 verification ({TLC_SHA256}).")
    tmp_path.replace(dest_path)
    return dest_path


def _parse_args(argv: Sequence[str] | None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Verify or install SHA256-pinned TLC v1.7.4.")
    parser.add_argument("--dest", type=Path, default=_DEFAULT_DEST, help="Destination path for tla2tools.jar.")
    parser.add_argument("--verify-only", action="store_true", help="Verify existing jar without downloading.")
    return parser.parse_args(list(argv) if argv is not None else None)


def main(argv: Sequence[str] | None = None) -> int:
    """CLI entrypoint for TLC jar verification and installation."""
    args = _parse_args(argv)
    try:
        resolved = ensure_tlc_jar(args.dest, verify_only=args.verify_only)
    except RuntimeError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1
    print(f"OK: TLC v{TLC_VERSION} verified at {resolved} (sha256={TLC_SHA256})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
