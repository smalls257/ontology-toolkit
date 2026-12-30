"""Verification MCP tools (design contract, flow model-checking, runtime traces)."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import asdict
from pathlib import Path
from typing import Any

from mcp.server.mcpserver import MCPServer

from ontology_toolkit.domain import BoundedContextTBox, EntitySpec, Err, FlowSpec, Ok, Result, TraceEvent
from ontology_toolkit.governance import validate_design_contract as run_contract_linter
from ontology_toolkit.store import OntologyWorkspace, decode_trace_event
from ontology_toolkit.verify import validate_execution_traces, verify_flow_bfs, verify_flow_tlc


def register_verify_tools(server: MCPServer, workspace: OntologyWorkspace, workspace_root: Path) -> None:
    """Register the 3 verification tools on `server`."""

    @server.tool()
    def validate_design_contract(bounded_context: str, changed_files: list[str]) -> dict[str, object]:
        """Lint changed files against cross-context SQL locks and canonical alias rules."""
        return _exec_validate_contract(workspace, workspace_root, bounded_context, changed_files)

    @server.tool()
    def verify_flow(flow_id: str, engine: str = "bfs") -> dict[str, object]:
        """Model-check a TBox flow using BFS or TLA+/TLC."""
        return _exec_verify_flow(workspace, flow_id, engine)

    @server.tool()
    def validate_traces(
        flow_id: str,
        trace_events: list[dict[str, object]] | None = None,
        include_saved_regressions: bool = False,
    ) -> dict[str, object]:
        """Validate runtime execution traces and AST writes against a TBox flow."""
        return _exec_validate_traces(workspace, flow_id, trace_events, include_saved_regressions)


def _err(error: str, code: str) -> dict[str, object]:
    return {"ok": False, "error": error, "code": code}


def _from_res(res: Result[Any]) -> dict[str, object]:
    return _err(res.error, res.code)


def _read_workspace_files(workspace_root: Path, changed_files: list[str]) -> Result[dict[str, str]]:
    root_resolved = workspace_root.resolve()
    contents: dict[str, str] = {}
    for rel_path in changed_files:
        candidate = (root_resolved / rel_path).resolve()
        if not candidate.is_relative_to(root_resolved):
            return Err(error=f"path escapes workspace root: {rel_path}", code="invalid_path")
        try:
            contents[rel_path] = candidate.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError) as exc:
            return Err(error=f"failed to read {rel_path}: {exc}", code="file_read_error")
    return Ok(contents)


def _exec_validate_contract(
    workspace: OntologyWorkspace,
    workspace_root: Path,
    bounded_context: str,
    changed_files: list[str],
) -> dict[str, object]:
    tboxes_res = workspace.load_all_tboxes()
    if not tboxes_res.is_ok:
        return _from_res(tboxes_res)
    files_res = _read_workspace_files(workspace_root, changed_files)
    if not files_res.is_ok:
        return _from_res(files_res)
    report = run_contract_linter(tboxes_res.value, bounded_context, files_res.value)
    return {
        "ok": True,
        "passed": report.passed,
        "checked_files": list(report.checked_files),
        "violations": [asdict(v) for v in report.violations],
    }


def _find_flow(tboxes: tuple[BoundedContextTBox, ...], flow_id: str) -> tuple[FlowSpec, list[EntitySpec]] | None:
    entities = [entity for tbox in tboxes for entity in tbox.entities]
    for tbox in tboxes:
        for flow in tbox.flows:
            if flow.flow_id == flow_id:
                return flow, entities
    return None


def _exec_verify_flow(workspace: OntologyWorkspace, flow_id: str, engine: str) -> dict[str, object]:
    tboxes_res = workspace.load_all_tboxes()
    if not tboxes_res.is_ok:
        return _from_res(tboxes_res)
    match = _find_flow(tboxes_res.value, flow_id)
    if match is None:
        return _err(f"Flow {flow_id!r} not found in TBoxes", "flow_not_found")
    flow, entities = match
    if engine == "bfs":
        verdict_res = verify_flow_bfs(flow, entities)
    elif engine == "tlc":
        verdict_res = verify_flow_tlc(flow, entities, auto_discover_jar=True)
    else:
        return _err(f"Unsupported engine {engine!r}; expected 'bfs' or 'tlc'", "invalid_engine")
    return {"ok": True, **asdict(verdict_res.value)} if verdict_res.is_ok else _from_res(verdict_res)


def _parse_trace_events(raw_events: list[dict[str, object]]) -> Result[list[TraceEvent]]:
    parsed: list[TraceEvent] = []
    for item in raw_events:
        res = decode_trace_event(item)
        if not res.is_ok:
            return res  # type: ignore[return-value]
        parsed.append(res.value)
    return Ok(parsed)


def _collect_traces(
    workspace: OntologyWorkspace,
    trace_events: list[dict[str, object]] | None,
    include_saved_regressions: bool,
) -> Result[list[Sequence[TraceEvent]]]:
    traces: list[Sequence[TraceEvent]] = []
    if trace_events is not None:
        parsed_res = _parse_trace_events(trace_events)
        if not parsed_res.is_ok:
            return parsed_res  # type: ignore[return-value]
        traces.append(parsed_res.value)
    if include_saved_regressions:
        saved_res = workspace.load_regression_traces()
        if not saved_res.is_ok:
            return saved_res  # type: ignore[return-value]
        traces.extend(saved_res.value.values())
    return Ok(traces)


def _exec_validate_traces(
    workspace: OntologyWorkspace,
    flow_id: str,
    trace_events: list[dict[str, object]] | None,
    include_saved_regressions: bool,
) -> dict[str, object]:
    tboxes_res = workspace.load_all_tboxes()
    if not tboxes_res.is_ok:
        return _from_res(tboxes_res)
    obs_res = workspace.load_observed_facts()
    if not obs_res.is_ok:
        return _from_res(obs_res)
    match = _find_flow(tboxes_res.value, flow_id)
    if match is None:
        return _err(f"Flow {flow_id!r} not found in TBoxes", "flow_not_found")
    traces_res = _collect_traces(workspace, trace_events, include_saved_regressions)
    if not traces_res.is_ok:
        return _from_res(traces_res)
    flow, entities = match
    verdict = validate_execution_traces(flow, entities, traces_res.value, obs_res.value)
    return {"ok": True, **asdict(verdict)}
