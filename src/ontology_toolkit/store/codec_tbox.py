"""Lossless YAML/JSON codecs for normative TBox domain models."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from ontology_toolkit.domain.identifiers import ScopedEntityId
from ontology_toolkit.domain.models import (
    ActionContract,
    BoundedContextTBox,
    EntitySpec,
    InvariantSpec,
    RelationEdge,
    StateTransition,
)
from ontology_toolkit.domain.result import Err, Ok, Result
from ontology_toolkit.store.codec_entity_parts import (
    decode_action,
    decode_edge,
    decode_invariant,
    decode_transition,
    encode_action,
    encode_edge,
    encode_invariant,
    encode_transition,
)
from ontology_toolkit.store.codec_flow import decode_flow, decode_seq, decode_str_seq, encode_flow, require_mapping


def encode_tbox(tbox: BoundedContextTBox) -> dict[str, Any]:
    """Serialize a BoundedContextTBox into a YAML-safe dictionary."""
    return {
        "context": tbox.context,
        "display_name": tbox.display_name,
        "owner": tbox.owner,
        "entities": [encode_entity(entity) for entity in tbox.entities],
        "edges": [encode_edge(edge) for edge in tbox.edges],
        "flows": [encode_flow(flow) for flow in tbox.flows],
    }


def decode_tbox(raw: object) -> Result[BoundedContextTBox]:
    """Reconstruct a BoundedContextTBox from parsed YAML/JSON data."""
    map_res = require_mapping(raw, ("context", "display_name", "owner"), "invalid_tbox", "TBox")
    if not map_res.is_ok:
        return map_res  # type: ignore[return-value]
    data = map_res.value
    entities_res = decode_seq(data.get("entities"), decode_entity)
    if not entities_res.is_ok:
        return entities_res  # type: ignore[return-value]
    edges_res = decode_seq(data.get("edges"), decode_edge)
    if not edges_res.is_ok:
        return edges_res  # type: ignore[return-value]
    flows_res = decode_seq(data.get("flows"), decode_flow)
    if not flows_res.is_ok:
        return flows_res  # type: ignore[return-value]
    return Ok(_build_tbox(data, entities_res.value, edges_res.value, flows_res.value))


def _build_tbox(
    raw: Mapping[str, Any],
    entities: tuple[EntitySpec, ...],
    edges: tuple[RelationEdge, ...],
    flows: tuple[Any, ...],
) -> BoundedContextTBox:
    return BoundedContextTBox(
        context=str(raw["context"]),
        display_name=str(raw["display_name"]),
        owner=str(raw["owner"]),
        entities=entities,
        edges=edges,
        flows=flows,
    )


def encode_entity(entity: EntitySpec) -> dict[str, Any]:
    """Serialize an EntitySpec into a plain dictionary."""
    return {
        "entity_id": entity.entity_id.canonical,
        "owner": entity.owner,
        "scoped_aliases": list(entity.scoped_aliases),
        "disjoint_from": [eid.canonical for eid in entity.disjoint_from],
        "primary_store": entity.primary_store,
        "sole_writer": entity.sole_writer,
        "sole_reader": entity.sole_reader,
        "states": list(entity.states),
        "transitions": [encode_transition(t) for t in entity.transitions],
        "invariants": [encode_invariant(i) for i in entity.invariants],
        "actions": [encode_action(a) for a in entity.actions],
        "implemented_by": list(entity.implemented_by),
        "summary": entity.summary,
    }


def _parse_disjoint_id(raw_id: object) -> Result[ScopedEntityId]:
    if not isinstance(raw_id, str):
        return Err(error=f"disjoint_from entries must be strings, got {type(raw_id).__name__}", code="invalid_yaml_schema")
    return ScopedEntityId.parse(raw_id)


def decode_entity(raw: object) -> Result[EntitySpec]:
    """Reconstruct an EntitySpec from a plain dictionary."""
    map_res = require_mapping(raw, ("entity_id", "owner"), "invalid_entity", "EntitySpec")
    if not map_res.is_ok:
        return map_res  # type: ignore[return-value]
    data = map_res.value
    eid_res = ScopedEntityId.parse(str(data["entity_id"]))
    if not eid_res.is_ok:
        return eid_res  # type: ignore[return-value]
    return _decode_entity_fields(data, eid_res.value)


def _decode_entity_fields(data: Mapping[str, Any], eid: ScopedEntityId) -> Result[EntitySpec]:
    disjoint_res = decode_seq(data.get("disjoint_from"), _parse_disjoint_id)
    if not disjoint_res.is_ok:
        return disjoint_res  # type: ignore[return-value]
    aliases_res = decode_str_seq(data.get("scoped_aliases"), "scoped_aliases")
    if not aliases_res.is_ok:
        return aliases_res  # type: ignore[return-value]
    states_res = decode_str_seq(data.get("states"), "states")
    if not states_res.is_ok:
        return states_res  # type: ignore[return-value]
    impl_res = decode_str_seq(data.get("implemented_by"), "implemented_by")
    if not impl_res.is_ok:
        return impl_res  # type: ignore[return-value]
    trans_res = decode_seq(data.get("transitions"), decode_transition)
    if not trans_res.is_ok:
        return trans_res  # type: ignore[return-value]
    inv_res = decode_seq(data.get("invariants"), decode_invariant)
    if not inv_res.is_ok:
        return inv_res  # type: ignore[return-value]
    actions_res = decode_seq(data.get("actions"), decode_action)
    if not actions_res.is_ok:
        return actions_res  # type: ignore[return-value]
    return Ok(
        _build_entity(
            data,
            eid,
            aliases_res.value,
            disjoint_res.value,
            states_res.value,
            trans_res.value,
            inv_res.value,
            actions_res.value,
            impl_res.value,
        )
    )


def _build_entity(
    raw: Mapping[str, Any],
    eid: ScopedEntityId,
    scoped_aliases: tuple[str, ...],
    disjoint: tuple[ScopedEntityId, ...],
    states: tuple[str, ...],
    transitions: tuple[StateTransition, ...],
    invariants: tuple[InvariantSpec, ...],
    actions: tuple[ActionContract, ...],
    implemented_by: tuple[str, ...],
) -> EntitySpec:
    return EntitySpec(
        entity_id=eid,
        owner=str(raw["owner"]),
        scoped_aliases=scoped_aliases,
        disjoint_from=disjoint,
        primary_store=raw.get("primary_store"),
        sole_writer=raw.get("sole_writer"),
        sole_reader=raw.get("sole_reader"),
        states=states,
        transitions=transitions,
        invariants=invariants,
        actions=actions,
        implemented_by=implemented_by,
        summary="" if raw.get("summary") is None else str(raw["summary"]),
    )
