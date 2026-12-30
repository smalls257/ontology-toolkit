"""Proposal staging, ratification with explicit proof, and TTL expiration sweeps.

Preserves Anchor (why a rule exists) by requiring a RatificationProof before
any assumption or proposal becomes normative.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import replace

from ontology_toolkit.domain.evidence import Proposal, RatificationProof
from ontology_toolkit.domain.result import Err, Ok, Result


def stage_proposal(existing: Sequence[Proposal], new_proposal: Proposal) -> tuple[Proposal, ...]:
    """Append or replace a proposal by proposal_id without mutating inputs."""
    replaced = False
    updated: list[Proposal] = []
    for item in existing:
        if item.proposal_id == new_proposal.proposal_id:
            updated.append(new_proposal)
            replaced = True
        else:
            updated.append(item)
    if not replaced:
        updated.append(new_proposal)
    return tuple(updated)


def ratify_proposal(
    existing: Sequence[Proposal],
    proposal_id: str,
    proof: RatificationProof,
) -> Result[tuple[Proposal, ...]]:
    """Transition a staged proposal to ratified once a valid proof is supplied."""
    if not proof.policy.strip() or not proof.actor.strip():
        return Err(
            error="ratification proof requires non-empty policy and actor",
            code="invalid_ratification_proof",
        )
    if not any(item.proposal_id == proposal_id for item in existing):
        return Err(error=f"proposal {proposal_id!r} not found", code="proposal_not_found")
    ratified = tuple(
        replace(item, status="ratified", ratification=proof) if item.proposal_id == proposal_id else item
        for item in existing
    )
    return Ok(ratified)


def supersede_proposal(
    existing: Sequence[Proposal],
    old_proposal_id: str,
    new_proposal: Proposal,
) -> Result[tuple[Proposal, ...]]:
    """Mark an existing proposal as superseded and append its replacement."""
    if new_proposal.proposal_id == old_proposal_id:
        return Err(
            error="new proposal_id must differ from superseded proposal_id",
            code="invalid_supersession",
        )
    if not any(item.proposal_id == old_proposal_id for item in existing):
        return Err(error=f"proposal {old_proposal_id!r} not found", code="proposal_not_found")
    superseded = tuple(
        replace(item, status="superseded", superseded_by=new_proposal.proposal_id)
        if item.proposal_id == old_proposal_id
        else item
        for item in existing
    )
    return Ok(stage_proposal(superseded, new_proposal))


def sweep_expired_proposals(
    existing: Sequence[Proposal],
    elapsed_days_by_id: Mapping[str, int],
) -> tuple[tuple[Proposal, ...], tuple[Proposal, ...]]:
    """Partition proposals into (active, expired) based on TTL for unratified items."""
    active: list[Proposal] = []
    expired: list[Proposal] = []
    for item in existing:
        if _is_expired(item, elapsed_days_by_id):
            expired.append(item)
        else:
            active.append(item)
    return tuple(active), tuple(expired)


def _is_expired(proposal: Proposal, elapsed_days_by_id: Mapping[str, int]) -> bool:
    if proposal.status not in ("assumption", "proposed"):
        return False
    elapsed = elapsed_days_by_id.get(proposal.proposal_id, 0)
    return elapsed >= proposal.ttl_days
