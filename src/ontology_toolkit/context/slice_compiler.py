"""Normative domain-slice compiler with strict ratification and token-budget filters."""

from __future__ import annotations

from collections.abc import Sequence

from ontology_toolkit.context.budget import fit_slice_to_budget
from ontology_toolkit.context.serializers import (
    collect_active_drift,
    collect_invariants,
    serialize_coverage,
    serialize_edge,
    serialize_entity,
    serialize_glossary,
)
from ontology_toolkit.domain import (
    BoundedContextTBox,
    CoverageStatus,
    DriftAlert,
    EntitySpec,
    FlowSpec,
    Proposal,
    RelationEdge,
)


def compile_domain_slice(
    tboxes: Sequence[BoundedContextTBox],
    terms: Sequence[str],
    coverage: CoverageStatus,
    drift_alerts: Sequence[DriftAlert] = (),
    proposals: Sequence[Proposal] = (),
    bounded_contexts: Sequence[str] | None = None,
    max_depth: int = 2,
    token_budget: int = 1200,
) -> dict[str, object]:
    """Compile a ratified, token-budgeted domain slice anchored around query terms."""
    # Unratified proposals must never leak into normative agent context slices.
    _ = [p for p in proposals if p.status == "ratified"]
    effective_depth = min(2, max(1, max_depth))
    selected_tboxes = _filter_tboxes(tboxes, bounded_contexts)
    normalized_terms = [t.strip().lower() for t in terms if t.strip()]
    entities, edges = _expand_slice_graph(selected_tboxes, normalized_terms, effective_depth)
    flows = _matched_ratified_flows(selected_tboxes, normalized_terms, entities)
    payload = _build_slice_payload(coverage, entities, edges, flows, drift_alerts, bounded_contexts, effective_depth, token_budget)
    return fit_slice_to_budget(payload, token_budget)


def _build_slice_payload(
    coverage: CoverageStatus,
    entities: Sequence[EntitySpec],
    edges: Sequence[RelationEdge],
    flows: Sequence[FlowSpec],
    drift_alerts: Sequence[DriftAlert],
    bounded_contexts: Sequence[str] | None,
    effective_depth: int,
    token_budget: int,
) -> dict[str, object]:
    return {
        "coverage_status": serialize_coverage(coverage),
        "canonical_glossary": [serialize_glossary(e) for e in entities],
        "entities": [serialize_entity(e) for e in entities],
        "relations": [serialize_edge(edge) for edge in edges],
        "invariants": collect_invariants(entities, flows),
        "active_drift_warnings": collect_active_drift(drift_alerts, bounded_contexts),
        "effective_depth": effective_depth,
        "estimated_tokens": token_budget,
    }


def _filter_tboxes(
    tboxes: Sequence[BoundedContextTBox],
    bounded_contexts: Sequence[str] | None,
) -> list[BoundedContextTBox]:
    if bounded_contexts is None:
        return list(tboxes)
    allowed = {ctx.strip().lower() for ctx in bounded_contexts if ctx.strip()}
    return [tb for tb in tboxes if tb.context.lower() in allowed]


def _expand_slice_graph(
    tboxes: Sequence[BoundedContextTBox],
    terms: list[str],
    effective_depth: int,
) -> tuple[list[EntitySpec], list[RelationEdge]]:
    all_entities = [entity for tb in tboxes for entity in tb.entities]
    all_edges = [edge for tb in tboxes for edge in tb.edges]
    frontier = _find_seed_entities(all_entities, all_edges, terms)
    seen_ids = {e.entity_id.canonical for e in frontier}
    collected_edges: list[RelationEdge] = []
    for _ in range(effective_depth):
        frontier, hop_edges = _step_frontier(frontier, all_entities, all_edges, seen_ids)
        collected_edges.extend(hop_edges)
        if not frontier:
            break
    ordered_entities = [e for e in all_entities if e.entity_id.canonical in seen_ids]
    return ordered_entities, _dedupe_edges(collected_edges)


def _find_seed_entities(
    entities: Sequence[EntitySpec],
    edges: Sequence[RelationEdge],
    terms: list[str],
) -> list[EntitySpec]:
    if not terms:
        return []
    seeds = [e for e in entities if _entity_matches_terms(e, terms)]
    edge_refs = {ref for edge in edges if _edge_matches_terms(edge, terms) for ref in (edge.subject, edge.target)}
    seen = {e.entity_id.canonical for e in seeds}
    for entity in entities:
        if entity.entity_id.canonical not in seen and _entity_matches_ref(entity, edge_refs):
            seeds.append(entity)
            seen.add(entity.entity_id.canonical)
    return seeds


def _step_frontier(
    frontier: Sequence[EntitySpec],
    all_entities: Sequence[EntitySpec],
    all_edges: Sequence[RelationEdge],
    seen_ids: set[str],
) -> tuple[list[EntitySpec], list[RelationEdge]]:
    frontier_refs = {ref for entity in frontier for ref in _entity_refs(entity)}
    hop_edges = [e for e in all_edges if e.subject in frontier_refs or e.target in frontier_refs]
    neighbor_refs = {ref for edge in hop_edges for ref in (edge.subject, edge.target)}
    next_frontier: list[EntitySpec] = []
    for entity in all_entities:
        if entity.entity_id.canonical not in seen_ids and _entity_matches_ref(entity, neighbor_refs):
            seen_ids.add(entity.entity_id.canonical)
            next_frontier.append(entity)
    return next_frontier, hop_edges


def _entity_matches_terms(entity: EntitySpec, terms: list[str]) -> bool:
    haystack = " ".join(
        [
            entity.entity_id.canonical,
            entity.entity_id.name,
            entity.entity_id.context,
            entity.summary,
            entity.primary_store or "",
            *entity.scoped_aliases,
            *(a.name for a in entity.actions),
        ]
    ).lower()
    return any(term in haystack for term in terms)


def _edge_matches_terms(edge: RelationEdge, terms: list[str]) -> bool:
    haystack = f"{edge.subject} {edge.predicate} {edge.target}".lower()
    return any(term in haystack for term in terms)


def _entity_refs(entity: EntitySpec) -> tuple[str, ...]:
    return (entity.entity_id.canonical, entity.entity_id.name, *entity.scoped_aliases)


def _entity_matches_ref(entity: EntitySpec, refs: set[str]) -> bool:
    return any(ref in refs for ref in _entity_refs(entity))


def _dedupe_edges(edges: Sequence[RelationEdge]) -> list[RelationEdge]:
    seen: set[tuple[str, str, str, str]] = set()
    unique: list[RelationEdge] = []
    for edge in edges:
        key = (edge.subject, edge.predicate, edge.target, edge.context)
        if key not in seen:
            seen.add(key)
            unique.append(edge)
    return unique


def _matched_ratified_flows(
    tboxes: Sequence[BoundedContextTBox],
    terms: list[str],
    entities: Sequence[EntitySpec],
) -> list[FlowSpec]:
    entity_ids = {e.entity_id.canonical for e in entities}
    flows = [f for tb in tboxes for f in tb.flows if f.status == "ratified"]
    return [f for f in flows if _flow_is_relevant(f, terms, entity_ids)]


def _flow_is_relevant(flow: FlowSpec, terms: list[str], entity_ids: set[str]) -> bool:
    if any(step.entity_id and step.entity_id.canonical in entity_ids for step in flow.steps):
        return True
    haystack = f"{flow.flow_id} {flow.title}".lower()
    return any(term in haystack for term in terms)
