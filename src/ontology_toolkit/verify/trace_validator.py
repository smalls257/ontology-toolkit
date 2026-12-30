"""Runtime execution trace validator against TBox transitions and AST table writes."""

from __future__ import annotations

from collections.abc import Sequence

from ontology_toolkit.domain.evidence import ObservedFact
from ontology_toolkit.domain.models import ActionContract, EntitySpec, FlowSpec
from ontology_toolkit.domain.verification import TraceEvent, TraceValidationVerdict
from ontology_toolkit.verify._trace_ast_checks import find_uninstrumented_writes
from ontology_toolkit.verify.invariant_eval import evaluate_invariants

ActionMap = dict[str, list[tuple[EntitySpec, ActionContract]]]


def validate_execution_traces(
    flow: FlowSpec,
    entities: Sequence[EntitySpec],
    traces: Sequence[Sequence[TraceEvent]],
    observed_facts: Sequence[ObservedFact] = (),
) -> TraceValidationVerdict:
    """Validate AST table writes and replay execution traces against TBox contracts."""
    uninstrumented = find_uninstrumented_writes(entities, observed_facts)
    entity_map = {ent.entity_id.canonical: ent for ent in entities}
    action_map = _build_action_map(entities)
    events_checked = 0
    for trace in traces:
        checked, failure = _replay_trace(flow, entity_map, action_map, trace)
        events_checked += checked
        if failure is not None:
            idx, reason, loc = failure
            return _failed_verdict(flow.flow_id, events_checked, idx, reason, loc, uninstrumented)
    if uninstrumented:
        reason = f"uninstrumented writes to primary store: {', '.join(uninstrumented)}"
        return _failed_verdict(flow.flow_id, events_checked, None, reason, None, uninstrumented)
    return TraceValidationVerdict(
        passed=True,
        flow_id=flow.flow_id,
        events_checked=events_checked,
        uninstrumented_writes=uninstrumented,
    )


def _build_action_map(entities: Sequence[EntitySpec]) -> ActionMap:
    actions: ActionMap = {}
    for entity in entities:
        for action in entity.actions:
            actions.setdefault(action.name, []).append((entity, action))
    return actions


def _initial_trace_states(flow: FlowSpec, entity_map: dict[str, EntitySpec]) -> dict[str, str]:
    states = dict(flow.initial_states)
    for key, entity in entity_map.items():
        if key not in states and entity.states:
            states[key] = entity.states[0]
    return states


def _replay_trace(
    flow: FlowSpec,
    entity_map: dict[str, EntitySpec],
    action_map: ActionMap,
    trace: Sequence[TraceEvent],
) -> tuple[int, tuple[int, str, str | None] | None]:
    current_states = _initial_trace_states(flow, entity_map)
    seen_non_idempotent: set[tuple[str, str, str]] = set()
    checked = 0
    prev_index: int | None = None
    prev_ts: str | None = None
    for event in trace:
        checked += 1
        err = _check_ordering(event, prev_index, prev_ts) or _validate_event(
            flow, event, current_states, entity_map, action_map, seen_non_idempotent
        )
        if err is not None:
            return checked, (event.index, err, event.code_location or None)
        current_states.update(event.entity_states)
        prev_index = event.index
        if event.timestamp:
            prev_ts = event.timestamp
    if trace:
        term_err = _check_terminal_states(flow, current_states)
        if term_err is not None:
            last = trace[-1]
            return checked, (last.index, term_err, last.code_location or None)
    return checked, None


def _check_ordering(event: TraceEvent, prev_index: int | None, prev_ts: str | None) -> str | None:
    if prev_index is not None and event.index <= prev_index:
        return f"non-monotonic event index: {event.index} after {prev_index}"
    if prev_ts is not None and event.timestamp and event.timestamp < prev_ts:
        return f"decreasing event timestamp: {event.timestamp!r} < {prev_ts!r}"
    return None


def _validate_event(
    flow: FlowSpec,
    event: TraceEvent,
    current_states: dict[str, str],
    entity_map: dict[str, EntitySpec],
    action_map: ActionMap,
    seen_non_idempotent: set[tuple[str, str, str]],
) -> str | None:
    err = _check_action_contract(event, action_map, seen_non_idempotent)
    if err is not None:
        return err
    err = _check_state_transitions(event, current_states, entity_map)
    if err is not None:
        return err
    next_states = {**current_states, **event.entity_states}
    try:
        violated = evaluate_invariants(flow.invariants, next_states)
    except ValueError as exc:
        return f"invalid invariant: {exc}"
    return f"invariant violated: {violated}" if violated is not None else None


def _check_action_contract(
    event: TraceEvent,
    action_map: ActionMap,
    seen_non_idempotent: set[tuple[str, str, str]],
) -> str | None:
    candidates = action_map.get(event.operation, [])
    if not candidates:
        return None
    scoped = [pair for pair in candidates if pair[0].entity_id.canonical in event.entity_states]
    pool = scoped or candidates
    authorized = [
        (ent, act)
        for ent, act in pool
        if event.actor not in act.forbidden_callers
        and (not act.allowed_callers or event.actor in act.allowed_callers)
    ]
    if not authorized:
        _, first = pool[0]
        if event.actor in first.forbidden_callers:
            return f"forbidden caller {event.actor!r} for action {first.name!r}"
        return f"unauthorized caller {event.actor!r} for action {first.name!r}"
    ent, contract = authorized[0]
    if not contract.idempotent:
        corr = event.correlation_id or "<trace_default>"
        key = (ent.entity_id.canonical, contract.name, corr)
        if key in seen_non_idempotent:
            return f"duplicate non-idempotent execution of {contract.name!r}"
        seen_non_idempotent.add(key)
    return None


def _check_state_transitions(
    event: TraceEvent,
    current_states: dict[str, str],
    entity_map: dict[str, EntitySpec],
) -> str | None:
    for ent_key, next_state in event.entity_states.items():
        entity = entity_map.get(ent_key)
        prev_state = current_states.get(ent_key)
        if entity is None or prev_state is None or prev_state == next_state:
            continue
        if entity.transitions and not any(
            tr.from_state == prev_state and tr.to_state == next_state for tr in entity.transitions
        ):
            return f"illegal transition for {ent_key}: {prev_state!r} -> {next_state!r}"
    return None


def _check_terminal_states(flow: FlowSpec, current_states: dict[str, str]) -> str | None:
    for ent_key, allowed in flow.terminal_states.items():
        if allowed and current_states.get(ent_key) not in allowed:
            return f"non-terminal state for {ent_key}: {current_states.get(ent_key)!r}"
    return None


def _failed_verdict(
    flow_id: str,
    events_checked: int,
    rejected_at_index: int | None,
    reason: str,
    code_location: str | None,
    uninstrumented: tuple[str, ...],
) -> TraceValidationVerdict:
    return TraceValidationVerdict(
        passed=False,
        flow_id=flow_id,
        events_checked=events_checked,
        rejected_at_index=rejected_at_index,
        reason=reason,
        code_location=code_location,
        uninstrumented_writes=uninstrumented,
    )
