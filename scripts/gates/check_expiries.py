#!/usr/bin/env python3
"""ONT-EXPIRY-R001 — Every exception manifest carries a machine-checked expiry.

Violation prevented: Fossil Comments in enforcement form. Any JSON ratchet with
`metrics` or text allowlist with `# expires:` under `scripts/gates` or
`scripts/ratchet` must declare valid ISO `expires`, `owner`, and `reason`.
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
from dataclasses import dataclass
from datetime import date, datetime
from pathlib import Path

EXCEPTION_DIRS = ("scripts/ratchet", "scripts/gates")
REQUIRED_FIELDS = ("expires", "owner", "reason")
OWN_SOURCE = Path(__file__).resolve()


@dataclass(frozen=True)
class DatedException:
    source: Path
    name: str
    expires: date
    owner: str
    reason: str


def main(argv: list[str] | None = None) -> int:
    args = parse_args(sys.argv[1:] if argv is None else argv)
    root = resolve_root(args.root)
    today = date.fromisoformat(args.today) if args.today else date.today()
    entries = collect_all_entries(root)
    return evaluate_entries(entries, today)


def collect_all_entries(root: Path) -> list[DatedException]:
    entries: list[DatedException] = []
    for rel_dir in EXCEPTION_DIRS:
        directory = root / rel_dir
        if not directory.is_dir():
            continue
        entries.extend(scan_directory(directory))
    return entries


def scan_directory(directory: Path) -> list[DatedException]:
    collected: list[DatedException] = []
    for path in sorted(directory.iterdir()):
        if not path.is_file():
            continue
        if path.suffix == ".json":
            collected.extend(harvest_json_file(path))
        elif path.suffix == ".txt":
            collected.extend(harvest_text_header(path))
    return collected


def harvest_json_file(path: Path) -> list[DatedException]:
    payload = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(payload, dict) or "metrics" not in payload:
        return []
    return [build_entry(path, name, body) for name, body in payload["metrics"].items()]


def harvest_text_header(path: Path) -> list[DatedException]:
    fields = extract_comment_fields(path.read_text(encoding="utf-8"))
    if "expires" not in fields:
        return []
    return [build_entry(path, path.name, fields)]


def extract_comment_fields(content: str) -> dict[str, str]:
    fields: dict[str, str] = {}
    for line in content.splitlines():
        if not line.startswith("#"):
            continue
        parse_header_line(line.lstrip("# ").strip(), fields)
    return fields


def parse_header_line(stripped: str, fields: dict[str, str]) -> None:
    for key in REQUIRED_FIELDS:
        if stripped.lower().startswith(f"{key}:"):
            fields[key] = stripped.split(":", 1)[1].strip()


def build_entry(source: Path, name: str, body: dict[str, str]) -> DatedException:
    missing = [f for f in REQUIRED_FIELDS if not body.get(f)]
    if missing:
        raise SystemExit(f"ONT-EXPIRY-R001: {source} ({name}) missing {missing}")
    parsed_date = parse_iso_date(source, name, body["expires"])
    return DatedException(source, name, parsed_date, body["owner"], body["reason"])


def parse_iso_date(source: Path, name: str, raw_date: str) -> date:
    try:
        return datetime.strptime(raw_date, "%Y-%m-%d").date()
    except ValueError as exc:
        raise SystemExit(f"ONT-EXPIRY-R001: {source} ({name}) invalid ISO date {raw_date!r}") from exc


def evaluate_entries(entries: list[DatedException], today: date) -> int:
    expired = [e for e in entries if e.expires < today]
    for item in expired:
        print(
            f"ONT-EXPIRY-R001 EXPIRED: {item.source.name}:{item.name} expired {item.expires} "
            f"(owner: {item.owner}; reason: {item.reason})",
            file=sys.stderr,
        )
    if expired:
        return 1
    print(f"ONT-EXPIRY-R001: OK — {len(entries)} dated exception(s), 0 expired.")
    return 0


def resolve_root(explicit_root: str | None) -> Path:
    if explicit_root:
        return Path(explicit_root).resolve()
    top = subprocess.check_output(["git", "rev-parse", "--show-toplevel"], cwd=OWN_SOURCE.parent, text=True)
    return Path(top.strip())


def parse_args(argv: list[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="ONT-EXPIRY-R001 exception expiry checker")
    parser.add_argument("--root", help="repository root")
    parser.add_argument("--today", help="override YYYY-MM-DD for deterministic testing")
    return parser.parse_args(argv)


if __name__ == "__main__":
    raise SystemExit(main())
