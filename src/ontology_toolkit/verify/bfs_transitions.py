"""Transition expansion for FlowStep kinds in explicit-state BFS."""

from __future__ import annotations

from dataclasses import dataclass

from ontology_toolkit.domain.models import FlowSpec, FlowStep
from ontology_toolkit.verify.bfs_async_transitions import (
    expand_drop_mailboxes,
    expand_handle_event,
    expand_pc_handle_skip,
    expand_pc_timer,
    expand_timer_fire,
)
from ontology_toolkit.verify.bfs_state import BfsState


@dataclass(frozen=True)
class TransitionOutcome:
    """Result of firing a single enabled transition from a BfsState."""

    next_state: BfsState
    actor: str
    action: str
    explanation: str
    violated_rule: str | None = None


def expand_state(state: BfsState, flow: FlowSpec) -> list[TransitionOutcome]:
    """Return all nondeterministic transitions enabled from `state`."""
    outcomes: list[TransitionOutcome] = []
    if state.pc < len(flow.steps):
        outcomes.extend(_expand_pc_step(state, flow.steps[state.pc], state.pc, flow))
    outcomes.extend(_expand_async_steps(state, flow))
    outcomes.extend(expand_drop_mailboxes(state, flow, _outcome))
    return outcomes


def _expand_pc_step(
    state: BfsState,
    step: FlowStep,
    idx: int,
    flow: FlowSpec,
) -> list[TransitionOutcome]:
    if step.kind == "set_state":
        return _expand_set_state(state, step, idx)
    if step.kind == "call":
        return _expand_call(state, step, idx)
    if step.kind == "emit_event":
        return _expand_emit_event(state, step, idx, flow)
    if step.kind == "await_signal":
        return _expand_await_signal(state, step, idx)
    if step.kind == "timer":
        return expand_pc_timer(state, step, idx, _guard_matches, _apply_entity_effect, _outcome)
    if step.kind == "handle_event":
        return expand_pc_handle_skip(state, step, idx, _guard_matches, _outcome)
    return []


def _expand_async_steps(state: BfsState, flow: FlowSpec) -> list[TransitionOutcome]:
    outcomes: list[TransitionOutcome] = []
    for idx, step in enumerate(flow.steps):
        if step.kind == "handle_event":
            outcomes.extend(
                expand_handle_event(
                    state, step, idx, flow, _guard_matches, _apply_entity_effect, _outcome
                )
            )
        elif step.kind == "timer" and idx != state.pc:
            outcomes.extend(
                expand_timer_fire(state, step, False, _guard_matches, _apply_entity_effect, _outcome)
            )
    return outcomes


def _expand_set_state(state: BfsState, step: FlowStep, idx: int) -> list[TransitionOutcome]:
    if not _guard_matches(state, step):
        return []
    next_s = _apply_entity_effect(state, step).with_pc(idx + 1)
    return [_outcome(next_s, step, f"{step.step_id}: set_state -> {step.to_state}")]


def _expand_call(state: BfsState, step: FlowStep, idx: int) -> list[TransitionOutcome]:
    if not _guard_matches(state, step):
        return []
    outcomes: list[TransitionOutcome] = []
    applied, dup_rule = _apply_call_effect(state, step)
    outcomes.append(
        _outcome(applied.with_pc(idx + 1), step, f"{step.step_id}: call succeeded", dup_rule)
    )
    if step.can_timeout:
        outcomes.extend(_expand_call_timeouts(state, step, idx, applied, dup_rule))
    return outcomes


def _expand_call_timeouts(
    state: BfsState,
    step: FlowStep,
    idx: int,
    applied: BfsState,
    dup_rule: str | None,
) -> list[TransitionOutcome]:
    attempts = state.attempts_for(idx)
    can_retry = attempts < step.max_retries
    next_pc = idx if can_retry else idx + 1
    with_effect = applied.increment_attempts(idx).with_pc(next_pc)
    no_effect = state.increment_attempts(idx).with_pc(next_pc)
    suffix = "retry" if can_retry else "exhausted"
    return [
        _outcome(with_effect, step, f"{step.step_id}: timeout with effect ({suffix})", dup_rule),
        _outcome(no_effect, step, f"{step.step_id}: timeout without effect ({suffix})"),
    ]


def _subscribers_for(flow: FlowSpec, event_name: str) -> list[int]:
    return [
        idx
        for idx, step in enumerate(flow.steps)
        if step.kind in ("handle_event", "await_signal")
        and (step.event_name or step.step_id) == event_name
    ]


def _add_to_mailboxes(state: BfsState, keys: list[str], count: int) -> BfsState:
    next_s = state
    for key in keys:
        next_s = next_s.add_in_flight(key, count, cap=4)
    return next_s


def _expand_emit_event(
    state: BfsState,
    step: FlowStep,
    idx: int,
    flow: FlowSpec,
) -> list[TransitionOutcome]:
    event = step.event_name or step.step_id
    subs = _subscribers_for(flow, event)
    keys = [f"sub:{sub_idx}:{event}" for sub_idx in subs] or [f"orphan:{event}"]
    base = state.with_pc(idx + 1)
    if step.delivery == "at_least_once":
        return [
            _outcome(_add_to_mailboxes(base, keys, 1), step, f"{step.step_id}: emit {event} (1x)"),
            _outcome(_add_to_mailboxes(base, keys, 2), step, f"{step.step_id}: emit {event} (2x)"),
        ]
    return [_outcome(_add_to_mailboxes(base, keys, 1), step, f"{step.step_id}: emit {event}")]


def _expand_await_signal(state: BfsState, step: FlowStep, idx: int) -> list[TransitionOutcome]:
    event = step.event_name or step.step_id
    mb_key = f"sub:{idx}:{event}"
    if dict(state.in_flight).get(mb_key, 0) <= 0 or not _guard_matches(state, step):
        return []
    next_s = _apply_entity_effect(state.consume_in_flight(mb_key), step).with_pc(idx + 1)
    return [_outcome(next_s, step, f"{step.step_id}: await_signal {event}")]


def _guard_matches(state: BfsState, step: FlowStep) -> bool:
    if step.entity_id is None or step.from_state is None:
        return True
    return state.state_dict().get(step.entity_id.canonical) == step.from_state


def _apply_entity_effect(state: BfsState, step: FlowStep) -> BfsState:
    if step.entity_id is None or step.to_state is None:
        return state
    return state.with_entity_state(step.entity_id.canonical, step.to_state)


def _apply_call_effect(state: BfsState, step: FlowStep) -> tuple[BfsState, str | None]:
    updated = _apply_entity_effect(state, step)
    updated, count = updated.increment_effect(step.step_id)
    if not step.idempotent and count > 1:
        return updated, f"no_duplicate_effect({step.step_id})"
    return updated, None


def _outcome(
    next_state: BfsState,
    step: FlowStep,
    explanation: str,
    violated_rule: str | None = None,
) -> TransitionOutcome:
    return TransitionOutcome(
        next_state=next_state,
        actor=step.actor,
        action=step.step_id,
        explanation=explanation,
        violated_rule=violated_rule,
    )
