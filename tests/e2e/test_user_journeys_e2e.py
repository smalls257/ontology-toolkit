"""End-to-end 6-journey tracer-bullet test suite using real CLI and MCP server."""

from __future__ import annotations

import json
import time
from pathlib import Path

import anyio
from mcp import Client

from ontology_toolkit.domain import Proposal, Provenance, RatificationProof
from ontology_toolkit.governance import diff_observed_vs_normative, sweep_expired_proposals
from ontology_toolkit.mcp import create_mcp_server
from ontology_toolkit.store import OntologyWorkspace
from ontology_toolkit.verify import compile_tla_spec, verify_flow_tlc
from conftest import (
    EstateFixture,
    bootstrap_and_ratify_estate,
    buggy_tidepay_flow,
    build_ratified_billing_tbox,
    build_ratified_checkout_tbox,
    guarded_tidepay_flow,
    parse_mcp_json,
    run_ont,
)


def test_journey_1_brownfield_bootstrap_offline(brownfield_estate: EstateFixture) -> None:
    """Journey 1: Offline brownfield scan, coverage, polysemy, ADR proposal, and drift quarantine."""
    ws_root = brownfield_estate.ws_root
    rc, init_out = run_ont(["init", "--root", str(ws_root), "--name", "commerce-estate", "--json"])
    assert rc == 0
    assert init_out["initialized"] is True

    scan_args = [
        "scan",
        *[str(p) for p in brownfield_estate.all_repo_paths],
        "--root",
        str(ws_root),
        "--declared-repo",
        "identity-api",
        "--declared-repo",
        "checkout-svc",
        "--declared-repo",
        "billing-api",
        "--declared-repo",
        "legacy-mailer",
        "--json",
    ]
    rc, scan_out = run_ont(scan_args)
    assert rc == 0
    assert scan_out["coverage"]["state"] == "partial"  # type: ignore[index]
    assert scan_out["coverage"]["unindexed_repos"] == ["legacy-mailer"]  # type: ignore[index]

    collisions = scan_out["polysemy_collisions"]
    account_collisions = [c for c in collisions if c["raw_term"] == "Account"]  # type: ignore[union-attr]
    assert account_collisions
    assert {"identity", "billing"}.issubset(set(account_collisions[0]["contexts"]))  # type: ignore[index]

    ws = OntologyWorkspace(ws_root)
    proposals = ws.load_proposals().value
    assert any("ADR-014" in str(p.payload.get("adr_title", "")) for p in proposals)

    rc, boot_out = run_ont(["bootstrap-tbox", "--root", str(ws_root), "--json"])
    assert rc == 0
    assert len(boot_out["tboxes"]) == 3  # type: ignore[arg-type]

    assert ws.save_tbox(build_ratified_billing_tbox()).is_ok
    rc, diff_out = run_ont([*scan_args[:-1], "--diff-normative", "--json"])
    assert rc == 0

    sql_alerts = [
        a
        for a in diff_out["drift_alerts"]  # type: ignore[union-attr]
        if a["kind"] == "boundary_sql_violation" and "checkout-svc" in a["observed_detail"]  # type: ignore[index]
    ]
    assert sql_alerts
    alert_id = str(sql_alerts[0]["alert_id"])  # type: ignore[index]

    rc, triage_out = run_ont(
        ["triage", "--root", str(ws_root), "--quarantine", alert_id, "--ticket", "BILL-892", "--json"]
    )
    assert rc == 0
    assert triage_out["quarantined_alert_id"] == alert_id

    persisted_alerts = ws.load_drift_alerts().value
    quarantined = [a for a in persisted_alerts if a.alert_id == alert_id]
    assert quarantined and quarantined[0].quarantined is True and quarantined[0].ticket_ref == "BILL-892"


