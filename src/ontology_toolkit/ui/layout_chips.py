"""L3 IC-chip X-ray and flow-stepper payload builders."""

from __future__ import annotations

from collections.abc import Sequence

from ontology_toolkit.domain import (
    BoundedContextTBox,
    DriftAlert,
    EntitySpec,
    FlowSpec,
    ObservedFact,
    normalize_store_ref,
)
from ontology_toolkit.ui.layout_tracks import (
    adr_node_id,
    entity_node_id,
    event_node_id,
    service_node_id,
    slugify,
)

_STATE_COLORS = ("#64748b", "#0284c7", "#0d9488", "#d97706", "#7c3aed", "#059669")


def build_chip_xrays(
    tboxes: Sequence[BoundedContextTBox],
    alerts: Sequence[DriftAlert],
) -> dict[str, dict[str, object]]:
    """Build L3 IC-chip X-ray payloads for every entity across all TBoxes."""
    chips: dict[str, dict[str, object]] = {}
    for tb in tboxes:
        ctx = tb.context.strip().lower()
        for ent in tb.entities:
            nid = entity_node_id(ctx, ent.entity_id.name)
            chips[nid] = _compile_single_chip(nid, tb, ent, alerts)
    return chips


def _layout_chip_states(states: tuple[str, ...]) -> list[dict[str, object]]:
    count = len(states)
    if count == 0:
        return []
    cols = min(count, 4)
    rows = (count + cols - 1) // cols
    result: list[dict[str, object]] = []
    for idx, state in enumerate(states):
        col, row = idx % cols, idx // cols
        x = 565 if cols == 1 else int(395 + col * (340 / (cols - 1)))
        y = 300 if rows == 1 else int(245 + row * (120 / (rows - 1)))
        result.append({"id": state, "x": x, "y": y, "c": _STATE_COLORS[idx % len(_STATE_COLORS)]})
    return result


def _collect_chip_in_ports(ent: EntitySpec) -> list[dict[str, str]]:
    ports: list[dict[str, str]] = []
    for act in ent.actions[:4]:
        guards = act.preconditions or act.allowed_callers
        ports.append({"name": f"{act.name}()", "guard": ", ".join(guards) or "unrestricted"})
    return ports


def _collect_chip_out_ports(ent: EntitySpec, alerts: Sequence[DriftAlert]) -> list[dict[str, object]]:
    out_ports: list[dict[str, object]] = []
    for act in ent.actions:
        for ev in act.emits_events:
            out_ports.append({"name": f"evt:{ev}", "desc": f"Emitted by {act.name}", "ok": True})
    store = normalize_store_ref(ent.primary_store or "")
    ent_name = ent.entity_id.name.lower()
    for alert in alerts:
        text = f"{alert.observed_detail} {alert.normative_rule}".lower()
        if (store and store in text) or ent_name in text:
            out_ports.append({
                "name": f"{alert.alert_id}: {alert.rule_id}",
                "desc": alert.observed_detail[:52],
                "ok": False,
            })
    return out_ports[:4]


def _compile_single_chip(
    nid: str, tb: BoundedContextTBox, ent: EntitySpec, alerts: Sequence[DriftAlert],
) -> dict[str, object]:
    locks = [f"{i.adr_ref}: {i.rule}" if i.adr_ref else i.rule for i in ent.invariants[:2]]
    transitions = [{"f": t.from_state, "t": t.to_state, "label": t.trigger} for t in ent.transitions]
    return {
        "nodeId": nid,
        "zone": f"{tb.display_name.upper()} CONTEXT",
        "table": ent.primary_store or "in-memory",
        "locks": locks,
        "inPorts": _collect_chip_in_ports(ent),
        "states": _layout_chip_states(ent.states),
        "transitions": transitions,
        "ban": ent.invariants[0].rule if ent.invariants else "No explicit invariant lock declared.",
        "outPorts": _collect_chip_out_ports(ent, alerts),
    }


