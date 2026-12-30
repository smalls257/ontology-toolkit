"""Parsers for TLC 2.19 stdout metrics, coverage, violations, and error traces."""

from __future__ import annotations

import re

from ontology_toolkit.domain.verification import CounterexampleStep

_STATE_HEADER_RE = re.compile(r"^State\s+(\d+):\s*<([^>]+)>\s*$")
_VAR_ASSIGN_RE = re.compile(r'^/\\\s+([A-Za-z0-9_]+)\s*=\s*"([^"]*)"\s*$')
_STEP_PREFIX_RE = re.compile(r"^Step_(\d+)_")


def is_model_check_violation(stdout: str) -> bool:
    """Return True when TLC output reports an invariant, property, or deadlock violation."""
    return (
        "is violated" in stdout
        or "is equal to FALSE" in stdout
        or "Deadlock reached" in stdout
    )


def parse_state_counts(stdout: str) -> tuple[int, int]:
    """Return (distinct_states, total_states_generated) from TLC stdout."""
    gen = re.search(r"(\d+)\s+states\s+generated,\s+(\d+)\s+distinct\s+states", stdout)
    if gen:
        return int(gen.group(2)), int(gen.group(1))
    return 0, 0


def parse_action_coverage(stdout: str) -> dict[str, int]:
    """Extract per-action firing counts when TLC coverage output is present."""
    coverage: dict[str, int] = {}
    for match in re.finditer(r"<([A-Za-z0-9_]+)[^>]*>:\s*(\d+)", stdout):
        coverage[match.group(1)] = int(match.group(2))
    return dict(sorted(coverage.items()))


def extract_violation(stdout: str) -> str:
    """Extract the violated invariant name or failure reason from TLC stdout."""
    match = re.search(r"Invariant\s+([A-Za-z0-9_]+)\s+is\s+violated", stdout)
    if match:
        return match.group(1)
    if "Deadlock reached" in stdout:
        return "deadlock_reached"
    return "tlc_invariant_violated"


def parse_counterexample(
    stdout: str,
    var_to_entity: dict[str, str],
    action_actors: dict[str, str] | None = None,
) -> tuple[CounterexampleStep, ...]:
    """Reconstruct CounterexampleStep sequence from TLC's error-trace output."""
    blocks = _split_state_blocks(stdout)
    actors = action_actors or {}
    steps: list[CounterexampleStep] = []
    for state_num, header, assignments in blocks:
        action = _extract_action_id(header)
        snapshot = _map_entity_snapshot(assignments, var_to_entity)
        steps.append(
            CounterexampleStep(
                index=state_num - 1,
                actor=_resolve_actor(action, actors),
                action=action,
                state_snapshot=snapshot,
                explanation=header.strip(),
            )
        )
    return tuple(steps)


def _resolve_actor(action: str, actors: dict[str, str]) -> str:
    if action in actors:
        return actors[action]
    step_match = _STEP_PREFIX_RE.match(action)
    if step_match:
        prefix = f"Step_{step_match.group(1)}_"
        for key, actor in actors.items():
            if key.startswith(prefix):
                return actor
    return "tlc"


def _split_state_blocks(stdout: str) -> list[tuple[int, str, list[tuple[str, str]]]]:
    blocks: list[tuple[int, str, list[tuple[str, str]]]] = []
    current: tuple[int, str, list[tuple[str, str]]] | None = None
    for raw_line in stdout.splitlines():
        line = raw_line.strip()
        header_match = _STATE_HEADER_RE.match(line)
        if header_match:
            if current is not None:
                blocks.append(current)
            current = (int(header_match.group(1)), header_match.group(2), [])
            continue
        if current is None:
            continue
        assign_match = _VAR_ASSIGN_RE.match(line)
        if assign_match:
            current[2].append((assign_match.group(1), assign_match.group(2)))
    if current is not None:
        blocks.append(current)
    return blocks


def _extract_action_id(header: str) -> str:
    cleaned = header.strip()
    if cleaned == "Initial predicate":
        return "init"
    return cleaned.split()[0]


def _map_entity_snapshot(
    assignments: list[tuple[str, str]],
    var_to_entity: dict[str, str],
) -> dict[str, str]:
    snapshot: dict[str, str] = {}
    for var_name, value in assignments:
        entity_key = var_to_entity.get(var_name)
        if entity_key is not None:
            snapshot[entity_key] = value
    return snapshot
