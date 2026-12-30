"""Workspace-to-Atlas JSON payload compiler for the 1D Hybrid Blueprint UI."""

from __future__ import annotations

from collections import Counter
from collections.abc import Sequence

from ontology_toolkit.domain import (
    BoundedContextTBox,
    CoverageStatus,
    DriftAlert,
    ObservedFact,
    PolysemyCollision,
    Result,
)
from ontology_toolkit.domain.result import Ok
from ontology_toolkit.governance.polysemy import detect_polysemy_collisions
from ontology_toolkit.store.workspace import OntologyWorkspace
from ontology_toolkit.ui.layout import compute_schematic_layout
from ontology_toolkit.ui.layout_tracks import entity_node_id


def compile_atlas_payload(workspace: OntologyWorkspace) -> Result[dict[str, object]]:
    """Compile .ontology/ workspace artifacts into a self-contained 1D Atlas payload."""
    tbox_res = workspace.load_all_tboxes()
    if not tbox_res.is_ok:
        return tbox_res  # type: ignore[return-value]
    facts_res = workspace.load_observed_facts()
    if not facts_res.is_ok:
        return facts_res  # type: ignore[return-value]
    drift_res = workspace.load_drift_alerts()
    if not drift_res.is_ok:
        return drift_res  # type: ignore[return-value]

    cov_res = workspace.load_coverage()
    if cov_res.is_ok:
        coverage = cov_res.value
    elif cov_res.code == "not_found":
        coverage = CoverageStatus(state="partial", indexed_repos=(), note="no scan run yet")
    else:
        return cov_res  # type: ignore[return-value]

    tboxes = tbox_res.value
    observed = facts_res.value
    alerts = drift_res.value
    polysemy = detect_polysemy_collisions(observed, tboxes)
    schematic = compute_schematic_layout(tboxes, observed, alerts)
    nodes: dict[str, dict[str, object]] = schematic["nodes"]  # type: ignore[assignment]
    zones: list[dict[str, object]] = schematic["zones"]  # type: ignore[assignment]

    return Ok({
        **schematic,
        "drift_items": _compile_drift_items(alerts, nodes),
        "coverage_rows": _compile_coverage_rows(zones, tboxes, observed, alerts, coverage),
        "polysemy_collisions": _compile_polysemy(polysemy),
        "coverage": {
            "state": coverage.state,
            "indexedRepos": list(coverage.indexed_repos),
            "unindexedRepos": list(coverage.unindexed_repos),
            "note": coverage.note,
        },
    })


def _compile_drift_items(
    alerts: Sequence[DriftAlert],
    nodes: dict[str, dict[str, object]],
) -> list[dict[str, object]]:
    items: list[dict[str, object]] = []
    for alert in alerts:
        focus = _pick_focus_node(alert, nodes)
        items.append({
            "id": alert.alert_id,
            "severity": alert.severity.capitalize(),
            "kind": alert.kind,
            "title": f"{alert.rule_id} in {alert.context}",
            "normative": alert.normative_rule,
            "observed": alert.observed_detail,
            "consequence": alert.remediation,
            "focusNode": focus,
            "quarantined": alert.quarantined,
        })
    return items


def _pick_focus_node(alert: DriftAlert, nodes: dict[str, dict[str, object]]) -> str:
    ctx = alert.context.strip().lower()
    detail = alert.observed_detail.lower()
    for nid, node in nodes.items():
        if node["kind"] == "Service" and str(node["short"]).lower() in detail:
            return nid
    for nid, node in nodes.items():
        if node["zone"] == ctx:
            return nid
    return next(iter(nodes), "")


def _compile_coverage_rows(
    zones: list[dict[str, object]],
    tboxes: Sequence[BoundedContextTBox],
    observed: Sequence[ObservedFact],
    alerts: Sequence[DriftAlert],
    coverage: CoverageStatus,
) -> list[dict[str, object]]:
    fact_counts = Counter(f.context.strip().lower() for f in observed if f.context.strip())
    tbox_map = {tb.context.strip().lower(): tb for tb in tboxes if tb.context.strip()}
    rows: list[dict[str, object]] = []
    for zone in zones:
        ctx = str(zone["id"])
        tb = tbox_map.get(ctx)
        adrs = sorted({i.adr_ref for e in tb.entities for i in e.invariants if i.adr_ref}) if tb else []
        ctx_alerts = [a for a in alerts if a.context.strip().lower() == ctx]
        rows.append({
            "context": ctx,
            "displayName": zone["displayName"],
            "owner": zone["owner"],
            "factCount": fact_counts.get(ctx, 0),
            "adrRefs": adrs,
            "driftStatus": f"{len(ctx_alerts)} alert(s)" if ctx_alerts else "Clean",
            "hasDrift": bool(ctx_alerts),
            "coverageState": coverage.state,
            "coverageNote": coverage.note or f"{len(coverage.indexed_repos)} indexed",
        })
    return rows


def _compile_polysemy(collisions: Sequence[PolysemyCollision]) -> list[dict[str, object]]:
    return [
        {
            "rawTerm": col.raw_term,
            "contexts": list(col.contexts),
            "candidates": [
                {
                    "canonical": cand.canonical,
                    "context": cand.context,
                    "name": cand.name,
                    "nodeId": entity_node_id(cand.context, cand.name),
                }
                for cand in col.candidates
            ],
            "recommendation": col.recommendation,
        }
        for col in collisions
    ]
