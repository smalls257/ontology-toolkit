"""Map-edge coverage sensors, BFS/TLC verdicts, and runtime trace conformance records."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Literal


@dataclass(frozen=True)
class CoverageStatus:
    state: Literal["complete", "partial"]
    indexed_repos: tuple[str, ...]
    unindexed_repos: tuple[str, ...] = ()
    note: str = ""


@dataclass(frozen=True)
class CounterexampleStep:
    index: int
    actor: str
    action: str
    state_snapshot: dict[str, str]
    explanation: str


@dataclass(frozen=True)
class VerificationVerdict:
    passed: bool
    engine: Literal["bfs", "tlc"]
    flow_id: str
    states_explored: int
    transitions_explored: int
    action_coverage: dict[str, int] = field(default_factory=dict)
    vacuity_mutant_killed: bool | None = None
    violated_invariant: str | None = None
    counterexample: tuple[CounterexampleStep, ...] = ()
    tool_version: str = "stdlib-bfs-1.0"


@dataclass(frozen=True)
class TraceEvent:
    index: int
    timestamp: str
    actor: str
    operation: str
    entity_states: dict[str, str] = field(default_factory=dict)
    correlation_id: str = ""
    code_location: str = ""


@dataclass(frozen=True)
class TraceValidationVerdict:
    passed: bool
    flow_id: str
    events_checked: int
    rejected_at_index: int | None = None
    reason: str | None = None
    code_location: str | None = None
    uninstrumented_writes: tuple[str, ...] = ()


@dataclass(frozen=True)
class ContractViolation:
    rule_id: str
    file_path: str
    line_number: int | None
    finding: str
    remediation: str


@dataclass(frozen=True)
class ContractValidationReport:
    passed: bool
    checked_files: tuple[str, ...]
    violations: tuple[ContractViolation, ...] = ()
