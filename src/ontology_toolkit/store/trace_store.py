"""Committed regression trace JSONL persistence under .ontology/traces/."""

from __future__ import annotations

import json
import re
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from ontology_toolkit.domain.result import Err, Ok, Result
from ontology_toolkit.domain.verification import TraceEvent
from ontology_toolkit.store.atomic_io import atomic_write_text, load_jsonl_items

_TRACE_SLUG_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*$")


def validate_trace_name(trace_name: str) -> Result[str]:
    """Validate that trace_name is a safe slug with no path traversal."""
    if not trace_name or ".." in trace_name or "/" in trace_name or "\\" in trace_name:
        return Err(error=f"invalid trace name: {trace_name!r}", code="invalid_trace_name")
    if not _TRACE_SLUG_RE.match(trace_name):
        return Err(error=f"invalid trace name: {trace_name!r}", code="invalid_trace_name")
    return Ok(trace_name)


def encode_trace_event(event: TraceEvent) -> dict[str, Any]:
    """Serialize a TraceEvent into a JSONL-safe dictionary."""
    return {
        "index": event.index,
        "timestamp": event.timestamp,
        "actor": event.actor,
        "operation": event.operation,
        "entity_states": dict(event.entity_states),
        "correlation_id": event.correlation_id,
        "code_location": event.code_location,
    }


def decode_trace_event(raw: object) -> Result[TraceEvent]:
    """Reconstruct a TraceEvent from a parsed JSON object."""
    if not isinstance(raw, Mapping):
        return Err(error="TraceEvent payload must be a mapping", code="invalid_trace_event")
    for field_name in ("index", "timestamp", "actor", "operation"):
        if field_name not in raw:
            return Err(error=f"TraceEvent missing required field {field_name!r}", code="invalid_trace_event")
    raw_index = raw["index"]
    if isinstance(raw_index, bool) or not isinstance(raw_index, int):
        return Err(error="TraceEvent index must be an integer", code="invalid_trace_event")
    raw_states = raw.get("entity_states", {})
    if not isinstance(raw_states, Mapping):
        return Err(error="TraceEvent entity_states must be a mapping", code="invalid_trace_event")
    return Ok(_build_trace_event(raw, raw_index, raw_states))


def _build_trace_event(raw: Mapping[str, Any], index: int, raw_states: Mapping[Any, Any]) -> TraceEvent:
    return TraceEvent(
        index=index,
        timestamp=str(raw["timestamp"]),
        actor=str(raw["actor"]),
        operation=str(raw["operation"]),
        entity_states={str(k): str(v) for k, v in raw_states.items()},
        correlation_id=str(raw.get("correlation_id", "")),
        code_location=str(raw.get("code_location", "")),
    )


def write_regression_trace_unlocked(traces_dir: Path, trace_name: str, events: Sequence[TraceEvent]) -> Result[Path]:
    """Write a regression trace JSONL file atomically (caller holds workspace_lock)."""
    name_res = validate_trace_name(trace_name)
    if not name_res.is_ok:
        return name_res  # type: ignore[return-value]
    lines = [json.dumps(encode_trace_event(event), sort_keys=True) for event in events]
    content = ("\n".join(lines) + "\n") if lines else ""
    return atomic_write_text(traces_dir / f"{trace_name}.jsonl", content)


def load_regression_traces_dir(traces_dir: Path) -> Result[dict[str, tuple[TraceEvent, ...]]]:
    """Load all *.jsonl regression traces sorted by filename, failing on any corrupt file."""
    if not traces_dir.exists():
        return Ok({})
    traces: dict[str, tuple[TraceEvent, ...]] = {}
    for trace_path in sorted(traces_dir.glob("*.jsonl")):
        loaded = load_jsonl_items(trace_path, decode_trace_event)
        if not loaded.is_ok:
            return loaded  # type: ignore[return-value]
        traces[trace_path.stem] = loaded.value
    return Ok(traces)
