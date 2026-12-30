"""Deterministic pinned spatial layout engine for the 1D Hybrid Blueprint Atlas."""

from __future__ import annotations

from collections.abc import Sequence

from ontology_toolkit.domain import (
    BoundedContextTBox,
    DriftAlert,
    EntitySpec,
    ObservedFact,
    normalize_actor_ref,
)
from ontology_toolkit.ui.layout_chips import (
    add_event_and_adr_nodes,
    build_chip_xrays,
    build_flow_plays,
    collect_events_and_adrs,
)
from ontology_toolkit.ui.layout_tracks import (
    build_tracks,
    entity_node_id,
    service_node_id,
)

_PALETTE = (
    ("#0284c7", "rgba(2, 132, 199, 0.045)"),
    ("#7c3aed", "rgba(124, 58, 237, 0.045)"),
    ("#0d9488", "rgba(13, 148, 136, 0.055)"),
    ("#d97706", "rgba(217, 119, 6, 0.05)"),
    ("#059669", "rgba(5, 150, 105, 0.05)"),
    ("#db2777", "rgba(219, 39, 119, 0.045)"),
)


def compute_schematic_layout(
    tboxes: Sequence[BoundedContextTBox],
    observed: Sequence[ObservedFact],
    alerts: Sequence[DriftAlert],
) -> dict[str, object]:
    """Compile deterministic zones, nodes, tracks, chip_xrays, and flow_plays."""
    tbox_map = {tb.context.strip().lower(): tb for tb in tboxes if tb.context.strip()}
    contexts = _collect_contexts(tbox_map, observed, alerts)
    max_svcs = max((len(_collect_context_services(c, tbox_map.get(c), observed)) for c in contexts), default=0)
    max_entities = max((len(tbox_map[c].entities) for c in contexts if c in tbox_map), default=0)
    max_bottom = max(
        (max(len(ev), len(adrs)) for c in contexts for ev, adrs in [collect_events_and_adrs(c, tbox_map.get(c), observed)]),
        default=0,
    )
    entity_start_y = 145 + max_svcs * 64 + 40
    bottom_start_y = entity_start_y + max_entities * 84 + 40
    zone_h = bottom_start_y + max_bottom * 58 + 40

    zones = _build_zones(contexts, tbox_map, zone_h)
    zone_x = {z["id"]: int(z["x"]) + int(z["w"]) // 2 for z in zones}
    nodes = _build_nodes(contexts, tbox_map, observed, alerts, zone_x, entity_start_y, bottom_start_y)
    tracks = build_tracks(tboxes, alerts, nodes)
    chip_xrays = build_chip_xrays(tboxes, alerts)
    flow_plays = build_flow_plays(tboxes, nodes, tracks)

    return {
        "viewBox": {"width": max(1160, len(zones) * 290 + 40), "height": max(610, zone_h + 54)},
        "zones": zones,
        "nodes": nodes,
        "tracks": tracks,
        "chip_xrays": chip_xrays,
        "flow_plays": flow_plays,
    }


def _collect_contexts(
    tbox_map: dict[str, BoundedContextTBox],
    observed: Sequence[ObservedFact],
    alerts: Sequence[DriftAlert],
) -> list[str]:
    names = set(tbox_map.keys())
    names.update(f.context.strip().lower() for f in observed if f.context.strip())
    names.update(a.context.strip().lower() for a in alerts if a.context.strip())
    return sorted(names)


def _build_zones(
    contexts: list[str],
    tbox_map: dict[str, BoundedContextTBox],
    zone_h: int,
) -> list[dict[str, object]]:
    zones: list[dict[str, object]] = []
    for idx, ctx in enumerate(contexts):
        tb = tbox_map.get(ctx)
        accent, fill = _PALETTE[idx % len(_PALETTE)]
        display = tb.display_name if tb and tb.display_name else ctx.capitalize()
        owner = tb.owner if tb and tb.owner else f"@{ctx}-team"
        zones.append({
            "id": ctx, "num": f"ZONE {idx + 1}", "name": display.upper(),
            "displayName": display, "owner": owner, "x": 28 + idx * 290,
            "y": 26, "w": 266, "h": zone_h, "accent": accent, "fill": fill,
        })
    return zones


def _build_nodes(
    contexts: list[str],
    tbox_map: dict[str, BoundedContextTBox],
    observed: Sequence[ObservedFact],
    alerts: Sequence[DriftAlert],
    zone_x: dict[str, int],
    entity_start_y: int,
    bottom_start_y: int,
) -> dict[str, dict[str, object]]:
    nodes: dict[str, dict[str, object]] = {}
    for ctx in contexts:
        tb = tbox_map.get(ctx)
        cx = zone_x[ctx]
        display = tb.display_name if tb and tb.display_name else ctx.capitalize()
        owner = tb.owner if tb and tb.owner else f"@{ctx}-team"
        _add_service_nodes(ctx, display, owner, tb, observed, alerts, cx, nodes)
        _add_entity_nodes(ctx, display, tb, cx, entity_start_y, nodes)
        add_event_and_adr_nodes(ctx, display, owner, tb, observed, cx, bottom_start_y, nodes)
    return nodes


def _collect_context_services(
    ctx: str,
    tb: BoundedContextTBox | None,
    observed: Sequence[ObservedFact],
) -> list[str]:
    svcs: set[str] = set()
    if tb:
        for ent in tb.entities:
            for actor in (ent.sole_writer, ent.sole_reader):
                if actor:
                    svcs.add(normalize_actor_ref(actor))
    for fact in observed:
        if fact.context.strip().lower() == ctx and fact.subject.strip().startswith("svc:"):
            svcs.add(normalize_actor_ref(fact.subject))
    return sorted(s for s in svcs if s)


def _add_service_nodes(
    ctx: str, display: str, owner: str, tb: BoundedContextTBox | None,
    observed: Sequence[ObservedFact], alerts: Sequence[DriftAlert],
    cx: int, nodes: dict[str, dict[str, object]],
) -> None:
    for idx, svc in enumerate(_collect_context_services(ctx, tb, observed)):
        nid = service_node_id(ctx, svc)
        svc_lower = svc.lower()
        has_drift = any(svc_lower in a.observed_detail.lower() for a in alerts)
        nodes[nid] = {
            "id": nid, "label": f"svc:{svc}", "short": svc, "sub": "Service",
            "kind": "Service", "zone": ctx, "zoneLabel": display, "owner": owner,
            "x": cx, "y": 145 + idx * 64, "drift": has_drift,
            "authority": "Code AST (1.0)", "repoPath": "", "aliases": [],
            "disambiguation": f"Service operating in {display}.",
            "summary": f"Service {svc} in {display} bounded context.",
            "states": [], "invariants": [], "actions": [],
        }


def _build_entity_record(
    nid: str, ctx: str, display: str, tb: BoundedContextTBox, ent: EntitySpec, cx: int, y_pos: int,
) -> dict[str, object]:
    disambig = ent.summary or f"Canonical entity in {display}."
    if ent.disjoint_from:
        disambig = f"Disjoint from {', '.join(d.canonical for d in ent.disjoint_from)}."
    sub = f"{len(ent.states)} states" if ent.states else (ent.primary_store or "Entity")
    repo_path = ent.implemented_by[0] if ent.implemented_by else (ent.primary_store or "")
    actions = [
        {
            "verb": a.name,
            "caller": ", ".join(a.allowed_callers) or "internal",
            "post": "; ".join(a.postconditions) or "updates state",
        }
        for a in ent.actions
    ]
    return {
        "id": nid, "label": ent.entity_id.canonical, "short": ent.entity_id.name,
        "sub": sub, "kind": "DomainEntity", "zone": ctx, "zoneLabel": display,
        "owner": ent.owner or tb.owner, "x": cx, "y": y_pos,
        "authority": "Ratified TBox (1.0)", "repoPath": repo_path,
        "aliases": list(ent.scoped_aliases), "disambiguation": disambig,
        "summary": ent.summary or f"{ent.entity_id.canonical} domain entity.",
        "states": list(ent.states),
        "invariants": [{"text": i.rule, "ref": i.adr_ref or i.id} for i in ent.invariants],
        "actions": actions,
    }


def _add_entity_nodes(
    ctx: str, display: str, tb: BoundedContextTBox | None,
    cx: int, entity_start_y: int, nodes: dict[str, dict[str, object]],
) -> None:
    if not tb:
        return
    for idx, ent in enumerate(tb.entities):
        nid = entity_node_id(ctx, ent.entity_id.name)
        nodes[nid] = _build_entity_record(nid, ctx, display, tb, ent, cx, entity_start_y + idx * 84)