def build_flow_plays(
    tboxes: Sequence[BoundedContextTBox],
    nodes: dict[str, dict[str, object]],
    tracks: list[dict[str, object]],
) -> dict[str, dict[str, object]]:
    """Build interactive step-by-step flow plays for every FlowSpec."""
    plays: dict[str, dict[str, object]] = {}
    for tb in tboxes:
        for flow in tb.flows:
            key = f"flow_{slugify(tb.context)}_{slugify(flow.flow_id)}"
            plays[key] = _compile_flow_play(flow, tb.context, nodes, tracks)
    return plays


def _compile_flow_play(
    flow: FlowSpec, ctx: str, nodes: dict[str, dict[str, object]], tracks: list[dict[str, object]],
) -> dict[str, object]:
    steps: list[dict[str, object]] = []
    fallback_id = next(iter(nodes), "")
    for idx, step in enumerate(flow.steps):
        target_id = _pick_step_node(step, ctx, nodes, fallback_id)
        hit_tracks = [t["id"] for t in tracks if t["from"] == target_id or t["to"] == target_id]
        node_obj = nodes.get(target_id, {"x": 150, "y": 325})
        steps.append({
            "title": f"Hop {idx + 1}: {step.kind} ({step.actor})",
            "desc": f"{step.actor} -> {step.target or step.event_name or target_id} [{step.delivery}]",
            "node": target_id,
            "tracks": hit_tracks[:4],
            "puck": {"x": node_obj["x"], "y": node_obj["y"]},
        })
    return {"badge": flow.title or flow.flow_id, "steps": steps}


def _pick_step_node(step: object, ctx: str, nodes: dict[str, dict[str, object]], fallback_id: str) -> str:
    if getattr(step, "entity_id", None) is not None:
        cand = entity_node_id(step.entity_id.context, step.entity_id.name)
        if cand in nodes:
            return cand
    svc_cand = service_node_id(ctx, getattr(step, "actor", ""))
    if svc_cand in nodes:
        return svc_cand
    ev_name = getattr(step, "event_name", None)
    if ev_name and event_node_id(ctx, ev_name) in nodes:
        return event_node_id(ctx, ev_name)
    return fallback_id


def add_event_and_adr_nodes(
    ctx: str, display: str, owner: str, tb: BoundedContextTBox | None,
    observed: Sequence[ObservedFact], cx: int, bottom_y: int,
    nodes: dict[str, dict[str, object]],
) -> None:
    events, adrs = collect_events_and_adrs(ctx, tb, observed)
    for idx, ev in enumerate(events):
        nid = event_node_id(ctx, ev)
        nodes[nid] = {
            "id": nid, "label": f"evt:{ev}", "short": ev, "sub": "Domain Event",
            "kind": "DomainEvent", "zone": ctx, "zoneLabel": display, "owner": owner,
            "x": cx - (60 if adrs else 0), "y": bottom_y + idx * 54,
            "authority": "Event Schema (1.0)", "repoPath": "", "aliases": [],
            "disambiguation": f"Asynchronous domain event in {display}.",
            "summary": f"Domain event {ev} emitted within {display}.",
            "states": [], "invariants": [], "actions": [],
        }
    for idx, adr in enumerate(adrs):
        nid = adr_node_id(ctx, adr)
        nodes[nid] = {
            "id": nid, "label": adr, "short": adr, "sub": "Ratified ADR",
            "kind": "ADR", "zone": ctx, "zoneLabel": display, "owner": owner,
            "x": cx + (72 if events else 0), "y": bottom_y + idx * 54,
            "authority": "Ratified ADR (0.95)", "repoPath": "", "aliases": [],
            "disambiguation": f"Architectural guardrail for {display}.",
            "summary": f"Ratified decision record {adr} governing {display}.",
            "states": ["ratified"], "invariants": [], "actions": [],
        }


def collect_events_and_adrs(
    ctx: str, tb: BoundedContextTBox | None, observed: Sequence[ObservedFact],
) -> tuple[list[str], list[str]]:
    events: set[str] = set()
    adrs: set[str] = set()
    if tb:
        for ent in tb.entities:
            events.update(ev for act in ent.actions for ev in act.emits_events)
            adrs.update(inv.adr_ref for inv in ent.invariants if inv.adr_ref)
    for fact in observed:
        if fact.context.strip().lower() == ctx and fact.kind == "event_schema" and fact.target.strip():
            events.add(fact.target.strip().split("::")[-1])
    return sorted(events), sorted(adrs)
