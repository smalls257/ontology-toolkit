"""Structured action-contract view compiler for TBox entities."""

from __future__ import annotations

from collections.abc import Sequence

from ontology_toolkit.context.budget import estimate_tokens
from ontology_toolkit.domain import (
    ActionContract,
    BoundedContextTBox,
    EntitySpec,
    Err,
    Ok,
    Result,
    ScopedEntityId,
)


def compile_action_contract_view(
    tboxes: Sequence[BoundedContextTBox],
    entity_id: ScopedEntityId,
    action_name: str,
) -> Result[dict[str, object]]:
    """Compile a structured contract view for a single entity action."""
    entity = _find_entity(tboxes, entity_id)
    if entity is None:
        return Err(error=f"Entity {entity_id.canonical!r} not found in TBoxes", code="entity_not_found")
    action = next((a for a in entity.actions if a.name == action_name), None)
    if action is None:
        return Err(error=f"Action {action_name!r} not found on {entity_id.canonical!r}", code="action_not_found")
    return Ok(_serialize_action_contract(entity, action))


def _find_entity(tboxes: Sequence[BoundedContextTBox], entity_id: ScopedEntityId) -> EntitySpec | None:
    for tbox in tboxes:
        for entity in tbox.entities:
            if entity.entity_id.context == entity_id.context and entity.entity_id.name == entity_id.name:
                return entity
    return None


def _serialize_action_contract(entity: EntitySpec, action: ActionContract) -> dict[str, object]:
    transitions = [
        {"from_state": t.from_state, "to_state": t.to_state, "trigger": t.trigger, "guard": t.guard}
        for t in entity.transitions
        if t.trigger == action.name
    ]
    invariants = [{"id": inv.id, "rule": inv.rule, "adr_ref": inv.adr_ref} for inv in entity.invariants]
    payload: dict[str, object] = {
        "entity_id": entity.entity_id.canonical,
        "action_name": action.name,
        "owner": entity.owner,
        "preconditions": list(action.preconditions),
        "postconditions": list(action.postconditions),
        "allowed_callers": list(action.allowed_callers),
        "forbidden_callers": list(action.forbidden_callers),
        "idempotent": action.idempotent,
        "endpoint": action.endpoint,
        "emits_events": list(action.emits_events),
        "transitions": transitions,
        "invariants": invariants,
    }
    payload["estimated_tokens"] = estimate_tokens(payload)
    return payload
