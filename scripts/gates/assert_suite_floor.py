#!/usr/bin/env python3
"""ONT-FLOOR-R001 — Assert a test suite summary clears its minimum passed floor.

Violation prevented: Silent Fallback (Sensor). pytest exits 0 when all tests are
skipped or deselected; binding to the final summary line proves tests truly ran.
"""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path

GATES_DIR = Path(__file__).resolve().parent
DEFAULT_FLOORS_PATH = GATES_DIR / "suite_floors.json"
_PYTEST_COUNT = re.compile(r"(\d+) (passed|failed|skipped)\b")


class SummaryUnparseable(RuntimeError):
    """Raised when a test log lacks a valid final pytest summary line."""


def main(argv: list[str]) -> int:
    if len(argv) not in (3, 4):
        print("usage: assert_suite_floor.py <suite> <log-path> [floors-json]", file=sys.stderr)
        return 2
    floors_file = Path(argv[3]) if len(argv) == 4 else DEFAULT_FLOORS_PATH
    return verify_suite_log(argv[1], Path(argv[2]), floors_file)


def verify_suite_log(suite: str, log_path: Path, floors_file: Path) -> int:
    floors = json.loads(floors_file.read_text(encoding="utf-8"))
    if suite not in floors or not log_path.is_file():
        print(f"ONT-FLOOR-R001: missing floor or log for {suite!r}", file=sys.stderr)
        return 1
    try:
        counts = parse_summary(log_path.read_text(encoding="utf-8"))
    except SummaryUnparseable as exc:
        print(f"ONT-FLOOR-R001 ({suite}): {exc}", file=sys.stderr)
        return 1
    ok, reason = meets_floor(counts, floors[suite])
    print(f"ONT-FLOOR-R001 ({suite}): {counts} floor={floors[suite]} -> {'OK' if ok else 'FAIL'} ({reason})")
    return 0 if ok else 1


def parse_summary(text: str) -> dict[str, int]:
    nonblank = [line for line in text.splitlines() if line.strip()]
    final_line = nonblank[-1] if nonblank else ""
    counts = {"passed": 0, "failed": 0, "skipped": 0}
    matches = _PYTEST_COUNT.findall(final_line)
    if not matches:
        raise SummaryUnparseable("no pytest summary counts found on final output line")
    for number, label in matches:
        counts[label] = int(number)
    return counts


def meets_floor(counts: dict[str, int], floor: dict[str, int]) -> tuple[bool, str]:
    if counts["failed"] > 0:
        return False, f"{counts['failed']} failed"
    if counts["passed"] < floor["min_passed"]:
        return False, f"only {counts['passed']} passed (floor {floor['min_passed']})"
    if counts["skipped"] > floor["max_skipped"]:
        return False, f"{counts['skipped']} skipped (max {floor['max_skipped']})"
    return True, "ok"


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
