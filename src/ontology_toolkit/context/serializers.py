"""Pure serialization helpers for normative domain slices."""

from __future__ import annotations

from collections.abc import Sequence

from ontology_toolkit.domain import (
    CoverageStatus,
    DriftAlert,
    EntitySpec,
    FlowSpec,
    RelationEdge,
)


def collect_invariants(
    entities: Sequence[EntitySpec],
    flows: Sequence[FlowSpec],
) -> list[dict[str, object]]:
    """Collect invariants from ratified entities and flows."""
    items: list[dict[str, object]] = [
        {"id": inv.id, "rule": inv.rule, "adr_ref": inv.adr_ref, "source": e.entity_id.canonical}
        for e in entities
        for inv in e.invariants
    ]
    for flow in flows:
        for rule in flow.invariants:
            items.append({"id": flow.flow_id, "rule": rule, "adr_ref": None, "source": flow.flow_id})
    return items


def collect_active_drift(
    drift_alerts: Sequence[DriftAlert],
    bounded_contexts: Sequence[str] | None,
) -> list[dict[str, object]]:
    """Collect active and quarantined code-level drift warnings for agent guardrails."""
    allowed = {c.strip().lower() for c in bounded_contexts if c.strip()} if bounded_contexts else None
    visible = [
        a
        for a in drift_alerts
        if (not a.quarantined or a.kind != "stale_proposal")
        and (allowed is None or a.context.lower() in allowed)
    ]
    return [
        {
            "alert_id": a.alert_id,
            "kind": a.kind,
            "severity": a.severity,
            "rule_id": a.rule_id,
            "context": a.context,
            "normative_rule": a.normative_rule,
            "observed_detail": a.observed_detail,
            "remediation": a.remediation,
            "quarantined": a.quarantined,
            "ticket_ref": a.ticket_ref,
        }
        for a in visible
    ]


def serialize_coverage(coverage: CoverageStatus) -> dict[str, object]:
    return {
        "state": coverage.state,
        "indexed_repos": list(coverage.indexed_repos),
        "unindexed_repos": list(coverage.unindexed_repos),
        "note": coverage.note,
    }


def serialize_glossary(entity: EntitySpec) -> dict[str, object]:
    return {
        "entity_id": entity.entity_id.canonical,
        "context": entity.entity_id.display_context,
        "owner": entity.owner,
        "aliases": list(entity.scoped_aliases),
        "summary": entity.summary,
    }


def serialize_entity(entity: EntitySpec) -> dict[str, object]:
    return {
        "entity_id": entity.entity_id.canonical,
        "owner": entity.owner,
        "primary_store": entity.primary_store,
        "sole_writer": entity.sole_writer,
        "sole_reader": entity.sole_reader,
        "states": list(entity.states),
        "actions": [a.name for a in entity.actions],
        "summary": entity.summary,
    }


def serialize_edge(edge: RelationEdge) -> dict[str, object]:
    return {
        "subject": edge.subject,
        "predicate": edge.predicate,
        "target": edge.target,
        "context": edge.context,
        "cardinality": edge.cardinality,
    }
