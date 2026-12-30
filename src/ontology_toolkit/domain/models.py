"""Canonical current-state TBox domain models, action contracts, and formal flows."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Literal

from ontology_toolkit.domain.identifiers import ScopedEntityId

FactStatus = Literal["assumption", "proposed", "ratified", "superseded"]
DeliveryMode = Literal["at_most_once", "at_least_once", "exactly_once", "may_be_lost"]
FlowStepKind = Literal["call", "emit_event", "handle_event", "set_state", "timer", "await_signal"]


@dataclass(frozen=True)
class InvariantSpec:
    id: str
    rule: str
    adr_ref: str | None = None


@dataclass(frozen=True)
class StateTransition:
    from_state: str
    to_state: str
    trigger: str
    guard: str | None = None


@dataclass(frozen=True)
class ActionContract:
    name: str
    entity_id: ScopedEntityId
    preconditions: tuple[str, ...] = ()
    postconditions: tuple[str, ...] = ()
    allowed_callers: tuple[str, ...] = ()
    forbidden_callers: tuple[str, ...] = ()
    idempotent: bool = False
    endpoint: str | None = None
    emits_events: tuple[str, ...] = ()


@dataclass(frozen=True)
class EntitySpec:
    entity_id: ScopedEntityId
    owner: str
    scoped_aliases: tuple[str, ...] = ()
    disjoint_from: tuple[ScopedEntityId, ...] = ()
    primary_store: str | None = None
    sole_writer: str | None = None
    sole_reader: str | None = None
    states: tuple[str, ...] = ()
    transitions: tuple[StateTransition, ...] = ()
    invariants: tuple[InvariantSpec, ...] = ()
    actions: tuple[ActionContract, ...] = ()
    implemented_by: tuple[str, ...] = ()
    summary: str = ""


@dataclass(frozen=True)
class RelationEdge:
    subject: str
    predicate: str
    target: str
    context: str
    cardinality: str = "1:N"
    provenance_uri: str = ""


@dataclass(frozen=True)
class FlowStep:
    step_id: str
    kind: FlowStepKind
    actor: str
    target: str = ""
    entity_id: ScopedEntityId | None = None
    from_state: str | None = None
    to_state: str | None = None
    event_name: str | None = None
    delivery: DeliveryMode = "exactly_once"
    idempotent: bool = True
    can_timeout: bool = False
    max_retries: int = 0


@dataclass(frozen=True)
class FlowSpec:
    flow_id: str
    title: str
    initial_states: dict[str, str] = field(default_factory=dict)
    terminal_states: dict[str, tuple[str, ...]] = field(default_factory=dict)
    invariants: tuple[str, ...] = ()
    steps: tuple[FlowStep, ...] = ()
    status: FactStatus = "ratified"


@dataclass(frozen=True)
class BoundedContextTBox:
    context: str
    display_name: str
    owner: str
    entities: tuple[EntitySpec, ...] = ()
    edges: tuple[RelationEdge, ...] = ()
    flows: tuple[FlowSpec, ...] = ()