def test_journey_2_daily_feature_coding_ide_and_cli(brownfield_estate: EstateFixture) -> None:
    """Journey 2: IDE MCP slice + blast radius + CLI validate-contract loop."""
    ws = bootstrap_and_ratify_estate(brownfield_estate)
    sql_alerts = [a for a in ws.load_drift_alerts().value if a.kind == "boundary_sql_violation"]
    assert sql_alerts
    rc, _ = run_ont(
        [
            "triage",
            "--root",
            str(brownfield_estate.ws_root),
            "--quarantine",
            sql_alerts[0].alert_id,
            "--ticket",
            "BILL-892",
            "--json",
        ]
    )
    assert rc == 0

    server = create_mcp_server(brownfield_estate.ws_root, mode="implementation")

    async def _run_mcp() -> None:
        async with Client(server) as client:
            sliced = parse_mcp_json(
                await client.call_tool("get_domain_slice", {"terms": ["Invoice"], "token_budget": 1200})
            )
            assert sliced["ok"] is True
            assert sliced["estimated_tokens"] <= 1200  # type: ignore[operator]
            assert "legacy-mailer" in sliced["coverage_status"]["unindexed_repos"]  # type: ignore[index]
            warnings = sliced["active_drift_warnings"]
            assert any(w["ticket_ref"] == "BILL-892" and w["quarantined"] is True for w in warnings)  # type: ignore[index]

            blast = parse_mcp_json(
                await client.call_tool(
                    "check_blast_radius",
                    {"entity_id": "Billing::Invoice", "proposed_change": "void_unpaid"},
                )
            )
            assert blast["ok"] is True
            impacts = blast["direct_1hop_impacts"]
            assert any(
                imp.get("subject") == "svc:checkout-svc" and imp.get("severity") == "critical_hidden_coupling"
                for imp in impacts  # type: ignore[union-attr]
            )

    anyio.run(_run_mcp)

    draft_file = brownfield_estate.ws_root / "cancel_req.ts"
    draft_file.write_text(
        (
            "export async function cancelOrder(db: any, customerOrgId: string) {\n"
            '  await db.query("UPDATE billing.invoices SET status = \'void\' WHERE org = $1", [customerOrgId]);\n'
            "}\n"
        ),
        encoding="utf-8",
    )
    rc, bad_report = run_ont(
        [
            "validate-contract",
            str(draft_file),
            "--context",
            "checkout",
            "--root",
            str(brownfield_estate.ws_root),
            "--json",
        ]
    )
    assert rc == 1
    assert bad_report["passed"] is False
    rule_ids = {v["rule_id"] for v in bad_report["violations"]}  # type: ignore[index]
    assert rule_ids == {"ONT-CONTRACT-SQL-001", "ONT-CONTRACT-ALIAS-001"}

    draft_file.write_text(
        (
            "export async function cancelOrder(billingClient: any, tenant_id: string) {\n"
            "  return billingClient.voidInvoice({ tenant_id });\n"
            "}\n"
        ),
        encoding="utf-8",
    )
    rc, good_report = run_ont(
        [
            "validate-contract",
            str(draft_file),
            "--context",
            "checkout",
            "--root",
            str(brownfield_estate.ws_root),
            "--json",
        ]
    )
    assert rc == 0
    assert good_report["passed"] is True


def test_journey_3_vela_elicitation_and_bfs_race_counterexample(brownfield_estate: EstateFixture) -> None:
    """Journey 3: Elicitation staging/ratification and BFS race detection + guard fix."""
    ws = bootstrap_and_ratify_estate(brownfield_estate)
    assert ws.save_tbox(build_ratified_checkout_tbox(flows=(buggy_tidepay_flow(),))).is_ok
    server = create_mcp_server(brownfield_estate.ws_root, mode="elicitation")

    async def _run_mcp() -> None:
        async with Client(server) as client:
            staged = parse_mcp_json(
                await client.call_tool(
                    "stage_proposal",
                    {
                        "proposal_id": "prop-hold-assumption",
                        "context": "checkout",
                        "proposal_kind": "invariant",
                        "target_name": "Checkout::Order",
                        "payload": {"rule": "unratified assumption: hold expires in 10m"},
                        "status": "assumption",
                    },
                )
            )
            assert staged["ok"] is True
            assert staged["status"] == "assumption"

            sliced = parse_mcp_json(await client.call_tool("get_domain_slice", {"terms": ["Invoice", "OrderHold"]}))
            assert "unratified assumption" not in json.dumps(sliced)

            ratified = parse_mcp_json(
                await client.call_tool(
                    "ratify_proposal",
                    {
                        "proposal_id": "prop-hold-assumption",
                        "policy": "vela:grill",
                        "actor": "@architect",
                        "evidence_uri": "docs/adr/015-hold-expiry.md",
                    },
                )
            )
            assert ratified["ok"] is True
            assert ratified["status"] == "ratified"

            t0 = time.perf_counter()
            fail_verdict = parse_mcp_json(
                await client.call_tool("verify_flow", {"flow_id": "tidepay_checkout", "engine": "bfs"})
            )
            elapsed_ms = (time.perf_counter() - t0) * 1000.0
            assert elapsed_ms < 500.0
            assert fail_verdict["ok"] is True
            assert fail_verdict["passed"] is False
            trace = fail_verdict["counterexample"]
            assert trace
            final_snap = trace[-1]["state_snapshot"]  # type: ignore[index]
            assert final_snap["Checkout::Order"] == "canceled"
            assert final_snap["Billing::Invoice"] == "paid"

            assert ws.save_tbox(build_ratified_checkout_tbox(flows=(guarded_tidepay_flow(),))).is_ok
            pass_verdict = parse_mcp_json(
                await client.call_tool("verify_flow", {"flow_id": "tidepay_checkout", "engine": "bfs"})
            )
            assert pass_verdict["ok"] is True
            assert pass_verdict["passed"] is True

    anyio.run(_run_mcp)


