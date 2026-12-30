"""Lossless YAML/JSON codecs for formal flows and shared sequence helpers."""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from typing import Any, TypeVar

from ontology_toolkit.domain.identifiers import ScopedEntityId
from ontology_toolkit.domain.models import FlowSpec, FlowStep
from ontology_toolkit.domain.result import Err, Ok, Result

T = TypeVar("T")


def require_mapping(raw: object, keys: tuple[str, ...], code: str, label: str) -> Result[Mapping[str, Any]]:
    """Validate that raw is a Mapping containing all required keys."""
    if not isinstance(raw, Mapping):
        return Err(error=f"{label} must be a YAML mapping, got {type(raw).__name__}", code=code)
    for key in keys:
        if key not in raw:
            return Err(error=f"{label} missing required field {key!r}", code=code)
    return Ok(raw)


def decode_seq(items: object, decoder: Callable[[object], Result[T]]) -> Result[tuple[T, ...]]:
    """Decode a sequence of items using a Result-returning decoder, treating None as empty."""
    if items is None:
        return Ok(())
    if not isinstance(items, Sequence) or isinstance(items, (str, bytes)):
        return Err(error=f"Expected a YAML list, got {type(items).__name__}", code="invalid_yaml_schema")
    decoded: list[T] = []
    for item in items:
        res = decoder(item)
        if not res.is_ok:
            return res  # type: ignore[return-value]
        decoded.append(res.value)
    return Ok(tuple(decoded))


def decode_str_seq(items: object, field_name: str) -> Result[tuple[str, ...]]:
    """Decode a YAML list of scalar strings, treating None as empty."""
    return decode_seq(items, lambda item: _decode_scalar_str(item, field_name))


def _decode_scalar_str(item: object, field_name: str) -> Result[str]:
    if item is None or (isinstance(item, (Mapping, Sequence)) and not isinstance(item, str)):
        return Err(
            error=f"Field {field_name!r} entries must be scalars, got {type(item).__name__}",
            code="invalid_yaml_schema",
        )
    return Ok(str(item))


def decode_str_map(raw: object, field_name: str) -> Result[dict[str, str]]:
    """Decode a YAML mapping of scalar strings, treating None as empty."""
    if raw is None:
        return Ok({})
    if not isinstance(raw, Mapping):
        return Err(error=f"Field {field_name!r} must be a mapping, got {type(raw).__name__}", code="invalid_yaml_schema")
    return Ok({str(k): "" if v is None else str(v) for k, v in raw.items()})


def decode_int(raw: object, default: int, field_name: str) -> Result[int]:
    """Decode an integer field, treating None as default and rejecting bools/strings."""
    if raw is None:
        return Ok(default)
    if isinstance(raw, bool) or not isinstance(raw, int):
        return Err(error=f"Field {field_name!r} must be an integer, got {type(raw).__name__}", code="invalid_yaml_schema")
    return Ok(raw)


def encode_flow(flow: FlowSpec) -> dict[str, Any]:
    """Serialize a FlowSpec into a YAML-safe dictionary."""
    return {
        "flow_id": flow.flow_id,
        "title": flow.title,
        "initial_states": dict(flow.initial_states),
        "terminal_states": {k: list(v) for k, v in flow.terminal_states.items()},
        "invariants": list(flow.invariants),
        "steps": [_encode_step(s) for s in flow.steps],
        "status": flow.status,
    }


def decode_flow(raw: object) -> Result[FlowSpec]:
    """Reconstruct a FlowSpec from a plain dictionary."""
    map_res = require_mapping(raw, ("flow_id", "title"), "invalid_flow", "FlowSpec")
    if not map_res.is_ok:
        return map_res  # type: ignore[return-value]
    data = map_res.value
    steps_res = decode_seq(data.get("steps"), _decode_step)
    if not steps_res.is_ok:
        return steps_res  # type: ignore[return-value]
    inv_res = decode_str_seq(data.get("invariants"), "invariants")
    if not inv_res.is_ok:
        return inv_res  # type: ignore[return-value]
    init_res = decode_str_map(data.get("initial_states"), "initial_states")
    if not init_res.is_ok:
        return init_res  # type: ignore[return-value]
    term_res = _decode_terminal_states(data.get("terminal_states"))
    if not term_res.is_ok:
        return term_res  # type: ignore[return-value]
    return Ok(_build_flow(data, init_res.value, term_res.value, inv_res.value, steps_res.value))


def _decode_terminal_states(raw: object) -> Result[dict[str, tuple[str, ...]]]:
    if raw is None:
        return Ok({})
    if not isinstance(raw, Mapping):
        return Err(error=f"Field 'terminal_states' must be a mapping, got {type(raw).__name__}", code="invalid_yaml_schema")
    decoded: dict[str, tuple[str, ...]] = {}
    for key, val in raw.items():
        seq_res = decode_str_seq(val, f"terminal_states[{key!r}]")
        if not seq_res.is_ok:
            return seq_res  # type: ignore[return-value]
        decoded[str(key)] = seq_res.value
    return Ok(decoded)


def _build_flow(
    raw: Mapping[str, Any],
    initial: dict[str, str],
    terminal: dict[str, tuple[str, ...]],
    invariants: tuple[str, ...],
    steps: tuple[FlowStep, ...],
) -> FlowSpec:
    return FlowSpec(
        flow_id=str(raw["flow_id"]),
        title=str(raw["title"]),
        initial_states=initial,
        terminal_states=terminal,
        invariants=invariants,
        steps=steps,
        status=raw.get("status") or "ratified",
    )


def _encode_step(step: FlowStep) -> dict[str, Any]:
    return {
        "step_id": step.step_id,
        "kind": step.kind,
        "actor": step.actor,
        "target": step.target,
        "entity_id": step.entity_id.canonical if step.entity_id else None,
        "from_state": step.from_state,
        "to_state": step.to_state,
        "event_name": step.event_name,
        "delivery": step.delivery,
        "idempotent": step.idempotent,
        "can_timeout": step.can_timeout,
        "max_retries": step.max_retries,
    }


def _decode_step(raw: object) -> Result[FlowStep]:
    map_res = require_mapping(raw, ("step_id", "kind", "actor"), "invalid_step", "FlowStep")
    if not map_res.is_ok:
        return map_res  # type: ignore[return-value]
    data = map_res.value
    eid_res = _parse_optional_entity_id(data.get("entity_id"))
    if not eid_res.is_ok:
        return eid_res  # type: ignore[return-value]
    retries_res = decode_int(data.get("max_retries"), 0, "max_retries")
    if not retries_res.is_ok:
        return retries_res  # type: ignore[return-value]
    return Ok(_build_step(data, eid_res.value, retries_res.value))


def _parse_optional_entity_id(raw_id: object) -> Result[ScopedEntityId | None]:
    if raw_id is None:
        return Ok(None)
    res = ScopedEntityId.parse(str(raw_id))
    return Ok(res.value) if res.is_ok else res  # type: ignore[return-value]


def _build_step(raw: Mapping[str, Any], eid: ScopedEntityId | None, max_retries: int) -> FlowStep:
    return FlowStep(
        step_id=str(raw["step_id"]),
        kind=raw["kind"],
        actor=str(raw["actor"]),
        target="" if raw.get("target") is None else str(raw["target"]),
        entity_id=eid,
        from_state=raw.get("from_state"),
        to_state=raw.get("to_state"),
        event_name=raw.get("event_name"),
        delivery=raw.get("delivery") or "exactly_once",
        idempotent=bool(raw.get("idempotent", True)),
        can_timeout=bool(raw.get("can_timeout", False)),
        max_retries=max_retries,
    )
