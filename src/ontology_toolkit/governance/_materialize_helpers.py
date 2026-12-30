"""Pure payload-parsing and upsert helpers for TBox proposal materialization."""

from __future__ import annotations

from collections.abc import Mapping, Sequence

from ontology_toolkit.domain.identifiers import ScopedEntityId
from ontology_toolkit.domain.models import EntitySpec, FlowSpec, FlowStep, RelationEdge
from ontology_toolkit.domain.result import Err, Ok, Result

_VALID_STEP_KINDS: frozenset[str] = frozenset(
    {"call", "emit_event", "handle_event", "set_state", "timer", "await_signal"}
)
_VALID_DELIVERY_MODES: frozenset[str] = frozenset(
    {"at_most_once", "at_least_once", "exactly_once", "may_be_lost"}
)


def find_disjoint_conflict(entity: EntitySpec, alias: str) -> ScopedEntityId | None:
    lowered = alias.lower()
    for disjoint in entity.disjoint_from:
        forms = {
            disjoint.name.lower(),
            disjoint.canonical.lower(),
            f"{disjoint.name.lower()}_id",
            f"{disjoint.name.lower()}id",
        }
        if lowered in forms:
            return disjoint
    return None


def find_entity(entities: Sequence[EntitySpec], entity_name: str) -> EntitySpec | None:
    target = entity_name.lower()
    return next((entity for entity in entities if entity.entity_id.name.lower() == target), None)


def find_flow(flows: Sequence[FlowSpec], flow_id: str) -> FlowSpec | None:
    target = flow_id.lower()
    return next((flow for flow in flows if flow.flow_id.lower() == target), None)


def upsert_entity(entities: Sequence[EntitySpec], updated: EntitySpec) -> tuple[EntitySpec, ...]:
    target = updated.entity_id.name.lower()
    result = [updated if entity.entity_id.name.lower() == target else entity for entity in entities]
    if not any(entity.entity_id.name.lower() == target for entity in entities):
        result.append(updated)
    return tuple(result)


def upsert_flow(flows: Sequence[FlowSpec], updated: FlowSpec) -> tuple[FlowSpec, ...]:
    target = updated.flow_id.lower()
    result = [updated if flow.flow_id.lower() == target else flow for flow in flows]
    if not any(flow.flow_id.lower() == target for flow in flows):
        result.append(updated)
    return tuple(result)


def dedup_edges(edges: Sequence[RelationEdge], edge: RelationEdge) -> tuple[RelationEdge, ...]:
    key = (edge.subject, edge.predicate, edge.target, edge.context)
    if any((e.subject, e.predicate, e.target, e.context) == key for e in edges):
        return tuple(edge if (e.subject, e.predicate, e.target, e.context) == key else e for e in edges)
    return (*edges, edge)


def str_tuple(raw: object, default: tuple[str, ...]) -> tuple[str, ...]:
    return tuple(str(item) for item in raw) if isinstance(raw, (list, tuple)) else default


def opt_str(payload: dict[str, object], key: str, default: str | None) -> str | None:
    if key not in payload:
        return default
    return str(payload[key]) if payload[key] is not None else None


def str_dict(raw: object) -> dict[str, str]:
    if not isinstance(raw, Mapping):
        return {}
    return {str(k): str(v) for k, v in raw.items()}


def terminal_states_dict(raw: object) -> dict[str, tuple[str, ...]]:
    if not isinstance(raw, Mapping):
        return {}
    result: dict[str, tuple[str, ...]] = {}
    for k, v in raw.items():
        if isinstance(v, (list, tuple)):
            result[str(k)] = tuple(str(item) for item in v)
        elif v is not None:
            result[str(k)] = (str(v),)
    return result


def parse_disjoint_from(raw: object, default: tuple[ScopedEntityId, ...]) -> Result[tuple[ScopedEntityId, ...]]:
    if raw is None:
        return Ok(default)
    if not isinstance(raw, (list, tuple)):
        return Err(error="disjoint_from must be a list of 'Context::Entity' strings", code="invalid_proposal_payload")
    parsed: list[ScopedEntityId] = []
    for item in raw:
        res = ScopedEntityId.parse(str(item))
        if isinstance(res, Err):
            return Err(error=f"invalid disjoint_from entry {item!r}: {res.error}", code="invalid_proposal_payload")
        parsed.append(res.value)
    return Ok(tuple(parsed))


