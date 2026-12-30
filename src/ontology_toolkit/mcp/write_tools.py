"""Elicitation-only governance and mutation MCP tools."""

from __future__ import annotations

from mcp.server.mcpserver import MCPServer

from ontology_toolkit.mcp._write_ops import (
    exec_detect_polysemy,
    exec_extract_unstructured,
    exec_quarantine_drift,
    exec_ratify_proposal,
    exec_stage_proposal,
)
from ontology_toolkit.store import OntologyWorkspace


def register_write_tools(server: MCPServer, workspace: OntologyWorkspace) -> None:
    """Register the 5 elicitation-only governance, polysemy, and extraction tools on `server`."""

    @server.tool()
    def stage_proposal(
        proposal_id: str,
        context: str,
        proposal_kind: str,
        target_name: str,
        payload: dict[str, object],
        status: str = "assumption",
        source_uri: str = "mcp://elicitation",
    ) -> dict[str, object]:
        """Stage a new or updated ontology proposal in .ontology/proposals/queue.yaml."""
        return exec_stage_proposal(
            workspace, proposal_id, context, proposal_kind, target_name, payload, status, source_uri
        )

    @server.tool()
    def ratify_proposal(
        proposal_id: str,
        policy: str,
        actor: str,
        evidence_uri: str,
        apply_to_tbox: bool = True,
    ) -> dict[str, object]:
        """Ratify a staged proposal with an explicit proof of authority."""
        return exec_ratify_proposal(workspace, proposal_id, policy, actor, evidence_uri, apply_to_tbox)

    @server.tool()
    def quarantine_drift(alert_id: str, ticket_ref: str | None = None) -> dict[str, object]:
        """Mark an active drift alert as quarantined with an optional ticket reference."""
        return exec_quarantine_drift(workspace, alert_id, ticket_ref)

    @server.tool()
    def detect_polysemy() -> dict[str, object]:
        """Detect identical concept names appearing across multiple bounded contexts."""
        return exec_detect_polysemy(workspace)

    @server.tool()
    def extract_unstructured(
        source_uri: str,
        text: str,
        source_kind: str = "unstructured",
    ) -> dict[str, object]:
        """Extract TBox-constrained proposals from unstructured text or ADRs and stage them."""
        return exec_extract_unstructured(workspace, source_uri, text, source_kind)
