"""Disposable SQLite + FTS5 graph index for concept search, neighborhood, and blast radius."""

from __future__ import annotations

import json
import re
import sqlite3
from collections.abc import Sequence
from pathlib import Path

from ontology_toolkit.domain.evidence import DriftAlert, ObservedFact
from ontology_toolkit.domain.identifiers import ScopedEntityId
from ontology_toolkit.domain.models import BoundedContextTBox, EntitySpec, RelationEdge
from ontology_toolkit.domain.result import Err, Ok, Result
from ontology_toolkit.store.codec_tbox import decode_entity
from ontology_toolkit.store.sqlite_schema import populate_sqlite_index

_TOKEN_RE = re.compile(r"[A-Za-z0-9_]+")


class SqliteOntologyIndex:
    """Query interface over a disposable SQLite ontology graph and FTS5 index."""

    def __init__(self, conn: sqlite3.Connection) -> None:
        self._conn = conn

    def close(self) -> None:
        self._conn.close()

    def search_concepts(self, query: str, limit: int = 10) -> tuple[EntitySpec, ...]:
        """Full-text search across canonical IDs, aliases, summaries, invariants, and actions."""
        fts_query = _format_fts_query(query)
        if not fts_query or limit <= 0:
            return ()
        rows = self._conn.execute(
            "SELECT e.payload_json FROM entities_fts f "
            "JOIN entities e ON e.canonical_id = f.canonical_id "
            "WHERE entities_fts MATCH ? ORDER BY rank LIMIT ?",
            (fts_query, limit),
        ).fetchall()
        return _decode_entity_rows(rows)

    def get_neighborhood(
        self,
        terms: Sequence[str],
        contexts: Sequence[str] | None = None,
        max_depth: int = 2,
    ) -> tuple[tuple[EntitySpec, ...], tuple[RelationEdge, ...]]:
        """Return entities and edges within max_depth (capped at 2) of matching terms."""
        depth = min(max(max_depth, 0), 2)
        seeds = self._resolve_seed_entities(terms, contexts)
        if not seeds:
            return (), ()
        visited_nodes = {entity.entity_id.canonical for entity in seeds}
        collected_edges = self._expand_bfs(visited_nodes, depth)
        entities = self._fetch_entities_by_ids(visited_nodes)
        return entities, collected_edges

    def compute_blast_radius(
        self,
        entity_id: ScopedEntityId,
        include_observed_drift: bool = True,
    ) -> dict[str, tuple[str, ...]]:
        """Compute 1-hop, 2-hop neighbors and affected owners for an entity."""
        root_id = entity_id.canonical
        allowed_kinds = ("normative", "ownership", "observed", "drift") if include_observed_drift else ("normative", "ownership")
        hop1 = self._one_hop_neighbors({root_id}, allowed_kinds) - {root_id}
        hop2 = self._one_hop_neighbors(hop1, allowed_kinds) - hop1 - {root_id}
        owners = self._collect_owners({root_id} | hop1 | hop2, allowed_kinds)
        return {
            "hop1": tuple(sorted(hop1)),
            "hop2": tuple(sorted(hop2)),
            "owners": tuple(sorted(owners)),
        }

    def _resolve_seed_entities(
        self,
        terms: Sequence[str],
        contexts: Sequence[str] | None,
    ) -> tuple[EntitySpec, ...]:
        ctx_filter = {c.lower() for c in contexts} if contexts is not None else None
        by_id: dict[str, EntitySpec] = {}
        for term in terms:
            for entity in self.search_concepts(term, limit=25):
                if ctx_filter is None or entity.entity_id.context.lower() in ctx_filter:
                    by_id[entity.entity_id.canonical] = entity
        return tuple(by_id.values())

    def _expand_bfs(self, visited_nodes: set[str], depth: int) -> tuple[RelationEdge, ...]:
        frontier = set(visited_nodes)
        edges_by_key: dict[tuple[str, str, str, str], RelationEdge] = {}
        for _ in range(depth):
            if not frontier:
                break
            frontier = self._step_frontier(frontier, visited_nodes, edges_by_key)
        return tuple(edges_by_key.values())

    def _step_frontier(
        self,
        frontier: set[str],
        visited_nodes: set[str],
        edges_by_key: dict[tuple[str, str, str, str], RelationEdge],
    ) -> set[str]:
        placeholders = ",".join("?" for _ in frontier)
        rows = self._conn.execute(
            f"SELECT subject, predicate, target, context, cardinality, provenance_uri "
            f"FROM edges WHERE subject IN ({placeholders}) OR target IN ({placeholders})",
            tuple(frontier) + tuple(frontier),
        ).fetchall()
        next_frontier: set[str] = set()
        for subj, pred, tgt, ctx, card, prov in rows:
            edges_by_key[(subj, pred, tgt, ctx)] = RelationEdge(subj, pred, tgt, ctx, card, prov)
            _record_unvisited((subj, tgt), visited_nodes, next_frontier)
        return next_frontier

    def _fetch_entities_by_ids(self, canonical_ids: set[str]) -> tuple[EntitySpec, ...]:
        if not canonical_ids:
            return ()
        placeholders = ",".join("?" for _ in canonical_ids)
        rows = self._conn.execute(
            f"SELECT payload_json FROM entities WHERE canonical_id IN ({placeholders}) ORDER BY canonical_id",
            tuple(sorted(canonical_ids)),
        ).fetchall()
        return _decode_entity_rows(rows)

    def _one_hop_neighbors(self, nodes: set[str], allowed_kinds: tuple[str, ...]) -> set[str]:
        if not nodes:
            return set()
        n_ph = ",".join("?" for _ in nodes)
        k_ph = ",".join("?" for _ in allowed_kinds)
        params = tuple(nodes) + tuple(nodes) + allowed_kinds
        rows = self._conn.execute(
            f"SELECT subject, target FROM edges WHERE (subject IN ({n_ph}) OR target IN ({n_ph})) "
            f"AND source_kind IN ({k_ph})",
            params,
        ).fetchall()
        return {node for row in rows for node in row}

    def _collect_owners(self, nodes: set[str], allowed_kinds: tuple[str, ...]) -> set[str]:
        if not nodes:
            return set()
        n_ph = ",".join("?" for _ in nodes)
        entity_rows = self._conn.execute(
            f"SELECT owner FROM entities WHERE canonical_id IN ({n_ph})",
            tuple(nodes),
        ).fetchall()
        owners = {row[0] for row in entity_rows if row[0]}
        k_ph = ",".join("?" for _ in allowed_kinds)
        edge_rows = self._conn.execute(
            f"SELECT target FROM edges WHERE subject IN ({n_ph}) "
            f"AND predicate IN ('owned_by', 'sole_writer', 'sole_reader') AND source_kind IN ({k_ph})",
            tuple(nodes) + allowed_kinds,
        ).fetchall()
        return owners | {row[0] for row in edge_rows if row[0]}


