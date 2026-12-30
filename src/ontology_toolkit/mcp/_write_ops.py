"""Execution helpers for elicitation-only governance, materialization, and extraction tools."""

from __future__ import annotations

import re
from datetime import UTC, datetime
from typing import Any, get_args

from ontology_toolkit.domain import (
    Ok,
    Proposal,
    ProposalKind,
    Provenance,
    RatificationProof,
    Result,
)
from ontology_toolkit.extractors import build_http_completion_fn, extract_unstructured_proposals
from ontology_toolkit.governance import (
    detect_polysemy_collisions,
    materialize_ratified_proposal,
    quarantine_drift_alert,
    ratify_proposal as apply_ratify_proposal,
    stage_proposal as apply_stage_proposal,
)
from ontology_toolkit.store import OntologyWorkspace, workspace_lock

_VALID_PROPOSAL_KINDS = frozenset(get_args(ProposalKind))
_STAGEABLE_STATUSES = frozenset({"assumption", "proposed"})
_VALID_CONTEXT_RE = re.compile(r"^[a-zA-Z0-9_-]+$")


def err_payload(error: str, code: str) -> dict[str, object]:
    return {"ok": False, "error": error, "code": code}


def from_res(res: Result[Any]) -> dict[str, object]:
    return err_payload(res.error, res.code)


def exec_stage_proposal(
    workspace: OntologyWorkspace,
    proposal_id: str,
    context: str,
    proposal_kind: str,
    target_name: str,
    payload: dict[str, object],
    status: str,
    source_uri: str,
) -> dict[str, object]:
    clean_id = proposal_id.strip()
    clean_ctx = context.strip()
    clean_target = target_name.strip()
    if not clean_id:
        return err_payload("proposal_id must not be empty", "invalid_proposal")
    if not clean_target:
        return err_payload("target_name must not be empty", "invalid_proposal")
    if not _VALID_CONTEXT_RE.fullmatch(clean_ctx):
        return err_payload(f"invalid context: {context!r}", "invalid_proposal")
    if proposal_kind not in _VALID_PROPOSAL_KINDS:
        return err_payload(f"invalid proposal_kind: {proposal_kind!r}", "invalid_proposal_kind")
    if status not in _STAGEABLE_STATUSES:
        return err_payload(
            f"invalid status: {status!r}; expected 'assumption' or 'proposed'",
            "invalid_status",
        )
    new_item = Proposal(
        proposal_id=clean_id,
        status=status,  # type: ignore[arg-type]
        context=clean_ctx,
        proposal_kind=proposal_kind,  # type: ignore[arg-type]
        target_name=clean_target,
        payload=dict(payload),
        provenance=Provenance(source_kind="adr", source_uri=source_uri),
    )
    update_res = workspace.update_proposals(lambda existing: Ok(apply_stage_proposal(existing, new_item)))
    if not update_res.is_ok:
        return from_res(update_res)
    return {"ok": True, "proposal_id": clean_id, "status": status, "total_proposals": len(update_res.value)}


def exec_ratify_proposal(
    workspace: OntologyWorkspace,
    proposal_id: str,
    policy: str,
    actor: str,
    evidence_uri: str,
    apply_to_tbox: bool,
) -> dict[str, object]:
    proof = RatificationProof(
        policy=policy, actor=actor, evidence_uri=evidence_uri, ratified_at=datetime.now(UTC).isoformat()
    )
    with workspace_lock(workspace.ontology_dir):
        props_res = workspace.load_proposals()
        if not props_res.is_ok:
            return from_res(props_res)
        ratified_res = apply_ratify_proposal(props_res.value, proposal_id, proof)
        if not ratified_res.is_ok:
            return from_res(ratified_res)
        if apply_to_tbox:
            ratified = next(p for p in ratified_res.value if p.proposal_id == proposal_id)
            if err := _materialize_to_workspace(workspace, ratified):
                return err
        save_res = workspace.save_proposals(ratified_res.value)
        if not save_res.is_ok:
            return from_res(save_res)
    return {"ok": True, "proposal_id": proposal_id, "status": "ratified", "materialized": apply_to_tbox}


def _materialize_to_workspace(workspace: OntologyWorkspace, ratified: Proposal) -> dict[str, object] | None:
    tboxes_res = workspace.load_all_tboxes()
    if not tboxes_res.is_ok:
        return from_res(tboxes_res)
    mat_res = materialize_ratified_proposal(tboxes_res.value, ratified)
    if not mat_res.is_ok:
        return from_res(mat_res)
    norm_ctx = ratified.context.strip().lower()
    updated_tbox = next(tb for tb in mat_res.value if tb.context.strip().lower() == norm_ctx)
    save_res = workspace.save_tbox(updated_tbox)
    return None if save_res.is_ok else from_res(save_res)


def exec_quarantine_drift(workspace: OntologyWorkspace, alert_id: str, ticket_ref: str | None) -> dict[str, object]:
    update_res = workspace.update_drift_alerts(lambda existing: quarantine_drift_alert(existing, alert_id, ticket_ref))
    if not update_res.is_ok:
        return from_res(update_res)
    return {"ok": True, "alert_id": alert_id, "quarantined": True, "ticket_ref": ticket_ref}


def exec_detect_polysemy(workspace: OntologyWorkspace) -> dict[str, object]:
    obs_res = workspace.load_observed_facts()
    if not obs_res.is_ok:
        return from_res(obs_res)
    tboxes_res = workspace.load_all_tboxes()
    if not tboxes_res.is_ok:
        return from_res(tboxes_res)
    collisions = detect_polysemy_collisions(obs_res.value, tboxes_res.value)
    serialized = [
        {
            "raw_term": c.raw_term,
            "contexts": list(c.contexts),
            "candidates": [cand.canonical for cand in c.candidates],
            "recommendation": c.recommendation,
        }
        for c in collisions
    ]
    return {"ok": True, "collision_count": len(serialized), "collisions": serialized}


def _stage_many(existing: tuple[Proposal, ...], new_items: tuple[Proposal, ...]) -> tuple[Proposal, ...]:
    current = existing
    for item in new_items:
        current = apply_stage_proposal(current, item)
    return current


def exec_extract_unstructured(
    workspace: OntologyWorkspace, source_uri: str, text: str, source_kind: str
) -> dict[str, object]:
    if source_kind not in ("adr", "unstructured"):
        return err_payload(f"invalid source_kind: {source_kind!r}; expected 'adr' or 'unstructured'", "invalid_source_kind")
    fn_res = build_http_completion_fn()
    if not fn_res.is_ok:
        return from_res(fn_res)
    tboxes_res = workspace.load_all_tboxes()
    if not tboxes_res.is_ok:
        return from_res(tboxes_res)
    ext_res = extract_unstructured_proposals(
        source_uri, text, tboxes_res.value, source_kind=source_kind, completion_fn=fn_res.value  # type: ignore[arg-type]
    )
    if not ext_res.is_ok:
        return from_res(ext_res)
    update_res = workspace.update_proposals(lambda existing: Ok(_stage_many(existing, ext_res.value)))
    if not update_res.is_ok:
        return from_res(update_res)
    ids = [prop.proposal_id for prop in ext_res.value]
    return {"ok": True, "staged_count": len(ids), "proposal_ids": ids, "total_proposals": len(update_res.value)}
