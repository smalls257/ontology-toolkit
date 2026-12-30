"""AST table-write instrumentation checks for runtime trace validation."""

from __future__ import annotations

import re
from collections.abc import Sequence

from ontology_toolkit.domain import (
    compute_unambiguous_bare_tables,
    normalize_actor_ref,
    stores_match,
)
from ontology_toolkit.domain.evidence import ObservedFact
from ontology_toolkit.domain.models import EntitySpec


def find_uninstrumented_writes(
    entities: Sequence[EntitySpec],
    observed_facts: Sequence[ObservedFact],
) -> tuple[str, ...]:
    """Return sorted labels for table_write facts targeting a primary store without contract."""
    unambiguous = compute_unambiguous_bare_tables(
        entity.primary_store for entity in entities if entity.primary_store
    )
    flagged: list[str] = []
    for fact in observed_facts:
        if fact.kind != "table_write":
            continue
        for entity in entities:
            if stores_match(fact.target, entity.primary_store, unambiguous) and not _is_instrumented(
                fact, entity
            ):
                flagged.append(_format_uninstrumented_label(fact))
    return tuple(sorted(set(flagged)))


def _is_instrumented(fact: ObservedFact, entity: EntitySpec) -> bool:
    allowed = {
        cand for cand in (*entity.implemented_by, *(act.name for act in entity.actions)) if cand
    }
    func_name = str(fact.metadata.get("function", "")).strip()
    if func_name and func_name in allowed:
        return True
    source_uri = fact.provenance.source_uri
    for impl in entity.implemented_by:
        if ("/" in impl or "." in impl) and re.search(rf"(?:^|/){re.escape(impl)}$", source_uri):
            return True
    return _is_explicit_action_subject(fact.subject) and fact.subject in allowed


def _is_explicit_action_subject(subject: str) -> bool:
    cleaned = subject.strip().lower()
    return bool(cleaned) and normalize_actor_ref(cleaned) == cleaned


def _format_uninstrumented_label(fact: ObservedFact) -> str:
    func_name = str(fact.metadata.get("function", "")).strip()
    if func_name:
        return f"{fact.subject}:{func_name}"
    if not _is_explicit_action_subject(fact.subject):
        return f"{fact.subject}:{fact.provenance.source_uri}"
    return fact.subject
