"""Bounded-context polysemy collision detection and draft TBox bootstrapping.

Prevents cross-service God Class merges (Shield) by keeping homonymous symbols
scoped to their own bounded context via ScopedEntityId.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Sequence

from ontology_toolkit.domain import normalize_store_ref
from ontology_toolkit.domain.evidence import ObservedFact, PolysemyCollision
from ontology_toolkit.domain.identifiers import ScopedEntityId
from ontology_toolkit.domain.models import BoundedContextTBox, EntitySpec


def detect_polysemy_collisions(
    observed: Sequence[ObservedFact],
    existing_tboxes: Sequence[BoundedContextTBox] = (),
) -> tuple[PolysemyCollision, ...]:
    """Find identical concept names appearing across >= 2 distinct bounded contexts."""
    buckets: dict[str, list[tuple[str, str, ScopedEntityId]]] = defaultdict(list)
    _collect_observed_symbols(observed, buckets)
    _collect_tbox_symbols(existing_tboxes, buckets)
    collisions = [_build_collision(entries) for entries in buckets.values() if _has_multiple_contexts(entries)]
    return tuple(sorted(collisions, key=lambda item: item.raw_term.lower()))


def bootstrap_draft_tboxes(observed: Sequence[ObservedFact]) -> tuple[BoundedContextTBox, ...]:
    """Group observed symbol, table_ddl, and event_schema facts by context into draft TBoxes."""
    grouped: dict[str, dict[str, EntitySpec]] = defaultdict(dict)
    for fact in observed:
        if fact.kind not in ("symbol", "table_ddl", "event_schema"):
            continue
        _merge_fact_into_context(fact, grouped)
    return tuple(_build_draft_tbox(ctx, entities) for ctx, entities in sorted(grouped.items()))


def _extract_concept_name(fact: ObservedFact) -> str:
    target = fact.target.strip()
    if target:
        if fact.kind == "table_ddl":
            return normalize_store_ref(target).split(".")[-1]
        if fact.kind == "event_schema":
            return target.split("::")[-1].strip()
        return target
    subject = fact.subject.strip()
    if subject and not subject.startswith("svc:"):
        return subject
    return ""


def _collect_observed_symbols(
    observed: Sequence[ObservedFact],
    buckets: dict[str, list[tuple[str, str, ScopedEntityId]]],
) -> None:
    for fact in observed:
        if fact.kind not in ("symbol", "event_schema"):
            continue
        if fact.kind == "symbol" and fact.metadata.get("symbol_kind") in ("function", "method"):
            continue
        raw_name = _extract_concept_name(fact)
        ctx = fact.context.strip().lower()
        if not raw_name or not ctx:
            continue
        candidate = ScopedEntityId(context=ctx, name=raw_name)
        buckets[raw_name.lower()].append((raw_name, ctx, candidate))


def _collect_tbox_symbols(
    existing_tboxes: Sequence[BoundedContextTBox],
    buckets: dict[str, list[tuple[str, str, ScopedEntityId]]],
) -> None:
    for tbox in existing_tboxes:
        for entity in tbox.entities:
            ctx = entity.entity_id.context.strip().lower()
            name = entity.entity_id.name.strip()
            if name and ctx:
                buckets[name.lower()].append((name, ctx, entity.entity_id))
            _collect_entity_aliases(entity, ctx, buckets)


def _collect_entity_aliases(
    entity: EntitySpec,
    ctx: str,
    buckets: dict[str, list[tuple[str, str, ScopedEntityId]]],
) -> None:
    for alias in entity.scoped_aliases:
        cleaned = alias.strip()
        if cleaned and ctx:
            buckets[cleaned.lower()].append((cleaned, ctx, entity.entity_id))


def _has_multiple_contexts(entries: list[tuple[str, str, ScopedEntityId]]) -> bool:
    return len({ctx for _, ctx, _ in entries}) >= 2


def _build_collision(entries: list[tuple[str, str, ScopedEntityId]]) -> PolysemyCollision:
    raw_term = entries[0][0]
    contexts = tuple(sorted({ctx for _, ctx, _ in entries}))
    candidates = tuple(sorted({candidate for _, _, candidate in entries}))
    joined = ", ".join(candidate.canonical for candidate in candidates)
    return PolysemyCollision(
        raw_term=raw_term,
        contexts=contexts,
        candidates=candidates,
        recommendation=f"Keep '{raw_term}' separated by bounded context ({joined}) instead of global merging.",
    )


def _merge_fact_into_context(
    fact: ObservedFact,
    grouped: dict[str, dict[str, EntitySpec]],
) -> None:
    ctx = fact.context.strip().lower()
    raw_name = _extract_concept_name(fact)
    if not ctx or not raw_name:
        return
    if fact.kind == "symbol":
        if fact.metadata.get("symbol_kind") in ("function", "method") or not raw_name[0].isupper():
            return
    key = raw_name.lower()
    existing = grouped[ctx].get(key)
    grouped[ctx][key] = _upsert_entity_spec(existing, ctx, raw_name, fact)


def _upsert_entity_spec(
    existing: EntitySpec | None,
    ctx: str,
    raw_name: str,
    fact: ObservedFact,
) -> EntitySpec:
    store = (fact.target.strip() or raw_name) if fact.kind == "table_ddl" else None
    source_uri = fact.provenance.source_uri.strip()
    if existing is None:
        return EntitySpec(
            entity_id=ScopedEntityId(context=ctx, name=raw_name),
            owner=f"{ctx}-team",
            primary_store=store,
            implemented_by=(source_uri,) if source_uri else (),
            summary=f"Draft entity bootstrapped from {fact.kind}",
        )
    merged_sources = _append_unique(existing.implemented_by, source_uri)
    return EntitySpec(
        entity_id=existing.entity_id,
        owner=existing.owner,
        primary_store=existing.primary_store or store,
        implemented_by=merged_sources,
        summary=existing.summary,
    )


def _append_unique(items: tuple[str, ...], value: str) -> tuple[str, ...]:
    if not value or value in items:
        return items
    return (*items, value)


def _build_draft_tbox(ctx: str, entities: dict[str, EntitySpec]) -> BoundedContextTBox:
    ordered_entities = tuple(sorted(entities.values(), key=lambda item: item.entity_id))
    return BoundedContextTBox(
        context=ctx,
        display_name=ctx.capitalize(),
        owner=f"{ctx}-team",
        entities=ordered_entities,
    )
