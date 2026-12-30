"""Provenance, observed code reality, ratification proofs, and drift alert records.

Keeps Observed Reality strictly separated from Normative TBox intent so AST syncs
never silently overwrite ratified architectural rules.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Literal

from ontology_toolkit.domain.identifiers import ScopedEntityId
from ontology_toolkit.domain.models import FactStatus

SourceKind = Literal["code_ast", "sql_query", "sql_ddl", "openapi", "protobuf", "adr", "unstructured"]
ObservedFactKind = Literal[
    "symbol",
    "table_read",
    "table_write",
    "table_ddl",
    "api_route",
    "dto_field",
    "event_schema",
]
ProposalKind = Literal["entity", "invariant", "flow", "alias", "relation"]
DriftSeverity = Literal["critical", "high", "medium"]
DriftKind = Literal[
    "boundary_sql_violation",
    "glossary_alias_drift",
    "unmodeled_table_mutation",
    "stale_proposal",
]


@dataclass(frozen=True)
class Provenance:
    source_kind: SourceKind
    source_uri: str
    repo_name: str = ""
    git_sha: str = ""
    line_number: int | None = None
    authority_tier: float = 1.0
    verbatim_quote: str = ""
    captured_at: str = ""


@dataclass(frozen=True)
class RatificationProof:
    policy: str
    actor: str
    evidence_uri: str
    ratified_at: str


@dataclass(frozen=True)
class ObservedFact:
    fact_id: str
    kind: ObservedFactKind
    context: str
    subject: str
    predicate: str
    target: str
    provenance: Provenance
    metadata: dict[str, str] = field(default_factory=dict)


@dataclass(frozen=True)
class Proposal:
    proposal_id: str
    status: FactStatus
    context: str
    proposal_kind: ProposalKind
    target_name: str
    payload: dict[str, object]
    provenance: Provenance
    ttl_days: int = 21
    ratification: RatificationProof | None = None
    superseded_by: str | None = None


@dataclass(frozen=True)
class DriftAlert:
    alert_id: str
    kind: DriftKind
    severity: DriftSeverity
    rule_id: str
    context: str
    normative_rule: str
    observed_detail: str
    remediation: str
    provenance: Provenance
    quarantined: bool = False
    ticket_ref: str | None = None


@dataclass(frozen=True)
class PolysemyCollision:
    raw_term: str
    contexts: tuple[str, ...]
    candidates: tuple[ScopedEntityId, ...]
    recommendation: str
