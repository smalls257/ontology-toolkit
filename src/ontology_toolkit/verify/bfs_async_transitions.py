"""Async BFS transition expansion (handle_event, timer, lossy drops)."""

from __future__ import annotations

from collections.abc import Callable

from ontology_toolkit.domain.models import FlowSpec, FlowStep
from ontology_toolkit.verify.bfs_state import BfsState


def expand_drop_mailboxes(
    state: BfsState,
    flow: FlowSpec,
    outcome_fn: Callable[..., object],
) -> list:
    """Emit drop transitions for `may_be_lost` mailboxes with positive counts."""
    lossy_events = {
        (step.event_name or step.step_id): step
        for step in flow.steps
        if step.kind == "emit_event" and step.delivery == "may_be_lost"
    }
    outcomes = []
    for mb_key, count in state.in_flight:
        if count <= 0:
            continue
        event = mb_key.split(":", 2)[-1]
        if event in lossy_events:
            step = lossy_events[event]
            outcomes.append(
                outcome_fn(state.drop_in_flight(mb_key), step, f"{step.step_id}: drop {mb_key}")
            )
    return outcomes


def expand_pc_handle_skip(
    state: BfsState,
    step: FlowStep,
    idx: int,
    guard_fn: Callable[[BfsState, FlowStep], bool],
    outcome_fn: Callable[..., object],
) -> list:
    """Advance pc past an async `handle_event` when not immediately runnable."""
    event = step.event_name or step.step_id
    mb_key = f"sub:{idx}:{event}"
    if dict(state.in_flight).get(mb_key, 0) <= 0 or not guard_fn(state, step):
        return [outcome_fn(state.with_pc(idx + 1), step, f"{step.step_id}: skip handle_event")]
    return []


def expand_handle_event(
    state: BfsState,
    step: FlowStep,
    idx: int,
    flow: FlowSpec,
    guard_fn: Callable[[BfsState, FlowStep], bool],
    apply_fn: Callable[[BfsState, FlowStep], BfsState],
    outcome_fn: Callable[..., object],
) -> list:
    """Fire `handle_event` or discard unmatched guarded event at end-of-flow."""
    event = step.event_name or step.step_id
    mb_key = f"sub:{idx}:{event}"
    if dict(state.in_flight).get(mb_key, 0) <= 0:
        return []
    if guard_fn(state, step):
        consumed = apply_fn(state.consume_in_flight(mb_key), step)
        next_s = consumed.with_pc(idx + 1) if state.pc == idx else consumed
        return [outcome_fn(next_s, step, f"{step.step_id}: handle {event} -> {step.to_state}")]
    if state.pc == len(flow.steps) or _all_terminal_states_hold(state, flow):
        return [
            outcome_fn(
                state.drop_in_flight(mb_key), step, f"{step.step_id}: discard unmatched {event}"
            )
        ]
    return []


def _all_terminal_states_hold(state: BfsState, flow: FlowSpec) -> bool:
    if not flow.terminal_states:
        return False
    current = state.state_dict()
    return all(current.get(ent) in allowed for ent, allowed in flow.terminal_states.items())


def expand_pc_timer(
    state: BfsState,
    step: FlowStep,
    idx: int,
    guard_fn: Callable[[BfsState, FlowStep], bool],
    apply_fn: Callable[[BfsState, FlowStep], BfsState],
    outcome_fn: Callable[..., object],
) -> list:
    """Fire or skip a one-shot timer when reached by `pc`."""
    if step.step_id not in state.fired_timers and guard_fn(state, step):
        return expand_timer_fire(state, step, True, guard_fn, apply_fn, outcome_fn)
    return [outcome_fn(state.with_pc(idx + 1), step, f"{step.step_id}: timer skipped")]


def expand_timer_fire(
    state: BfsState,
    step: FlowStep,
    advance_pc: bool,
    guard_fn: Callable[[BfsState, FlowStep], bool],
    apply_fn: Callable[[BfsState, FlowStep], BfsState],
    outcome_fn: Callable[..., object],
) -> list:
    """Fire a one-shot timer if it has not yet fired and its guard matches."""
    if step.step_id in state.fired_timers or not guard_fn(state, step):
        return []
    next_s = apply_fn(state, step).with_fired_timer(step.step_id)
    if advance_pc:
        next_s = next_s.with_pc(state.pc + 1)
    return [outcome_fn(next_s, step, f"{step.step_id}: timer -> {step.to_state}")]