def test_journey_4_software_factory_frozen_spec_and_tlc_trace_gate(brownfield_estate: EstateFixture) -> None:
    """Journey 4: Frozen-spec MCP profile, TLC vacuity mutant gate, and validate-traces AST gate."""
    ws = bootstrap_and_ratify_estate(brownfield_estate)
    flow = guarded_tidepay_flow()
    assert ws.save_tbox(build_ratified_checkout_tbox(flows=(flow,))).is_ok

    server = create_mcp_server(brownfield_estate.ws_root, mode="implementation")

    async def _check_tools() -> None:
        async with Client(server) as client:
            listed = await client.list_tools()
            tool_names = {t.name for t in listed.tools}
            assert {"stage_proposal", "ratify_proposal", "quarantine_drift"}.isdisjoint(tool_names)

    anyio.run(_check_tools)

    tla_text, cfg_text, mutant_text = compile_tla_spec(flow)
    assert "Safety ==" in tla_text and mutant_text != tla_text and "INVARIANT Safety" in cfg_text

    def _killing_runner(tla_path: Path, _cfg: Path, _wd: Path) -> tuple[int, str]:
        if tla_path.read_text(encoding="utf-8") == mutant_text:
            return 1, "Error: Invariant Safety is violated."
        return 0, "4 states generated, 3 distinct states\n<Step_0>: 1\n"

    def _vacuous_runner(_tla: Path, _cfg: Path, _wd: Path) -> tuple[int, str]:
        return 0, "1 states generated, 1 distinct states\n"

    tlc_pass = verify_flow_tlc(flow, runner=_killing_runner)
    assert tlc_pass.is_ok and tlc_pass.value.passed is True and tlc_pass.value.vacuity_mutant_killed is True

    tlc_vacuous = verify_flow_tlc(flow, runner=_vacuous_runner)
    assert tlc_vacuous.is_ok and tlc_vacuous.value.passed is False
    assert tlc_vacuous.value.violated_invariant == "vacuous_spec_mutant_survived"

    bad_writer = brownfield_estate.checkout_repo / "src/jobs/bad_writer.ts"
    bad_writer.write_text('db.query("UPDATE billing.invoices SET status = \'paid\'");\n', encoding="utf-8")
    scan_args = [
        "scan",
        *[str(p) for p in brownfield_estate.all_repo_paths],
        "--root",
        str(brownfield_estate.ws_root),
        "--json",
    ]
    rc, _ = run_ont(scan_args)
    assert rc == 0

    trace_file = brownfield_estate.ws_root / "clean_trace.jsonl"
    trace_events = [
        {
            "index": 0,
            "timestamp": "2026-12-29T10:00:00Z",
            "actor": "billing-api",
            "operation": "issue_invoice",
            "entity_states": {"Billing::Invoice": "issued"},
            "correlation_id": "req-100",
            "code_location": "src/domain/invoice.ts:10",
        },
        {
            "index": 1,
            "timestamp": "2026-12-29T10:00:01Z",
            "actor": "checkout-svc",
            "operation": "confirm_order",
            "entity_states": {"Checkout::Order": "paid"},
            "correlation_id": "req-100",
            "code_location": "src/models/order.ts:20",
        },
        {
            "index": 2,
            "timestamp": "2026-12-29T10:00:02Z",
            "actor": "billing-api",
            "operation": "charge_card",
            "entity_states": {"Billing::Invoice": "paid"},
            "correlation_id": "req-100",
            "code_location": "src/domain/invoice.ts:24",
        },
    ]
    trace_file.write_text("\n".join(json.dumps(e) for e in trace_events) + "\n", encoding="utf-8")

    rc, fail_trace = run_ont(
        [
            "validate-traces",
            str(trace_file),
            "--flow",
            "tidepay_checkout",
            "--root",
            str(brownfield_estate.ws_root),
            "--json",
        ]
    )
    assert rc == 1
    assert fail_trace["passed"] is False
    assert fail_trace["uninstrumented_writes"]

    bad_writer.unlink()
    rc, _ = run_ont(scan_args)
    assert rc == 0
    rc, pass_trace = run_ont(
        [
            "validate-traces",
            str(trace_file),
            "--flow",
            "tidepay_checkout",
            "--root",
            str(brownfield_estate.ws_root),
            "--json",
        ]
    )
    assert rc == 0
    assert pass_trace["passed"] is True


