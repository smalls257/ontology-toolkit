"""Explicit-state BFS model checker with AG EF quiescent-termination check."""

from __future__ import annotations

from collections import deque
from collections.abc import Sequence
from dataclasses import dataclass, field

from ontology_toolkit.domain.models import EntitySpec, FlowSpec
from ontology_toolkit.domain.result import Err, Ok, Result
from ontology_toolkit.domain.verification import CounterexampleStep, VerificationVerdict
from ontology_toolkit.verify.bfs_state import BfsState, initial_bfs_state, is_quiescent_terminal
from ontology_toolkit.verify.bfs_transitions import TransitionOutcome, expand_state
from ontology_toolkit.verify.invariant_eval import evaluate_invariants


@dataclass
class _ExplorationGraph:
    parents: dict[BfsState, tuple[BfsState, TransitionOutcome] | None] = field(default_factory=dict)
    reverse_edges: dict[BfsState, list[BfsState]] = field(default_factory=dict)
    has_outgoing: set[BfsState] = field(default_factory=set)
    coverage: dict[str, int] = field(default_factory=dict)
    transitions_explored: int = 0


def verify_flow_bfs(
    flow: FlowSpec,
    entities: Sequence[EntitySpec] = (),
    max_states: int = 20_000,
) -> Result[VerificationVerdict]:
    """Explore all reachable states of `flow` via BFS and verify safety and AG EF."""
    del entities
    graph = _ExplorationGraph()
    root = initial_bfs_state(flow)
    graph.parents[root] = None
    try:
        violation = _check_state_violation(root, flow)
        if violation is not None:
            return Ok(_fail_verdict(flow, graph, root, violation))
        return _run_bfs_loop(flow, root, graph, max_states)
    except ValueError as exc:
        return Err(error=str(exc), code="invalid_invariant")


def _run_bfs_loop(
    flow: FlowSpec,
    root: BfsState,
    graph: _ExplorationGraph,
    max_states: int,
) -> Result[VerificationVerdict]:
    queue: deque[BfsState] = deque([root])
    while queue:
        result = _expand_bfs_node(queue.popleft(), flow, graph, queue, max_states)
        if result is not None:
            return result
    return Ok(_check_quiescent_termination(flow, graph))


def _expand_bfs_node(
    current: BfsState,
    flow: FlowSpec,
    graph: _ExplorationGraph,
    queue: deque[BfsState],
    max_states: int,
) -> Result[VerificationVerdict] | None:
    for outcome in expand_state(current, flow):
        graph.has_outgoing.add(current)
        graph.transitions_explored += 1
        graph.coverage[outcome.action] = graph.coverage.get(outcome.action, 0) + 1
        graph.reverse_edges.setdefault(outcome.next_state, []).append(current)
        err = _record_next_state(current, outcome, graph, queue, max_states)
        if err is not None:
            return err
        rule = outcome.violated_rule or _check_state_violation(outcome.next_state, flow)
        if rule is not None:
            return Ok(_fail_verdict(flow, graph, outcome.next_state, rule, (current, outcome)))
    return None


def _record_next_state(
    current: BfsState,
    outcome: TransitionOutcome,
    graph: _ExplorationGraph,
    queue: deque[BfsState],
    max_states: int,
) -> Err | None:
    if outcome.next_state in graph.parents:
        return None
    if len(graph.parents) >= max_states:
        return Err(
            error=f"BFS state budget exceeded ({max_states} states)",
            code="state_budget_exceeded",
        )
    graph.parents[outcome.next_state] = (current, outcome)
    queue.append(outcome.next_state)
    return None


def _check_state_violation(state: BfsState, flow: FlowSpec) -> str | None:
    return evaluate_invariants(flow.invariants, state.state_dict())


def _check_quiescent_termination(flow: FlowSpec, graph: _ExplorationGraph) -> VerificationVerdict:
    terminals = [
        s for s in graph.parents if is_quiescent_terminal(s, flow, s in graph.has_outgoing)
    ]
    can_reach = _reverse_bfs(terminals, graph.reverse_edges)
    for state in graph.parents:
        if state not in can_reach:
            return _fail_verdict(flow, graph, state, "quiescent_termination_AG_EF")
    return VerificationVerdict(
        passed=True,
        engine="bfs",
        flow_id=flow.flow_id,
        states_explored=len(graph.parents),
        transitions_explored=graph.transitions_explored,
        action_coverage=dict(sorted(graph.coverage.items())),
    )


def _reverse_bfs(
    terminals: list[BfsState],
    reverse_edges: dict[BfsState, list[BfsState]],
) -> set[BfsState]:
    visited = set(terminals)
    queue: deque[BfsState] = deque(terminals)
    while queue:
        current = queue.popleft()
        for prev_state in reverse_edges.get(current, ()):
            if prev_state not in visited:
                visited.add(prev_state)
                queue.append(prev_state)
    return visited


def _fail_verdict(
    flow: FlowSpec,
    graph: _ExplorationGraph,
    bad_state: BfsState,
    rule: str,
    final_step: tuple[BfsState, TransitionOutcome] | None = None,
) -> VerificationVerdict:
    return VerificationVerdict(
        passed=False,
        engine="bfs",
        flow_id=flow.flow_id,
        states_explored=len(graph.parents),
        transitions_explored=graph.transitions_explored,
        action_coverage=dict(sorted(graph.coverage.items())),
        violated_invariant=rule,
        counterexample=_reconstruct_trace(graph.parents, bad_state, final_step),
    )


def _reconstruct_trace(
    parents: dict[BfsState, tuple[BfsState, TransitionOutcome] | None],
    target: BfsState,
    final_step: tuple[BfsState, TransitionOutcome] | None = None,
) -> tuple[CounterexampleStep, ...]:
    chain: list[tuple[BfsState, TransitionOutcome]] = []
    cursor = target
    if final_step is not None:
        prev_state, final_outcome = final_step
        chain.append((target, final_outcome))
        cursor = prev_state
    while parents.get(cursor) is not None:
        parent_pair = parents[cursor]
        assert parent_pair is not None
        prev_state, outcome = parent_pair
        chain.append((cursor, outcome))
        cursor = prev_state
    chain.reverse()
    return tuple(
        CounterexampleStep(
            index=idx,
            actor=outcome.actor,
            action=outcome.action,
            state_snapshot=state.state_dict(),
            explanation=outcome.explanation,
        )
        for idx, (state, outcome) in enumerate(chain)
    )
