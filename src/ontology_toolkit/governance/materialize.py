"""Canonical TBox materialization from ratified proposals.

Preserves Shield and Anchor by requiring explicit ratification proof before
mutating normative bounded-context TBoxes, and rejecting disjoint alias collisions.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import replace

from ontology_toolkit.domain.evidence import Proposal
from ontology_toolkit.domain.identifiers import ScopedEntityId
from ontology_toolkit.domain.models import BoundedContextTBox, EntitySpec, InvariantSpec, RelationEdge
from ontology_toolkit.domain.result import Err, Ok, Result
from ontology_toolkit.governance._materialize_helpers import (
    build_flow_spec,
    dedup_edges,
    find_disjoint_conflict,
    find_entity,
    find_flow,
    opt_str,
    parse_disjoint_from,
    str_tuple,
    upsert_entity,
    upsert_flow,
)


def materialize_ratified_proposal(
    tboxes: Sequence[BoundedContextTBox],
    proposal: Proposal,
) -> Result[tuple[BoundedContextTBox, ...]]:
    """Apply a ratified proposal onto the matching bounded-context TBox."""
    if proposal.status != "ratified" or not _has_valid_ratification(proposal):
        return Err(
            error=f"proposal {proposal.proposal_id!r} is not ratified with a valid proof (status={proposal.status!r})",
            code="proposal_not_ratified",
        )
    norm_ctx = proposal.context.strip().lower()
    target_tbox = _find_or_create_tbox(tboxes, norm_ctx, proposal)
    updated = _apply_proposal_to_tbox(target_tbox, norm_ctx, proposal)
    if isinstance(updated, Err):
        return updated
    return Ok(_upsert_tbox(tboxes, updated.value, norm_ctx))


def _has_valid_ratification(proposal: Proposal) -> bool:
    proof = proposal.ratification
    return proof is not None and bool(proof.policy.strip()) and bool(proof.actor.strip())


def _find_or_create_tbox(
    tboxes: Sequence[BoundedContextTBox], norm_ctx: str, proposal: Proposal
) -> BoundedContextTBox:
    for tbox in tboxes:
        if tbox.context.strip().lower() == norm_ctx:
            return tbox
    owner = str(proposal.payload.get("owner") or f"{norm_ctx}-team")
    return BoundedContextTBox(context=norm_ctx, display_name=norm_ctx.capitalize(), owner=owner)


def _upsert_tbox(
    tboxes: Sequence[BoundedContextTBox], updated: BoundedContextTBox, norm_ctx: str
) -> tuple[BoundedContextTBox, ...]:
    result = [updated if tb.context.strip().lower() == norm_ctx else tb for tb in tboxes]
    if not any(tb.context.strip().lower() == norm_ctx for tb in tboxes):
        result.append(updated)
    return tuple(result)


def _apply_proposal_to_tbox(
    tbox: BoundedContextTBox, norm_ctx: str, proposal: Proposal
) -> Result[BoundedContextTBox]:
    if proposal.proposal_kind == "entity":
        return _materialize_entity(tbox, norm_ctx, proposal)
    if proposal.proposal_kind == "invariant":
        return _materialize_invariant(tbox, proposal)
    if proposal.proposal_kind == "alias":
        return _materialize_alias(tbox, proposal)
    if proposal.proposal_kind == "relation":
        return _materialize_relation(tbox, norm_ctx, proposal)
    if proposal.proposal_kind == "flow":
        return _materialize_flow(tbox, proposal)
    return Err(error=f"unsupported proposal_kind {proposal.proposal_kind!r}", code="unsupported_proposal_kind")


def _materialize_entity(tbox: BoundedContextTBox, norm_ctx: str, proposal: Proposal) -> Result[BoundedContextTBox]:
    entity_name = proposal.target_name.split("::")[-1].strip()
    if not entity_name:
        return Err(error="entity proposal requires non-empty target_name", code="invalid_proposal_payload")
    existing = find_entity(tbox.entities, entity_name)
    built = _build_entity_spec(existing, tbox.owner, norm_ctx, entity_name, proposal.payload)
    if isinstance(built, Err):
        return built
    updated_entity = built.value
    for alias in updated_entity.scoped_aliases:
        if conflict := find_disjoint_conflict(updated_entity, alias):
            return Err(
                error=f"alias {alias!r} conflicts with disjoint entity {conflict.canonical}",
                code="disjoint_alias_conflict",
            )
    return Ok(replace(tbox, entities=upsert_entity(tbox.entities, updated_entity)))


def _build_entity_spec(
    existing: EntitySpec | None, default_owner: str, norm_ctx: str, entity_name: str, payload: dict[str, object]
) -> Result[EntitySpec]:
    base = existing or EntitySpec(entity_id=ScopedEntityId(context=norm_ctx, name=entity_name), owner=default_owner)
    disjoint_res = (
        parse_disjoint_from(payload["disjoint_from"], base.disjoint_from)
        if "disjoint_from" in payload
        else Ok(base.disjoint_from)
    )
    if isinstance(disjoint_res, Err):
        return disjoint_res
    return Ok(
        replace(
            base,
            owner=str(payload.get("owner") or base.owner),
            scoped_aliases=str_tuple(payload.get("scoped_aliases"), base.scoped_aliases),
            disjoint_from=disjoint_res.value,
            primary_store=opt_str(payload, "primary_store", base.primary_store),
            sole_reader=opt_str(payload, "sole_reader", base.sole_reader),
            sole_writer=opt_str(payload, "sole_writer", base.sole_writer),
            states=str_tuple(payload.get("states"), base.states),
            implemented_by=str_tuple(payload.get("implemented_by"), base.implemented_by),
            summary=str(payload["summary"]) if "summary" in payload else base.summary,
        )
    )


def _materialize_invariant(tbox: BoundedContextTBox, proposal: Proposal) -> Result[BoundedContextTBox]:
    existing = find_entity(tbox.entities, proposal.target_name.split("::")[-1].strip())
    if existing is None:
        return Err(error=f"target entity {proposal.target_name!r} not found", code="target_entity_not_found")
    inv_id = str(proposal.payload.get("id") or proposal.proposal_id).strip()
    rule = str(proposal.payload.get("rule", "")).strip()
    if not inv_id or not rule:
        return Err(error="invariant proposal requires non-empty id and rule", code="invalid_proposal_payload")
    adr_raw = proposal.payload.get("adr_ref")
    new_inv = InvariantSpec(id=inv_id, rule=rule, adr_ref=str(adr_raw) if adr_raw is not None else None)
    superseded_raw = proposal.payload.get("supersedes_invariant_id")
    superseded_id = str(superseded_raw).strip() if superseded_raw else None
    kept = tuple(inv for inv in existing.invariants if inv.id not in (inv_id, superseded_id))
    return Ok(replace(tbox, entities=upsert_entity(tbox.entities, replace(existing, invariants=(*kept, new_inv)))))


def _materialize_alias(tbox: BoundedContextTBox, proposal: Proposal) -> Result[BoundedContextTBox]:
    existing = find_entity(tbox.entities, proposal.target_name.split("::")[-1].strip())
    if existing is None:
        return Err(error=f"target entity {proposal.target_name!r} not found", code="target_entity_not_found")
    alias = str(proposal.payload.get("alias", "")).strip()
    if not alias:
        return Err(error="alias proposal requires non-empty 'alias'", code="invalid_proposal_payload")
    if conflict := find_disjoint_conflict(existing, alias):
        return Err(
            error=f"alias {alias!r} conflicts with disjoint entity {conflict.canonical}",
            code="disjoint_alias_conflict",
        )
    aliases = existing.scoped_aliases if alias in existing.scoped_aliases else (*existing.scoped_aliases, alias)
    return Ok(replace(tbox, entities=upsert_entity(tbox.entities, replace(existing, scoped_aliases=aliases))))


def _materialize_relation(tbox: BoundedContextTBox, norm_ctx: str, proposal: Proposal) -> Result[BoundedContextTBox]:
    payload = proposal.payload
    subject = str(payload.get("subject") or proposal.target_name).strip()
    predicate = str(payload.get("predicate", "")).strip()
    target = str(payload.get("target", "")).strip()
    if not subject or not predicate or not target:
        return Err(error="relation proposal requires subject, predicate, and target", code="invalid_proposal_payload")
    edge = RelationEdge(
        subject=subject,
        predicate=predicate,
        target=target,
        context=norm_ctx,
        cardinality=str(payload.get("cardinality") or "1:N").strip(),
        provenance_uri=proposal.provenance.source_uri,
    )
    return Ok(replace(tbox, edges=dedup_edges(tbox.edges, edge)))


def _materialize_flow(tbox: BoundedContextTBox, proposal: Proposal) -> Result[BoundedContextTBox]:
    flow_id = proposal.target_name.strip()
    if not flow_id:
        return Err(error="flow proposal requires non-empty target_name", code="invalid_proposal_payload")
    built = build_flow_spec(flow_id, proposal.payload, find_flow(tbox.flows, flow_id))
    if isinstance(built, Err):
        return built
    return Ok(replace(tbox, flows=upsert_flow(tbox.flows, built.value)))