def test_journey_5_nightly_drift_and_proposal_ttl_hygiene(brownfield_estate: EstateFixture) -> None:
    """Journey 5: Nightly OpenAPI alias drift check without TBox mutation + proposal TTL sweep."""
    ws = bootstrap_and_ratify_estate(brownfield_estate)
    tboxes = ws.load_all_tboxes().value
    observed = ws.load_observed_facts().value
    alerts = diff_observed_vs_normative(tboxes, observed)

    alias_alerts = [a for a in alerts if a.kind == "glossary_alias_drift" and "account_id" in a.observed_detail]
    assert alias_alerts

    billing_tbox = [t for t in ws.load_all_tboxes().value if t.context == "billing"][0]
    invoice = [e for e in billing_tbox.entities if e.entity_id.name == "Invoice"][0]
    assert invoice.invariants[0].id == "ADR-014"

    prov = Provenance(source_kind="adr", source_uri="docs/brainstorm.md")
    stale = Proposal(
        proposal_id="prop-stale-22d",
        status="assumption",
        context="billing",
        proposal_kind="entity",
        target_name="TempVoucher",
        payload={"note": "brainstorm"},
        ttl_days=21,
        provenance=prov,
    )
    ratified = Proposal(
        proposal_id="prop-ratified-keep",
        status="ratified",
        context="billing",
        proposal_kind="invariant",
        target_name="Billing::Invoice",
        payload={"rule": "immutable total_cents"},
        ttl_days=21,
        ratification=RatificationProof(
            policy="ADR-014",
            actor="@architect",
            evidence_uri="docs/adr/014-immutable-invoices.md",
            ratified_at="2026-12-01T00:00:00Z",
        ),
        provenance=prov,
    )
    active, expired = sweep_expired_proposals(
        (stale, ratified),
        elapsed_days_by_id={"prop-stale-22d": 22, "prop-ratified-keep": 45},
    )
    assert [p.proposal_id for p in expired] == ["prop-stale-22d"]
    assert [p.proposal_id for p in active] == ["prop-ratified-keep"]


def test_journey_6_prod_incident_trace_replay_pinpoints_root_cause(brownfield_estate: EstateFixture) -> None:
    """Journey 6: Production incident JSONL replay pinpoints exact event index and code_location."""
    ws = bootstrap_and_ratify_estate(brownfield_estate)
    assert ws.save_tbox(build_ratified_checkout_tbox(flows=(guarded_tidepay_flow(),))).is_ok

    events = [
        {
            "index": 0,
            "timestamp": "2026-12-29T12:00:00Z",
            "actor": "billing-api",
            "operation": "issue_invoice",
            "entity_states": {"Billing::Invoice": "issued"},
            "correlation_id": "req-99b1",
            "code_location": "services/billing-api/src/domain/invoice.ts:10",
        },
        {
            "index": 1,
            "timestamp": "2026-12-29T12:00:01Z",
            "actor": "billing-api",
            "operation": "charge_card",
            "entity_states": {"Billing::Invoice": "paid"},
            "correlation_id": "req-99b1",
            "code_location": "services/billing-api/src/consumers/payment_auth.ts:95",
        },
        {
            "index": 2,
            "timestamp": "2026-12-29T12:00:02Z",
            "actor": "checkout-svc",
            "operation": "confirm_order",
            "entity_states": {"Checkout::Order": "paid"},
            "correlation_id": "req-99b1",
            "code_location": "services/checkout-svc/src/orders/confirm.ts:44",
        },
        {
            "index": 3,
            "timestamp": "2026-12-29T12:00:03Z",
            "actor": "billing-api",
            "operation": "charge_card",
            "entity_states": {"Billing::Invoice": "paid"},
            "correlation_id": "req-99b1",
            "code_location": "services/billing-api/src/consumers/payment_auth.ts:118",
        },
    ]
    trace_path = brownfield_estate.ws_root / "incident-req-99b1.jsonl"
    trace_path.write_text("\n".join(json.dumps(ev) for ev in events) + "\n", encoding="utf-8")

    rc, verdict = run_ont(
        [
            "validate-traces",
            str(trace_path),
            "--flow",
            "tidepay_checkout",
            "--root",
            str(brownfield_estate.ws_root),
            "--json",
        ]
    )
    assert rc == 1
    assert verdict["passed"] is False
    assert verdict["rejected_at_index"] == 3
    assert verdict["code_location"] == "services/billing-api/src/consumers/payment_auth.ts:118"
    assert "duplicate non-idempotent" in str(verdict["reason"])
