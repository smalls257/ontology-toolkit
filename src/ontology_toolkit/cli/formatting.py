"""Output formatting and error emission helpers for the `ont` CLI."""

from __future__ import annotations

import json
from dataclasses import asdict, is_dataclass
from pathlib import Path
from typing import Any

import typer


def to_jsonable(value: Any) -> Any:
    """Convert frozen dataclasses, Paths, and tuples into JSON-serializable primitives."""
    if is_dataclass(value) and not isinstance(value, type):
        return {k: to_jsonable(v) for k, v in asdict(value).items()}
    if isinstance(value, Path):
        return str(value)
    if isinstance(value, (tuple, list)):
        return [to_jsonable(item) for item in value]
    if isinstance(value, dict):
        return {str(k): to_jsonable(v) for k, v in value.items()}
    return value


def emit_json(payload: Any) -> None:
    """Print JSON-serialized payload to stdout."""
    typer.echo(json.dumps(to_jsonable(payload), indent=2, sort_keys=False))


def fail_cli(message: str, as_json: bool = False, code: str = "cli_error") -> typer.Exit:
    """Emit an error message and return a non-zero Typer Exit."""
    if as_json:
        emit_json({"error": message, "code": code})
    else:
        typer.echo(f"Error [{code}]: {message}", err=True)
    return typer.Exit(code=1)


def unwrap_or_exit(result: Any, as_json: bool = False) -> Any:
    """Return Ok.value or raise typer.Exit(1) on Err."""
    if result.is_ok:
        return result.value
    raise fail_cli(result.error, as_json=as_json, code=result.code)


def require_initialized_root(root: Path, as_json: bool = False) -> None:
    """Fail cleanly before any workspace lock or I/O if .ontology/config.yaml is missing."""
    if not (root / ".ontology" / "config.yaml").is_file():
        raise fail_cli(
            "workspace is not initialized; run 'ont init' first",
            as_json=as_json,
            code="workspace_not_initialized",
        )


def format_scan_summary(
    facts_count: int,
    proposals_count: int,
    alerts_count: int,
    collisions_count: int,
    coverage_state: str,
) -> str:
    """Format human-readable scan summary."""
    return (
        f"Scan complete: {facts_count} facts, {proposals_count} proposals, "
        f"{alerts_count} drift alerts, {collisions_count} polysemy collisions "
        f"(coverage={coverage_state})."
    )


def format_verify_summary(verdict: Any) -> str:
    """Format human-readable verification verdict and counterexample steps."""
    status = "PASSED" if verdict.passed else "FAILED"
    lines = [
        f"Verification {status} [{verdict.engine}] flow={verdict.flow_id} "
        f"states={verdict.states_explored} transitions={verdict.transitions_explored}"
    ]
    if verdict.violated_invariant:
        lines.append(f"Violated invariant: {verdict.violated_invariant}")
    for step in verdict.counterexample:
        lines.append(
            f"  step {step.index}: {step.actor} -> {step.action} | {step.state_snapshot} ({step.explanation})"
        )
    return "\n".join(lines)


def format_contract_summary(report: Any) -> str:
    """Format human-readable design-contract validation report."""
    status = "PASSED" if report.passed else "FAILED"
    lines = [f"Contract validation {status}: {len(report.checked_files)} file(s), {len(report.violations)} violation(s)."]
    for v in report.violations:
        loc = f"{v.file_path}:{v.line_number}" if v.line_number else v.file_path
        lines.append(f"  [{v.rule_id}] {loc}: {v.finding} -> {v.remediation}")
    return "\n".join(lines)


def format_trace_summary(verdict: Any) -> str:
    """Format human-readable trace validation verdict."""
    status = "PASSED" if verdict.passed else "FAILED"
    lines = [f"Trace validation {status}: flow={verdict.flow_id} events={verdict.events_checked}"]
    if verdict.reason:
        lines.append(f"Reason (index={verdict.rejected_at_index}): {verdict.reason}")
    if verdict.uninstrumented_writes:
        lines.append(f"Uninstrumented writes: {', '.join(verdict.uninstrumented_writes)}")
    return "\n".join(lines)
