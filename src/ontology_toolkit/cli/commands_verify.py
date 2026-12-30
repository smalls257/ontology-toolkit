"""Formal verification and runtime trace validation CLI handlers."""

from __future__ import annotations

import json
from pathlib import Path

import typer

from ontology_toolkit.cli.formatting import (
    emit_json,
    fail_cli,
    format_trace_summary,
    format_verify_summary,
    unwrap_or_exit,
)
from ontology_toolkit.domain import BoundedContextTBox, EntitySpec, FlowSpec, TraceEvent
from ontology_toolkit.store import OntologyWorkspace, decode_trace_event
from ontology_toolkit.verify import validate_execution_traces, verify_flow_bfs, verify_flow_tlc


def run_verify(
    root: Path,
    flow_id: str,
    engine: str,
    tlc_jar: Path | None,
    as_json: bool,
) -> None:
    """Verify a FlowSpec using explicit-state BFS or TLC."""
    if engine not in ("bfs", "tlc"):
        raise fail_cli(f"unsupported engine {engine!r}; expected 'bfs' or 'tlc'", as_json, "invalid_engine")
    tboxes = unwrap_or_exit(OntologyWorkspace(root).load_all_tboxes(), as_json)
    flow, entities = _find_flow_and_entities(tboxes, flow_id, as_json)
    res = (
        verify_flow_bfs(flow, entities)
        if engine == "bfs"
        else verify_flow_tlc(flow, entities, tlc_jar_path=tlc_jar, auto_discover_jar=(tlc_jar is None))
    )
    verdict = unwrap_or_exit(res, as_json)
    if as_json:
        emit_json(verdict)
    else:
        typer.echo(format_verify_summary(verdict))
    if not verdict.passed:
        raise typer.Exit(code=1)


def run_validate_traces(
    root: Path,
    flow_id: str,
    trace_files: list[Path],
    all_traces: bool = False,
    save_regression: str | None = None,
    as_json: bool = False,
) -> None:
    """Validate JSONL runtime execution traces against TBox contracts and observed facts."""
    if not trace_files and not all_traces:
        raise fail_cli("provide trace file(s) or --all", as_json, "invalid_args")
    if save_regression is not None and len(trace_files) != 1:
        raise fail_cli("--save-regression requires exactly one trace file", as_json, "invalid_args")
    workspace = OntologyWorkspace(root)
    tboxes = unwrap_or_exit(workspace.load_all_tboxes(), as_json)
    observed = unwrap_or_exit(workspace.load_observed_facts(), as_json)
    flow, entities = _find_flow_and_entities(tboxes, flow_id, as_json)
    traces = _collect_traces(workspace, trace_files, all_traces, save_regression, as_json)
    verdict = validate_execution_traces(flow, entities, traces, observed_facts=observed)
    if as_json:
        emit_json(verdict)
    else:
        typer.echo(format_trace_summary(verdict))
    if not verdict.passed or verdict.uninstrumented_writes:
        raise typer.Exit(code=1)


def _collect_traces(
    workspace: OntologyWorkspace,
    trace_files: list[Path],
    all_traces: bool,
    save_regression: str | None,
    as_json: bool,
) -> list[tuple[TraceEvent, ...]]:
    traces = [_load_trace_jsonl(path, as_json) for path in trace_files]
    if save_regression is not None:
        unwrap_or_exit(workspace.save_regression_trace(save_regression, traces[0]), as_json)
    if all_traces:
        committed = unwrap_or_exit(workspace.load_regression_traces(), as_json)
        traces.extend(committed.values())
    if not traces:
        raise fail_cli("no traces found to validate", as_json, "no_traces_found")
    return traces


def _find_flow_and_entities(
    tboxes: tuple[BoundedContextTBox, ...],
    flow_id: str,
    as_json: bool,
) -> tuple[FlowSpec, tuple[EntitySpec, ...]]:
    entities = tuple(entity for tbox in tboxes for entity in tbox.entities)
    for tbox in tboxes:
        for flow in tbox.flows:
            if flow.flow_id == flow_id:
                return flow, entities
    raise fail_cli(f"flow {flow_id!r} not found in workspace TBoxes", as_json, "flow_not_found")


def _load_trace_jsonl(path: Path, as_json: bool) -> tuple[TraceEvent, ...]:
    if not path.is_file():
        raise fail_cli(f"trace file not found: {path}", as_json, "file_not_found")
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except (OSError, UnicodeDecodeError) as exc:
        raise fail_cli(f"failed to read trace file {path}: {exc}", as_json, "io_error") from exc
    events: list[TraceEvent] = []
    for line_no, raw_line in enumerate(lines, start=1):
        stripped = raw_line.strip()
        if not stripped:
            continue
        events.append(_parse_trace_line(stripped, path, line_no, as_json))
    return tuple(events)


def _parse_trace_line(line: str, path: Path, line_no: int, as_json: bool) -> TraceEvent:
    try:
        raw = json.loads(line)
    except json.JSONDecodeError as exc:
        raise fail_cli(f"invalid JSON at {path}:{line_no}: {exc}", as_json, "json_decode_error") from exc
    res = decode_trace_event(raw)
    if not res.is_ok:
        raise fail_cli(f"malformed TraceEvent at {path}:{line_no}: {res.error}", as_json, res.code)
    return res.value
