"""Triage CLI handlers: quarantine drift alerts and ratify/materialize proposals."""

from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path

import typer

from ontology_toolkit.cli.formatting import emit_json, fail_cli, require_initialized_root, unwrap_or_exit
from ontology_toolkit.domain import Proposal, RatificationProof
from ontology_toolkit.governance import (
    materialize_ratified_proposal,
    quarantine_drift_alert,
    ratify_proposal,
)
from ontology_toolkit.store import OntologyWorkspace, workspace_lock


def run_triage(
    root: Path,
    quarantine_id: str | None,
    ticket: str | None,
    ratify_id: str | None,
    policy: str,
    actor: str,
    evidence: str,
    apply_to_tbox: bool = True,
    as_json: bool = False,
) -> None:
    """Quarantine drift alerts and/or ratify and materialize staged proposals."""
    require_initialized_root(root, as_json)
    if not quarantine_id and not ratify_id:
        raise fail_cli("provide --quarantine <alert_id> or --ratify <proposal_id>", as_json, "invalid_args")
    workspace = OntologyWorkspace(root)
    summary: dict[str, object] = {}
    if quarantine_id:
        summary["quarantined_alert_id"] = _quarantine_alert(workspace, quarantine_id, ticket, as_json)
    if ratify_id:
        summary["ratified_proposal_id"] = ratify_id
        mat_ctx = _ratify_proposal_item(workspace, ratify_id, policy, actor, evidence, apply_to_tbox, as_json)
        if mat_ctx is not None:
            summary["materialized_context"] = mat_ctx
    if as_json:
        emit_json(summary)
        return
    typer.echo(f"Triage complete: {', '.join(f'{k}={v}' for k, v in summary.items())}")


def _quarantine_alert(
    workspace: OntologyWorkspace,
    alert_id: str,
    ticket: str | None,
    as_json: bool,
) -> str:
    unwrap_or_exit(
        workspace.update_drift_alerts(lambda alerts: quarantine_drift_alert(alerts, alert_id, ticket_ref=ticket)),
        as_json,
    )
    return alert_id


def _ratify_proposal_item(
    workspace: OntologyWorkspace,
    proposal_id: str,
    policy: str,
    actor: str,
    evidence: str,
    apply_to_tbox: bool,
    as_json: bool,
) -> str | None:
    proof = RatificationProof(
        policy=policy,
        actor=actor,
        evidence_uri=evidence,
        ratified_at=datetime.now(timezone.utc).isoformat(),
    )
    with workspace_lock(workspace.ontology_dir):
        existing = unwrap_or_exit(workspace.load_proposals(), as_json)
        updated = unwrap_or_exit(ratify_proposal(existing, proposal_id, proof), as_json)
        mat_ctx: str | None = None
        if apply_to_tbox:
            ratified = next(item for item in updated if item.proposal_id == proposal_id)
            mat_ctx = _materialize_proposal(workspace, ratified, as_json)
        unwrap_or_exit(workspace.save_proposals(updated), as_json)
        return mat_ctx


def _materialize_proposal(
    workspace: OntologyWorkspace,
    ratified: Proposal,
    as_json: bool,
) -> str:
    tboxes = unwrap_or_exit(workspace.load_all_tboxes(), as_json)
    next_tboxes = unwrap_or_exit(materialize_ratified_proposal(tboxes, ratified), as_json)
    target_ctx = ratified.context.strip().lower()
    for tbox in next_tboxes:
        if tbox.context.strip().lower() == target_ctx:
            unwrap_or_exit(workspace.save_tbox(tbox), as_json)
    return target_ctx