def build_sqlite_index(
    db_path: Path,
    tboxes: Sequence[BoundedContextTBox],
    observed: Sequence[ObservedFact] = (),
    drift: Sequence[DriftAlert] = (),
) -> Result[SqliteOntologyIndex]:
    """Rebuild a disposable SQLite ontology index at db_path (or :memory:)."""
    try:
        conn = _open_fresh_connection(db_path)
        populate_sqlite_index(conn, tboxes, observed, drift)
        return Ok(SqliteOntologyIndex(conn))
    except (OSError, sqlite3.Error) as exc:
        return Err(error=f"failed to build SQLite index: {exc}", code="sqlite_build_error")


def _open_fresh_connection(db_path: Path) -> sqlite3.Connection:
    if str(db_path) == ":memory:":
        return sqlite3.connect(":memory:")
    db_path.parent.mkdir(parents=True, exist_ok=True)
    db_path.unlink(missing_ok=True)
    return sqlite3.connect(str(db_path))


def _format_fts_query(query: str) -> str:
    tokens = _TOKEN_RE.findall(query)
    return " ".join(f'"{tok}"' for tok in tokens)


def _record_unvisited(nodes: tuple[str, str], visited_nodes: set[str], next_frontier: set[str]) -> None:
    for node in nodes:
        if node not in visited_nodes:
            visited_nodes.add(node)
            next_frontier.add(node)


def _decode_entity_rows(rows: list[tuple[str]]) -> tuple[EntitySpec, ...]:
    entities: list[EntitySpec] = []
    for (payload_json,) in rows:
        res = decode_entity(json.loads(payload_json))
        if res.is_ok:
            entities.append(res.value)
    return tuple(entities)
