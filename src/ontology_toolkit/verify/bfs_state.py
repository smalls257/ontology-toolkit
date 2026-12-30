"""Hashable explicit-state representation for BFS flow verification."""

from __future__ import annotations

from dataclasses import dataclass

from ontology_toolkit.domain.models import FlowSpec


@dataclass(frozen=True)
class BfsState:
    """Immutable, hashable snapshot of flow execution state."""

    pc: int
    entity_states: tuple[tuple[str, str], ...]
    in_flight: tuple[tuple[str, int], ...]
    step_attempts: tuple[tuple[int, int], ...]
    effect_counts: tuple[tuple[str, int], ...]
    fired_timers: frozenset[str] = frozenset()

    def state_dict(self) -> dict[str, str]:
        return dict(self.entity_states)

    def with_entity_state(self, entity_key: str, new_state: str) -> BfsState:
        updated = dict(self.entity_states)
        updated[entity_key] = new_state
        return BfsState(
            pc=self.pc,
            entity_states=tuple(sorted(updated.items())),
            in_flight=self.in_flight,
            step_attempts=self.step_attempts,
            effect_counts=self.effect_counts,
            fired_timers=self.fired_timers,
        )

    def with_pc(self, next_pc: int) -> BfsState:
        return BfsState(
            pc=next_pc,
            entity_states=self.entity_states,
            in_flight=self.in_flight,
            step_attempts=self.step_attempts,
            effect_counts=self.effect_counts,
            fired_timers=self.fired_timers,
        )

    def with_fired_timer(self, step_id: str) -> BfsState:
        return BfsState(
            pc=self.pc,
            entity_states=self.entity_states,
            in_flight=self.in_flight,
            step_attempts=self.step_attempts,
            effect_counts=self.effect_counts,
            fired_timers=self.fired_timers | {step_id},
        )

    def add_in_flight(self, mailbox_key: str, count: int, cap: int = 4) -> BfsState:
        updated = dict(self.in_flight)
        updated[mailbox_key] = min(cap, updated.get(mailbox_key, 0) + count)
        return self._replace_in_flight(updated)

    def consume_in_flight(self, mailbox_key: str) -> BfsState:
        updated = dict(self.in_flight)
        remaining = updated.get(mailbox_key, 0) - 1
        if remaining <= 0:
            updated.pop(mailbox_key, None)
        else:
            updated[mailbox_key] = remaining
        return self._replace_in_flight(updated)

    def drop_in_flight(self, mailbox_key: str) -> BfsState:
        updated = dict(self.in_flight)
        updated.pop(mailbox_key, None)
        return self._replace_in_flight(updated)

    def _replace_in_flight(self, updated: dict[str, int]) -> BfsState:
        return BfsState(
            pc=self.pc,
            entity_states=self.entity_states,
            in_flight=tuple(sorted(updated.items())),
            step_attempts=self.step_attempts,
            effect_counts=self.effect_counts,
            fired_timers=self.fired_timers,
        )

    def attempts_for(self, step_idx: int) -> int:
        return dict(self.step_attempts).get(step_idx, 0)

    def increment_attempts(self, step_idx: int) -> BfsState:
        updated = dict(self.step_attempts)
        updated[step_idx] = updated.get(step_idx, 0) + 1
        return BfsState(
            pc=self.pc,
            entity_states=self.entity_states,
            in_flight=self.in_flight,
            step_attempts=tuple(sorted(updated.items())),
            effect_counts=self.effect_counts,
            fired_timers=self.fired_timers,
        )

    def increment_effect(self, step_id: str) -> tuple[BfsState, int]:
        updated = dict(self.effect_counts)
        new_count = updated.get(step_id, 0) + 1
        updated[step_id] = new_count
        next_state = BfsState(
            pc=self.pc,
            entity_states=self.entity_states,
            in_flight=self.in_flight,
            step_attempts=self.step_attempts,
            effect_counts=tuple(sorted(updated.items())),
            fired_timers=self.fired_timers,
        )
        return next_state, new_count


def initial_bfs_state(flow: FlowSpec) -> BfsState:
    """Build the initial BFS state from a FlowSpec."""
    return BfsState(
        pc=0,
        entity_states=tuple(sorted(flow.initial_states.items())),
        in_flight=(),
        step_attempts=(),
        effect_counts=(),
    )


def is_quiescent_terminal(
    state: BfsState,
    flow: FlowSpec,
    has_outgoing: bool = False,
) -> bool:
    """Return True if all terminal entities settled and no active work remains."""
    del has_outgoing
    if state.in_flight:
        return False
    if not flow.terminal_states:
        return state.pc == len(flow.steps)
    current = state.state_dict()
    return all(current.get(ent) in allowed for ent, allowed in flow.terminal_states.items())
