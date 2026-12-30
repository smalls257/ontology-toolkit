"""Reusable Python wrappers over the `ont` CLI for CI and worker-loop gates."""

from __future__ import annotations

import json
import shutil
import subprocess
import sys
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class GateOutcome:
    """Structured result from invoking an `ont` verification gate."""

    passed: bool
    exit_code: int
    payload: dict[str, object]
    raw_stderr: str


def _resolve_ont_bin(ont_bin: str) -> str:
    if ont_bin != "ont":
        return ont_bin
    found = shutil.which("ont")
    if found is not None:
        return found
    sibling = Path(sys.executable).parent / "ont"
    return str(sibling) if sibling.is_file() else ont_bin


def _parse_json_payload(stdout: str) -> dict[str, object] | None:
    stripped = stdout.strip()
    if not stripped:
        return None
    try:
        parsed = json.loads(stripped)
    except json.JSONDecodeError:
        return None
    return parsed if isinstance(parsed, dict) else {"value": parsed}


def _invoke_ont_gate(args: Sequence[str], *, ont_bin: str) -> GateOutcome:
    cmd = [_resolve_ont_bin(ont_bin), *args]
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, check=False)
    except OSError as exc:
        return GateOutcome(passed=False, exit_code=127, payload={"error": str(exc)}, raw_stderr=str(exc))
    payload = _parse_json_payload(proc.stdout)
    if payload is None:
        err_msg = proc.stderr.strip() or f"non-JSON stdout from `{' '.join(cmd)}`"
        return GateOutcome(
            passed=False,
            exit_code=proc.returncode or 1,
            payload={"error": err_msg, "raw_stdout": proc.stdout},
            raw_stderr=proc.stderr,
        )
    passed = proc.returncode == 0 and bool(payload.get("passed", False))
    return GateOutcome(passed=passed, exit_code=proc.returncode, payload=payload, raw_stderr=proc.stderr)


def run_static_contract_gate(
    workspace_root: Path,
    bounded_context: str,
    files: Sequence[Path],
    *,
    ont_bin: str = "ont",
) -> GateOutcome:
    """Tier 1 (<50ms): validate edited files against normative TBox design contracts."""
    if not files:
        return GateOutcome(passed=False, exit_code=2, payload={"error": "no files provided"}, raw_stderr="")
    args = [
        "validate-contract",
        *[str(f) for f in files],
        "--context",
        bounded_context,
        "--root",
        str(workspace_root),
        "--json",
    ]
    return _invoke_ont_gate(args, ont_bin=ont_bin)


def run_formal_flow_gate(
    workspace_root: Path,
    flow_id: str,
    *,
    engine: str = "bfs",
    tlc_jar: Path | None = None,
    ont_bin: str = "ont",
) -> GateOutcome:
    """Tier 2: model-check a TBox FlowSpec via BFS or TLC."""
    args = ["verify", "--flow", flow_id, "--engine", engine, "--root", str(workspace_root), "--json"]
    if tlc_jar is not None:
        args.extend(["--tlc-jar", str(tlc_jar)])
    return _invoke_ont_gate(args, ont_bin=ont_bin)


def run_trace_conformance_gate(
    workspace_root: Path,
    flow_id: str,
    trace_files: Sequence[Path],
    *,
    ont_bin: str = "ont",
) -> GateOutcome:
    """Tier 3: validate runtime JSONL execution traces against TBox contracts."""
    if not trace_files:
        return GateOutcome(passed=False, exit_code=2, payload={"error": "no trace files provided"}, raw_stderr="")
    args = [
        "validate-traces",
        *[str(t) for t in trace_files],
        "--flow",
        flow_id,
        "--root",
        str(workspace_root),
        "--json",
    ]
    return _invoke_ont_gate(args, ont_bin=ont_bin)
