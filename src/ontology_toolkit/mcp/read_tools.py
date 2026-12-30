"""Read-only context-compilation MCP tools exposed in both server profiles."""

from __future__ import annotations

from typing import Any

from mcp.server.mcpserver import MCPServer

from ontology_toolkit.context import (
    compile_action_contract_view,
    compile_blast_radius_report,
    compile_domain_slice,
)
from ontology_toolkit.domain import CoverageStatus, Result, ScopedEntityId
from ontology_toolkit.store import OntologyWorkspace


def register_read_tools(server: MCPServer, workspace: OntologyWorkspace) -> None:
    """Register the 3 read-only context compilation tools on `server`."""

    @server.tool()
    def get_domain_slice(
        terms: list[str],
        bounded_contexts: list[str] | None = None,
        max_depth: int = 2,
        token_budget: int = 1200,
    ) -> dict[str, object]:
        """Compile a token-budgeted normative domain slice around query terms."""
        return _exec_domain_slice(workspace, terms, bounded_contexts, max_depth, token_budget)

    @server.tool()
    def check_blast_radius(
        entity_id: str,
        proposed_change: str,
        include_observed_drift: bool = True,
        token_budget: int = 1200,
    ) -> dict[str, object]:
        """Analyze 1-hop, 2-hop, and observed hidden-coupling impacts for a scoped entity."""
        return _exec_blast_radius(workspace, entity_id, proposed_change, include_observed_drift, token_budget)

    @server.tool()
    def get_action_contract(entity_id: str, action_name: str) -> dict[str, object]:
        """Return preconditions, postconditions, callers, and invariants for an entity action."""
        return _exec_action_contract(workspace, entity_id, action_name)


def _err(error: str, code: str) -> dict[str, object]:
    return {"ok": False, "error": error, "code": code}


def _from_res(res: Result[Any]) -> dict[str, object]:
    return _err(res.error, res.code)


def _load_coverage_or_default(workspace: OntologyWorkspace) -> CoverageStatus | dict[str, object]:
    cov_res = workspace.load_coverage()
    if cov_res.is_ok:
        return cov_res.value
    if cov_res.code == "not_found":
        return CoverageStatus(state="partial", indexed_repos=(), note="coverage.yaml not found")
    return _from_res(cov_res)


def _exec_domain_slice(
    workspace: OntologyWorkspace,
    terms: list[str],
    bounded_contexts: list[str] | None,
    max_depth: int,
    token_budget: int,
) -> dict[str, object]:
    if token_budget < 50:
        return _err("token_budget must be >= 50", "invalid_token_budget")
    if max_depth < 1:
        return _err("max_depth must be >= 1", "invalid_max_depth")
    tboxes_res = workspace.load_all_tboxes()
    if not tboxes_res.is_ok:
        return _from_res(tboxes_res)
    drift_res = workspace.load_drift_alerts()
    if not drift_res.is_ok:
        return _from_res(drift_res)
    proposals_res = workspace.load_proposals()
    if not proposals_res.is_ok:
        return _from_res(proposals_res)
    coverage = _load_coverage_or_default(workspace)
    if isinstance(coverage, dict):
        return coverage
    payload = compile_domain_slice(
        tboxes_res.value, terms, coverage, drift_res.value, proposals_res.value, bounded_contexts, max_depth, token_budget
    )
    return {"ok": True, **payload}


def _exec_blast_radius(
    workspace: OntologyWorkspace,
    entity_id: str,
    proposed_change: str,
    include_observed_drift: bool,
    token_budget: int,
) -> dict[str, object]:
    if token_budget < 50:
        return _err("token_budget must be >= 50", "invalid_token_budget")
    parsed = ScopedEntityId.parse(entity_id)
    if not parsed.is_ok:
        return _from_res(parsed)
    tboxes_res = workspace.load_all_tboxes()
    if not tboxes_res.is_ok:
        return _from_res(tboxes_res)
    obs_res = workspace.load_observed_facts()
    if not obs_res.is_ok:
        return _from_res(obs_res)
    drift_res = workspace.load_drift_alerts()
    if not drift_res.is_ok:
        return _from_res(drift_res)
    report_res = compile_blast_radius_report(
        tboxes_res.value, parsed.value, proposed_change, obs_res.value, drift_res.value, include_observed_drift, token_budget
    )
    return {"ok": True, **report_res.value} if report_res.is_ok else _from_res(report_res)


def _exec_action_contract(workspace: OntologyWorkspace, entity_id: str, action_name: str) -> dict[str, object]:
    parsed = ScopedEntityId.parse(entity_id)
    if not parsed.is_ok:
        return _from_res(parsed)
    tboxes_res = workspace.load_all_tboxes()
    if not tboxes_res.is_ok:
        return _from_res(tboxes_res)
    view_res = compile_action_contract_view(tboxes_res.value, parsed.value, action_name)
    return {"ok": True, **view_res.value} if view_res.is_ok else _from_res(view_res)
