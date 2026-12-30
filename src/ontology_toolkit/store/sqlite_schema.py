"""SQLite DDL and population helpers for the disposable ontology index."""

from __future__ import annotations

import json
import sqlite3
from collections.abc import Sequence

from ontology_toolkit.domain.evidence import DriftAlert, ObservedFact
from ontology_toolkit.domain.identifiers import normalize_store_ref
from ontology_toolkit.domain.models import BoundedContextTBox, EntitySpec
from ontology_toolkit.store.codec_tbox import encode_entity

_SCHEMA_SQL = """
CREATE TABLE entities (
    canonical_id TEXT PRIMARY KEY,
    context TEXT NOT NULL,
    name TEXT NOT NULL,
    owner TEXT NOT NULL,
    payload_json TEXT NOT NULL
);

CREATE VIRTUAL TABLE entities_fts USING fts5(
    canonical_id,
    context,
    aliases,
    summary,
    invariants,
    actions
);

CREATE TABLE edges (
    subject TEXT NOT NULL,
    predicate TEXT NOT NULL,
    target TEXT NOT NULL,
    context TEXT NOT NULL,
    cardinality TEXT NOT NULL,
    provenance_uri TEXT NOT NULL,
    source_kind TEXT NOT NULL
);

CREATE INDEX idx_edges_subject ON edges(subject);
CREATE INDEX idx_edges_target ON edges(target);
"""


def populate_sqlite_index(
    conn: sqlite3.Connection,
    tboxes: Sequence[BoundedContextTBox],
    observed: Sequence[ObservedFact],
    drift: Sequence[DriftAlert],
) -> None:
    """Create schema and populate entities, FTS5, and edges tables."""
    conn.executescript(_SCHEMA_SQL)
    for tbox in tboxes:
        _insert_tbox(conn, tbox)
    _insert_observed_edges(conn, observed, _build_store_map(tboxes))
    _insert_drift_edges(conn, drift)
    conn.commit()


def _insert_tbox(conn: sqlite3.Connection, tbox: BoundedContextTBox) -> None:
    for entity in tbox.entities:
        _insert_entity(conn, entity)
        _insert_entity_ownership_edges(conn, entity)
    for edge in tbox.edges:
        conn.execute(
            "INSERT INTO edges VALUES (?, ?, ?, ?, ?, ?, ?)",
            (edge.subject, edge.predicate, edge.target, edge.context, edge.cardinality, edge.provenance_uri, "normative"),
        )


def _insert_entity(conn: sqlite3.Connection, entity: EntitySpec) -> None:
    canonical = entity.entity_id.canonical
    payload_json = json.dumps(encode_entity(entity))
    conn.execute(
        "INSERT OR REPLACE INTO entities VALUES (?, ?, ?, ?, ?)",
        (canonical, entity.entity_id.context, entity.entity_id.name, entity.owner, payload_json),
    )
    invariants_text = " ".join(f"{inv.id} {inv.rule}" for inv in entity.invariants)
    actions_text = " ".join(act.name for act in entity.actions)
    aliases_text = " ".join(entity.scoped_aliases)
    conn.execute(
        "INSERT INTO entities_fts VALUES (?, ?, ?, ?, ?, ?)",
        (canonical, entity.entity_id.context, aliases_text, entity.summary, invariants_text, actions_text),
    )


def _insert_entity_ownership_edges(conn: sqlite3.Connection, entity: EntitySpec) -> None:
    canonical = entity.entity_id.canonical
    ctx = entity.entity_id.context
    norm_store = normalize_store_ref(entity.primary_store) if entity.primary_store else ""
    pairs = [
        ("owned_by", entity.owner),
        ("primary_store", norm_store),
        ("sole_writer", entity.sole_writer),
        ("sole_reader", entity.sole_reader),
    ]
    for predicate, target in pairs:
        if target:
            conn.execute(
                "INSERT INTO edges VALUES (?, ?, ?, ?, ?, ?, ?)",
                (canonical, predicate, target, ctx, "1:1", "", "ownership"),
            )


def _build_store_map(tboxes: Sequence[BoundedContextTBox]) -> dict[str, list[str]]:
    mapping: dict[str, list[str]] = {}
    for tbox in tboxes:
        for entity in tbox.entities:
            if entity.primary_store:
                mapping.setdefault(normalize_store_ref(entity.primary_store), []).append(entity.entity_id.canonical)
    return mapping


def _insert_observed_edges(
    conn: sqlite3.Connection,
    observed: Sequence[ObservedFact],
    store_map: dict[str, list[str]],
) -> None:
    for fact in observed:
        if fact.kind not in ("table_read", "table_write"):
            continue
        norm_target = normalize_store_ref(fact.target)
        _insert_observed_edge(conn, fact, norm_target)
        for canonical in store_map.get(norm_target, ()):
            _insert_observed_edge(conn, fact, canonical)


def _insert_observed_edge(conn: sqlite3.Connection, fact: ObservedFact, target: str) -> None:
    conn.execute(
        "INSERT INTO edges VALUES (?, ?, ?, ?, ?, ?, ?)",
        (fact.subject, fact.kind, target, fact.context, "N:M", fact.provenance.source_uri, "observed"),
    )


def _insert_drift_edges(conn: sqlite3.Connection, drift: Sequence[DriftAlert]) -> None:
    for alert in drift:
        conn.execute(
            "INSERT INTO edges VALUES (?, ?, ?, ?, ?, ?, ?)",
            (alert.context, alert.kind, alert.rule_id, alert.context, "1:N", alert.provenance.source_uri, "drift"),
        )
