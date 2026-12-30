"""Drift sensors comparing observed code/SQL/DTO facts against normative TBoxes.

Restores Sensor (Decipherability) by turning silent architectural drift into
explicit, quarantinable DriftAlert records without mutating normative TBoxes.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import replace

from ontology_toolkit.domain import (
    compute_unambiguous_bare_tables,
    normalize_actor_ref,
    stores_match,
)
from ontology_toolkit.domain.evidence import DriftAlert, ObservedFact
from ontology_toolkit.domain.models import BoundedContextTBox, EntitySpec
from ontology_toolkit.domain.result import Err, Ok, Result

_LEGACY_ORG_ALIASES = frozenset({"customer_org_id", "customerorgid"})
_ACCOUNT_ORG_ALIASES = frozenset({"account_id", "accountid"})


def diff_observed_vs_normative(
    tboxes: Sequence[BoundedContextTBox],
    observed: Sequence[ObservedFact],
    existing_alerts: Sequence[DriftAlert] = (),
) -> tuple[DriftAlert, ...]:
    """Detect SQL boundary violations and glossary alias drift against normative TBoxes."""
    existing_by_id = {alert.alert_id: alert for alert in existing_alerts}
    unambiguous = compute_unambiguous_bare_tables(
        entity.primary_store for tb in tboxes for entity in tb.entities if entity.primary_store
    )
    store_entities = _collect_store_entities(tboxes)
    alerts: list[DriftAlert] = []
    for fact in observed:
        if fact.kind in ("table_read", "table_write"):
            alerts.extend(_detect_sql_violations(fact, store_entities, unambiguous, existing_by_id))
        elif fact.kind == "dto_field":
            alerts.extend(_detect_alias_drift(fact, tboxes, existing_by_id))
    return tuple(alerts)


def quarantine_drift_alert(
    alerts: Sequence[DriftAlert],
    alert_id: str,
    ticket_ref: str | None = None,
) -> Result[tuple[DriftAlert, ...]]:
    """Mark a DriftAlert as quarantined with an optional tracking ticket reference."""
    if not any(alert.alert_id == alert_id for alert in alerts):
        return Err(error=f"drift alert {alert_id!r} not found", code="alert_not_found")
    updated = tuple(
        replace(alert, quarantined=True, ticket_ref=ticket_ref) if alert.alert_id == alert_id else alert
        for alert in alerts
    )
    return Ok(updated)


def _collect_store_entities(tboxes: Sequence[BoundedContextTBox]) -> tuple[EntitySpec, ...]:
    return tuple(entity for tbox in tboxes for entity in tbox.entities if entity.primary_store)


def _detect_sql_violations(
    fact: ObservedFact,
    store_entities: Sequence[EntitySpec],
    unambiguous: frozenset[str],
    existing_by_id: dict[str, DriftAlert],
) -> list[DriftAlert]:
    violations: list[DriftAlert] = []
    for entity in store_entities:
        if entity.primary_store and stores_match(fact.target, entity.primary_store, unambiguous):
            alert = _check_entity_sql_access(fact, entity, existing_by_id)
            if alert is not None:
                violations.append(alert)
    return violations


def _check_entity_sql_access(
    fact: ObservedFact,
    entity: EntitySpec,
    existing_by_id: dict[str, DriftAlert],
) -> DriftAlert | None:
    expected = entity.sole_reader if fact.kind == "table_read" else entity.sole_writer
    role_label = "sole_reader" if fact.kind == "table_read" else "sole_writer"
    if not expected or normalize_actor_ref(fact.subject) == normalize_actor_ref(expected):
        return None
    alert_id = f"drift:sql:{entity.entity_id.canonical}:{fact.kind}:{fact.subject}:{fact.target}"
    return _preserve_quarantine(
        DriftAlert(
            alert_id=alert_id,
            kind="boundary_sql_violation",
            severity="critical",
            rule_id="ONT-DRIFT-SQL-001",
            context=fact.context,
            normative_rule=f"{entity.entity_id.canonical} {role_label} is {expected}",
            observed_detail=f"{fact.subject} performed {fact.kind} on {fact.target}",
            remediation=f"Route access through {expected} API instead of direct SQL on {fact.target}.",
            provenance=fact.provenance,
        ),
        existing_by_id,
    )


def _detect_alias_drift(
    fact: ObservedFact,
    tboxes: Sequence[BoundedContextTBox],
    existing_by_id: dict[str, DriftAlert],
) -> list[DriftAlert]:
    field_name = _extract_dto_field_name(fact)
    if not field_name:
        return []
    reason = _find_alias_collision_reason(field_name, fact.context, tboxes)
    if reason is None:
        return []
    alert_id = f"drift:alias:{fact.context}:{fact.subject}:{field_name}"
    alert = _preserve_quarantine(
        DriftAlert(
            alert_id=alert_id,
            kind="glossary_alias_drift",
            severity="high",
            rule_id="ONT-DRIFT-ALIAS-001",
            context=fact.context,
            normative_rule=reason,
            observed_detail=f"DTO field '{field_name}' on {fact.subject} uses non-canonical alias",
            remediation="Replace legacy or disjoint alias with canonical bounded-context identifier.",
            provenance=fact.provenance,
        ),
        existing_by_id,
    )
    return [alert]


def _extract_dto_field_name(fact: ObservedFact) -> str:
    return fact.target.strip() or fact.subject.strip()


def _find_alias_collision_reason(
    field_name: str,
    fact_context: str,
    tboxes: Sequence[BoundedContextTBox],
) -> str | None:
    lowered = field_name.lower()
    if _has_tenant_entity(tboxes):
        if lowered in _LEGACY_ORG_ALIASES:
            return "Canonical entity is Tenant; legacy org aliases are forbidden."
        if lowered in _ACCOUNT_ORG_ALIASES and not _context_owns_account(fact_context, tboxes):
            return "Canonical entity is Tenant; account_id/accountId alias is forbidden."
    return _check_disjoint_collision(lowered, fact_context, tboxes)


def _has_tenant_entity(tboxes: Sequence[BoundedContextTBox]) -> bool:
    return any(entity.entity_id.name.lower() == "tenant" for tbox in tboxes for entity in tbox.entities)


def _context_owns_account(fact_context: str, tboxes: Sequence[BoundedContextTBox]) -> bool:
    norm_ctx = fact_context.strip().lower()
    return any(
        entity.entity_id.context.lower() == norm_ctx and entity.entity_id.name.lower() == "account"
        for tbox in tboxes
        for entity in tbox.entities
    )


def _check_disjoint_collision(
    lowered_field: str,
    fact_context: str,
    tboxes: Sequence[BoundedContextTBox],
) -> str | None:
    norm_ctx = fact_context.strip().lower()
    for tbox in tboxes:
        if tbox.context.strip().lower() != norm_ctx:
            continue
        for entity in tbox.entities:
            for disjoint in entity.disjoint_from:
                disjoint_forms = {disjoint.name.lower(), f"{disjoint.name.lower()}_id", f"{disjoint.name.lower()}id"}
                if lowered_field in disjoint_forms:
                    return f"{entity.entity_id.canonical} is disjoint_from {disjoint.canonical}."
    return None


def _preserve_quarantine(alert: DriftAlert, existing_by_id: dict[str, DriftAlert]) -> DriftAlert:
    prior = existing_by_id.get(alert.alert_id)
    if prior is None or not prior.quarantined:
        return alert
    return replace(alert, quarantined=True, ticket_ref=prior.ticket_ref)
