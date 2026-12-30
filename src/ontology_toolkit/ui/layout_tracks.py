"""Track routing and deterministic node ID helpers for the 1D Hybrid Atlas."""

from __future__ import annotations

import re
from collections.abc import Sequence

from ontology_toolkit.domain import (
    BoundedContextTBox,
    DriftAlert,
    normalize_actor_ref,
    normalize_store_ref,
)


def slugify(raw: str) -> str:
    cleaned = re.sub(r"[^a-zA-Z0-9]+", "_", raw.strip().lower()).strip("_")
    return cleaned or "item"


def entity_node_id(context: str, name: str) -> str:
    return f"ent_{slugify(context)}_{slugify(name)}"


def service_node_id(context: str, name: str) -> str:
    return f"svc_{slugify(context)}_{slugify(normalize_actor_ref(name))}"


def event_node_id(context: str, name: str) -> str:
    return f"evt_{slugify(context)}_{slugify(name)}"


def adr_node_id(context: str, ref: str) -> str:
    return f"adr_{slugify(context)}_{slugify(ref)}"


def build_tracks(
    tboxes: Sequence[BoundedContextTBox],
    alerts: Sequence[DriftAlert],
    nodes: dict[str, dict[str, object]],
) -> list[dict[str, object]]:
    """Build orthogonal/45-degree SVG tracks for ownership, relations, events, ADRs, and drift."""
    tracks: list[dict[str, object]] = []
    seen: set[tuple[str, str, str]] = set()
    for tb in tboxes:
        _add_tbox_tracks(tb, nodes, tracks, seen)
    for alert in alerts:
        src = _find_alert_source(alert, nodes)
        dst = _find_alert_target(alert, tboxes, nodes)
        if src and dst and src != dst:
            _append_track(tracks, seen, nodes, src, dst, f"DRIFT ({alert.rule_id})", "#e11d48", "8 4", True)
    return tracks


def _add_tbox_tracks(
    tb: BoundedContextTBox,
    nodes: dict[str, dict[str, object]],
    tracks: list[dict[str, object]],
    seen: set[tuple[str, str, str]],
) -> None:
    ctx = tb.context.strip().lower()
    for ent in tb.entities:
        eid = entity_node_id(ctx, ent.entity_id.name)
        if ent.sole_writer:
            _append_track(tracks, seen, nodes, service_node_id(ctx, ent.sole_writer), eid, "OWNS & MUTATES", "#0d9488")
        if ent.sole_reader and ent.sole_reader != ent.sole_writer:
            _append_track(tracks, seen, nodes, service_node_id(ctx, ent.sole_reader), eid, "SOLE READER", "#0d9488")
        for act in ent.actions:
            for ev in act.emits_events:
                _append_track(tracks, seen, nodes, eid, event_node_id(ctx, ev), "EMITS", "#d97706")
        for inv in ent.invariants:
            if inv.adr_ref:
                _append_track(tracks, seen, nodes, adr_node_id(ctx, inv.adr_ref), eid, "LOCKS", "#4f46e5", "5 4")
    for edge in tb.edges:
        src = _resolve_node_ref(edge.subject, ctx, nodes)
        dst = _resolve_node_ref(edge.target, ctx, nodes)
        if src and dst:
            _append_track(tracks, seen, nodes, src, dst, f"{edge.predicate} ({edge.cardinality})", "#2563eb")


def _append_track(
    tracks: list[dict[str, object]],
    seen: set[tuple[str, str, str]],
    nodes: dict[str, dict[str, object]],
    src: str, dst: str, verb: str, color: str, dash: str = "", drift: bool = False,
) -> None:
    key = (src, dst, verb)
    if src not in nodes or dst not in nodes or key in seen:
        return
    seen.add(key)
    n1, n2 = nodes[src], nodes[dst]
    d, lx, ly = _ortho_path(n1, n2, offset=(len(tracks) % 3 - 1) * 10)
    tr: dict[str, object] = {
        "id": f"tr_{len(tracks) + 1}", "from": src, "to": dst,
        "fromZ": n1["zone"], "toZ": n2["zone"], "d": d, "color": color,
        "w": 4.0 if not dash else 3.2, "verb": verb, "lx": lx, "ly": ly, "drift": drift,
    }
    if dash:
        tr["dash"] = dash
    if drift:
        tr["hotspot"] = {"x": lx, "y": ly, "focusNode": src}
    tracks.append(tr)


def _ortho_path(n1: dict[str, object], n2: dict[str, object], offset: int = 0) -> tuple[str, int, int]:
    x1, y1 = int(n1["x"]), int(n1["y"])
    x2, y2 = int(n2["x"]), int(n2["y"])
    if x1 == x2:
        return f"M {x1 + offset} {y1} L {x2 + offset} {y2}", x1 + offset, (y1 + y2) // 2
    mx = (x1 + x2) // 2 + offset
    return f"M {x1} {y1} L {mx} {y1} L {mx} {y2} L {x2} {y2}", mx, (y1 + y2) // 2


def _strip_event_prefix(raw: str) -> str:
    stripped = raw.strip()
    lowered = stripped.lower()
    if lowered.startswith("evt:"):
        return stripped[4:].strip()
    if lowered.startswith("event:"):
        return stripped[6:].strip()
    return stripped


def _resolve_node_ref(ref: str, default_ctx: str, nodes: dict[str, dict[str, object]]) -> str | None:
    if "::" in ref:
        ctx, name = [p.strip() for p in ref.split("::", 1)]
        ev_name = _strip_event_prefix(name)
        for cand in (entity_node_id(ctx, name), service_node_id(ctx, name), event_node_id(ctx, ev_name)):
            if cand in nodes:
                return cand
    ev_ref = _strip_event_prefix(ref)
    for cand in (entity_node_id(default_ctx, ref), service_node_id(default_ctx, ref), event_node_id(default_ctx, ev_ref)):
        if cand in nodes:
            return cand
    return None


def _find_alert_source(alert: DriftAlert, nodes: dict[str, dict[str, object]]) -> str | None:
    detail = alert.observed_detail.lower()
    for nid, node in nodes.items():
        if node["kind"] == "Service" and str(node["short"]).lower() in detail:
            return nid
    ctx = alert.context.strip().lower()
    return next((nid for nid, n in nodes.items() if n["zone"] == ctx and n["kind"] == "Service"), None)


def _find_alert_target(
    alert: DriftAlert, tboxes: Sequence[BoundedContextTBox], nodes: dict[str, dict[str, object]],
) -> str | None:
    text = f"{alert.observed_detail} {alert.normative_rule}".lower()
    for tb in tboxes:
        for ent in tb.entities:
            store = normalize_store_ref(ent.primary_store or "")
            if (store and store in text) or ent.entity_id.name.lower() in text:
                nid = entity_node_id(tb.context, ent.entity_id.name)
                if nid in nodes:
                    return nid
    return None