def build_flow_spec(flow_id: str, payload: dict[str, object], existing: FlowSpec | None) -> Result[FlowSpec]:
    if "steps" in payload:
        steps_res = decode_flow_steps(payload["steps"])
        if isinstance(steps_res, Err):
            return steps_res
        steps = steps_res.value
    else:
        steps = existing.steps if existing else ()
    raw_title = payload.get("title")
    title = str(raw_title).strip() if raw_title is not None else (existing.title if existing else flow_id)
    initial = str_dict(payload["initial_states"]) if "initial_states" in payload else (dict(existing.initial_states) if existing else {})
    terminal = terminal_states_dict(payload["terminal_states"]) if "terminal_states" in payload else (dict(existing.terminal_states) if existing else {})
    return Ok(
        FlowSpec(
            flow_id=flow_id,
            title=title or flow_id,
            initial_states=initial,
            terminal_states=terminal,
            invariants=str_tuple(payload.get("invariants"), existing.invariants if existing else ()),
            steps=steps,
            status="ratified",
        )
    )


def decode_flow_steps(raw: object) -> Result[tuple[FlowStep, ...]]:
    if not isinstance(raw, (list, tuple)):
        return Err(error="flow 'steps' must be a list of step dictionaries", code="invalid_proposal_payload")
    steps: list[FlowStep] = []
    for idx, item in enumerate(raw):
        decoded = _decode_single_step(idx, item)
        if isinstance(decoded, Err):
            return decoded
        steps.append(decoded.value)
    return Ok(tuple(steps))


def _decode_single_step(idx: int, raw: object) -> Result[FlowStep]:
    if not isinstance(raw, Mapping):
        return Err(error=f"flow step[{idx}] must be a mapping", code="invalid_proposal_payload")
    basics = _parse_step_basics(idx, raw)
    if isinstance(basics, Err):
        return basics
    entity_res = _parse_step_entity_id(idx, raw.get("entity_id"))
    if isinstance(entity_res, Err):
        return entity_res
    retries = raw.get("max_retries", 0)
    if not isinstance(retries, int) or isinstance(retries, bool) or retries < 0:
        return Err(error=f"flow step[{idx}] max_retries must be a non-negative int", code="invalid_proposal_payload")
    step_id, kind, actor, delivery = basics.value
    return Ok(FlowStep(
        step_id=step_id,
        kind=kind,  # type: ignore[arg-type]
        actor=actor,
        target=str(raw.get("target") or ""),
        entity_id=entity_res.value,
        from_state=str(raw["from_state"]) if raw.get("from_state") is not None else None,
        to_state=str(raw["to_state"]) if raw.get("to_state") is not None else None,
        event_name=str(raw["event_name"]) if raw.get("event_name") is not None else None,
        delivery=delivery,  # type: ignore[arg-type]
        idempotent=bool(raw.get("idempotent", True)),
        can_timeout=bool(raw.get("can_timeout", False)),
        max_retries=retries,
    ))


def _parse_step_basics(idx: int, raw: Mapping[str, object]) -> Result[tuple[str, str, str, str]]:
    step_id = str(raw.get("step_id") or "").strip()
    kind = str(raw.get("kind") or "").strip()
    actor = str(raw.get("actor") or "").strip()
    if not step_id or not actor or kind not in _VALID_STEP_KINDS:
        return Err(error=f"flow step[{idx}] requires non-empty step_id, actor, and valid kind", code="invalid_proposal_payload")
    delivery = str(raw.get("delivery") or "exactly_once")
    if delivery not in _VALID_DELIVERY_MODES:
        return Err(error=f"flow step[{idx}] has invalid delivery mode {delivery!r}", code="invalid_proposal_payload")
    return Ok((step_id, kind, actor, delivery))


def _parse_step_entity_id(idx: int, raw_entity_id: object) -> Result[ScopedEntityId | None]:
    if raw_entity_id is None:
        return Ok(None)
    if not isinstance(raw_entity_id, str):
        return Err(error=f"flow step[{idx}] entity_id must be a string", code="invalid_proposal_payload")
    parsed = ScopedEntityId.parse(raw_entity_id)
    if isinstance(parsed, Err):
        return Err(error=f"flow step[{idx}] invalid entity_id: {parsed.error}", code="invalid_proposal_payload")
    return Ok(parsed.value)
