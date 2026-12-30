"""Lossless YAML/JSON codecs for EntitySpec parts: transitions, invariants, actions, and edges."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from ontology_toolkit.domain.identifiers import ScopedEntityId
from ontology_toolkit.domain.models import (
    ActionContract,
    InvariantSpec,
    RelationEdge,
    StateTransition,
)
from ontology_toolkit.domain.result import Ok, Result
from ontology_toolkit.store.codec_flow import decode_str_seq, require_mapping


def encode_transition(item: StateTransition) -> dict[str, Any]:
    return {"from_state": item.from_state, "to_state": item.to_state, "trigger": item.trigger, "guard": item.guard}


def decode_transition(raw: object) -> Result[StateTransition]:
    map_res = require_mapping(raw, ("from_state", "to_state", "trigger"), "invalid_yaml_schema", "StateTransition")
    if not map_res.is_ok:
        return map_res  # type: ignore[return-value]
    data = map_res.value
    return Ok(
        StateTransition(
            from_state=str(data["from_state"]),
            to_state=str(data["to_state"]),
            trigger=str(data["trigger"]),
            guard=data.get("guard"),
        )
    )


def encode_invariant(item: InvariantSpec) -> dict[str, Any]:
    return {"id": item.id, "rule": item.rule, "adr_ref": item.adr_ref}


def decode_invariant(raw: object) -> Result[InvariantSpec]:
    map_res = require_mapping(raw, ("id", "rule"), "invalid_yaml_schema", "InvariantSpec")
    if not map_res.is_ok:
        return map_res  # type: ignore[return-value]
    data = map_res.value
    return Ok(InvariantSpec(id=str(data["id"]), rule=str(data["rule"]), adr_ref=data.get("adr_ref")))


def encode_action(item: ActionContract) -> dict[str, Any]:
    return {
        "name": item.name,
        "entity_id": item.entity_id.canonical,
        "preconditions": list(item.preconditions),
        "postconditions": list(item.postconditions),
        "allowed_callers": list(item.allowed_callers),
        "forbidden_callers": list(item.forbidden_callers),
        "idempotent": item.idempotent,
        "endpoint": item.endpoint,
        "emits_events": list(item.emits_events),
    }


def decode_action(raw: object) -> Result[ActionContract]:
    map_res = require_mapping(raw, ("name", "entity_id"), "invalid_action", "ActionContract")
    if not map_res.is_ok:
        return map_res  # type: ignore[return-value]
    data = map_res.value
    eid_res = ScopedEntityId.parse(str(data["entity_id"]))
    if not eid_res.is_ok:
        return eid_res  # type: ignore[return-value]
    return _decode_action_seqs(data, eid_res.value)


def _decode_action_seqs(data: Mapping[str, Any], eid: ScopedEntityId) -> Result[ActionContract]:
    pre_res = decode_str_seq(data.get("preconditions"), "preconditions")
    if not pre_res.is_ok:
        return pre_res  # type: ignore[return-value]
    post_res = decode_str_seq(data.get("postconditions"), "postconditions")
    if not post_res.is_ok:
        return post_res  # type: ignore[return-value]
    allow_res = decode_str_seq(data.get("allowed_callers"), "allowed_callers")
    if not allow_res.is_ok:
        return allow_res  # type: ignore[return-value]
    forbid_res = decode_str_seq(data.get("forbidden_callers"), "forbidden_callers")
    if not forbid_res.is_ok:
        return forbid_res  # type: ignore[return-value]
    emit_res = decode_str_seq(data.get("emits_events"), "emits_events")
    if not emit_res.is_ok:
        return emit_res  # type: ignore[return-value]
    return Ok(
        ActionContract(
            name=str(data["name"]),
            entity_id=eid,
            preconditions=pre_res.value,
            postconditions=post_res.value,
            allowed_callers=allow_res.value,
            forbidden_callers=forbid_res.value,
            idempotent=bool(data.get("idempotent", False)),
            endpoint=data.get("endpoint"),
            emits_events=emit_res.value,
        )
    )


def encode_edge(edge: RelationEdge) -> dict[str, Any]:
    return {
        "subject": edge.subject,
        "predicate": edge.predicate,
        "target": edge.target,
        "context": edge.context,
        "cardinality": edge.cardinality,
        "provenance_uri": edge.provenance_uri,
    }


def decode_edge(raw: object) -> Result[RelationEdge]:
    map_res = require_mapping(raw, ("subject", "predicate", "target"), "invalid_edge", "RelationEdge")
    if not map_res.is_ok:
        return map_res  # type: ignore[return-value]
    data = map_res.value
    return Ok(
        RelationEdge(
            subject=str(data["subject"]),
            predicate=str(data["predicate"]),
            target=str(data["target"]),
            context="" if data.get("context") is None else str(data["context"]),
            cardinality="1:N" if data.get("cardinality") is None else str(data["cardinality"]),
            provenance_uri="" if data.get("provenance_uri") is None else str(data["provenance_uri"]),
        )
    )
