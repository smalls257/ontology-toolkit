"""Blast-radius impact compiler for proposed TBox entity changes."""

from __future__ import annotations

import re
from collections.abc import Sequence

from ontology_toolkit.context.budget import fit_blast_to_budget
from ontology_toolkit.domain import (
    BoundedContextTBox,
    DriftAlert,
    EntitySpec,
    Err,
    ObservedFact,
    Ok,
    RelationEdge,
    Result,
    ScopedEntityId,
    compute_unambiguous_bare_tables,
    normalize_store_ref,
    stores_match,
)


def compile_blast_radius_report(
    tboxes: Sequence[BoundedContextTBox],
    entity_id: ScopedEntityId,
    proposed_change: str,
    observed: Sequence[ObservedFact] = (),
    drift_alerts: Sequence[DriftAlert] = (),
    include_observed_drift: bool = True,
    token_budget: int = 1200,
) -> Result[dict[str, object]]:
    """Compile 1-hop, 2-hop, and observed hidden-coupling impacts for a proposed entity change."""
    target_match = _find_entity_with_tbox(tboxes, entity_id)
    if target_match is None:
        return Err(error=f"Entity {entity_id.canonical!r} not found in TBoxes", code="entity_not_found")
    target_tbox, target_entity = target_match
    direct_impacts, hop1_refs = _collect_direct_impacts(
        tboxes, target_entity, observed, drift_alerts, include_observed_drift
    )
    transitive_impacts, hop2_refs = _collect_transitive_impacts(tboxes, target_entity, hop1_refs)
    reviewers = _collect_reviewers(tboxes, target_tbox, target_entity, hop1_refs | hop2_refs)
    report: dict[str, object] = {
        "entity_id": target_entity.entity_id.canonical,
        "proposed_change": proposed_change,
        "direct_1hop_impacts": direct_impacts,
        "transitive_2hop_impacts": transitive_impacts,
        "required_reviewers": reviewers,
        "estimated_tokens": token_budget,
    }
    return Ok(fit_blast_to_budget(report, token_budget))


def _find_entity_with_tbox(
    tboxes: Sequence[BoundedContextTBox],
    entity_id: ScopedEntityId,
) -> tuple[BoundedContextTBox, EntitySpec] | None:
    for tbox in tboxes:
        for entity in tbox.entities:
            if entity.entity_id.context == entity_id.context and entity.entity_id.name == entity_id.name:
                return tbox, entity
    return None


def _collect_direct_impacts(
    tboxes: Sequence[BoundedContextTBox],
    entity: EntitySpec,
    observed: Sequence[ObservedFact],
    drift_alerts: Sequence[DriftAlert],
    include_observed_drift: bool,
) -> tuple[list[dict[str, object]], set[str]]:
    refs = _entity_refs(entity)
    impacts: list[dict[str, object]] = []
    neighbor_refs: set[str] = set()
    for edge in _all_edges(tboxes):
        if edge.subject in refs or edge.target in refs:
            impacts.append(_edge_impact(edge, "direct_1hop"))
            neighbor_refs.update((edge.subject, edge.target))
    if include_observed_drift:
        unambiguous = compute_unambiguous_bare_tables(
            item.primary_store for tb in tboxes for item in tb.entities if item.primary_store
        )
        impacts.extend(_observed_store_impacts(entity, observed, unambiguous))
        impacts.extend(_drift_store_impacts(entity, drift_alerts, unambiguous))
    return impacts, neighbor_refs - refs


def _collect_transitive_impacts(
    tboxes: Sequence[BoundedContextTBox],
    entity: EntitySpec,
    hop1_refs: set[str],
) -> tuple[list[dict[str, object]], set[str]]:
    if not hop1_refs:
        return [], set()
    root_refs = _entity_refs(entity)
    impacts: list[dict[str, object]] = []
    hop2_refs: set[str] = set()
    for edge in _all_edges(tboxes):
        touches_hop1 = edge.subject in hop1_refs or edge.target in hop1_refs
        touches_root = edge.subject in root_refs or edge.target in root_refs
        if touches_hop1 and not touches_root:
            impacts.append(_edge_impact(edge, "transitive_2hop"))
            hop2_refs.update((edge.subject, edge.target))
    return impacts, hop2_refs - root_refs


def _observed_store_impacts(
    entity: EntitySpec, observed: Sequence[ObservedFact], unambiguous: frozenset[str]
) -> list[dict[str, object]]:
    store = entity.primary_store
    if not store:
        return []
    return [
        {
            "kind": fact.kind,
            "severity": "critical_hidden_coupling",
            "subject": fact.subject,
            "target": fact.target,
            "context": fact.context,
            "source_uri": fact.provenance.source_uri,
        }
        for fact in observed
        if fact.kind in ("table_read", "table_write") and stores_match(fact.target, store, unambiguous)
    ]


def _drift_store_impacts(
    entity: EntitySpec, drift_alerts: Sequence[DriftAlert], unambiguous: frozenset[str]
) -> list[dict[str, object]]:
    store = entity.primary_store
    norm_store = normalize_store_ref(store) if store else ""
    impacts: list[dict[str, object]] = []
    for alert in drift_alerts:
        if alert.quarantined and alert.kind == "stale_proposal":
            continue
        if (impact := _match_drift_impact(entity, store or "", norm_store, unambiguous, alert)) is not None:
            impacts.append(impact)
    return impacts


def _match_drift_impact(
    entity: EntitySpec, store: str, norm_store: str, unambiguous: frozenset[str], alert: DriftAlert
) -> dict[str, object] | None:
    detail_lower = alert.observed_detail.lower()
    bare = norm_store.split(".")[-1] if norm_store else ""
    touches_bare = bool(bare and bare in unambiguous and re.search(rf"\b{re.escape(bare)}\b", detail_lower))
    touches_store = bool(store and (norm_store in detail_lower or store.lower() in detail_lower or touches_bare))
    touches_entity = entity.entity_id.name in alert.observed_detail or alert.context == entity.entity_id.context
    if not (touches_store or touches_entity):
        return None
    return {
        "kind": alert.kind,
        "severity": "critical_hidden_coupling" if touches_store else alert.severity,
        "alert_id": alert.alert_id,
        "context": alert.context,
        "observed_detail": alert.observed_detail,
        "remediation": alert.remediation,
    }


def _collect_reviewers(
    tboxes: Sequence[BoundedContextTBox],
    target_tbox: BoundedContextTBox,
    target_entity: EntitySpec,
    impacted_refs: set[str],
) -> list[str]:
    reviewers: list[str] = [target_entity.owner, target_tbox.owner]
    for tbox in tboxes:
        for entity in tbox.entities:
            if _entity_refs(entity) & impacted_refs:
                reviewers.extend((entity.owner, tbox.owner))
    return list(dict.fromkeys(r for r in reviewers if r))


def _all_edges(tboxes: Sequence[BoundedContextTBox]) -> list[RelationEdge]:
    return [edge for tb in tboxes for edge in tb.edges]


def _entity_refs(entity: EntitySpec) -> set[str]:
    return {entity.entity_id.canonical, entity.entity_id.name, *entity.scoped_aliases}


def _edge_impact(edge: RelationEdge, hop: str) -> dict[str, object]:
    return {
        "kind": hop,
        "severity": "structural",
        "subject": edge.subject,
        "predicate": edge.predicate,
        "target": edge.target,
        "context": edge.context,
    }
