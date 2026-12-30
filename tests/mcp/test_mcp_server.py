"""In-memory MCP server tests using mcp.Client and anyio."""

from __future__ import annotations

import json
from pathlib import Path

import anyio
import pytest
from mcp import Client

from ontology_toolkit.domain import (
    ActionContract,
    BoundedContextTBox,
    CoverageStatus,
    DriftAlert,
    EntitySpec,
    FlowSpec,
    FlowStep,
    InvariantSpec,
    ObservedFact,
    Provenance,
    RelationEdge,
    ScopedEntityId,
    StateTransition,
    TraceEvent,
)
from ontology_toolkit.mcp import create_mcp_server, main
from ontology_toolkit.store import OntologyWorkspace

_IMPLEMENTATION_TOOLS = {
    "get_domain_slice",
    "check_blast_radius",
    "get_action_contract",
    "validate_design_contract",
    "verify_flow",
    "validate_traces",
}
_ELICITATION_ONLY_TOOLS = {
    "stage_proposal",
    "ratify_proposal",
    "quarantine_drift",
    "detect_polysemy",
    "extract_unstructured",
}


def _seed_workspace(root: Path) -> OntologyWorkspace:
    ws = OntologyWorkspace(root)
    assert ws.init_workspace("mcp-test").is_ok
    prov = Provenance(source_kind="code_ast", source_uri="src/billing/invoice.py", line_number=10)
    invoice_id = ScopedEntityId(context="billing", name="Invoice")
    ledger_id = ScopedEntityId(context="billing", name="LedgerEntry")
    tenant_id = ScopedEntityId(context="iam", name="Tenant")

    billing_tbox = BoundedContextTBox(
        context="billing",
        display_name="Billing",
        owner="billing-team",
        entities=(
            EntitySpec(
                entity_id=invoice_id,
                owner="billing-team",
                primary_store="billing_invoices",
                sole_writer="billing-api",
                sole_reader="billing-api",
                states=("draft", "issued", "paid"),
                transitions=(StateTransition(from_state="draft", to_state="issued", trigger="issue_invoice"),),
                invariants=(InvariantSpec(id="INV-001", rule="Issued invoice must have positive total"),),
                actions=(
                    ActionContract(
                        name="issue_invoice",
                        entity_id=invoice_id,
                        preconditions=("invoice.status == 'draft'",),
                        postconditions=("invoice.status == 'issued'",),
                        allowed_callers=("billing-api",),
                        forbidden_callers=("reporting-worker",),
                        idempotent=True,
                        emits_events=("invoice.issued",),
                    ),
                ),
                implemented_by=("billing-api",),
                summary="Canonical billing invoice.",
            ),
            EntitySpec(entity_id=ledger_id, owner="billing-team", summary="Immutable ledger entry."),
        ),
        edges=(
            RelationEdge(
                subject="Billing::Invoice",
                predicate="records",
                target="Billing::LedgerEntry",
                context="billing",
            ),
        ),
        flows=(
            FlowSpec(
                flow_id="invoice_issuance",
                title="Invoice Issuance",
                initial_states={"Billing::Invoice": "draft"},
                terminal_states={"Billing::Invoice": ("issued",)},
                steps=(
                    FlowStep(
                        step_id="step-1",
                        kind="set_state",
                        actor="billing-api",
                        entity_id=invoice_id,
                        from_state="draft",
                        to_state="issued",
                    ),
                ),
                status="ratified",
            ),
        ),
    )
    iam_tbox = BoundedContextTBox(
        context="iam",
        display_name="IAM",
        owner="iam-team",
        entities=(EntitySpec(entity_id=tenant_id, owner="iam-team", summary="Canonical tenant."),),
    )
    assert ws.save_tbox(billing_tbox).is_ok
    assert ws.save_tbox(iam_tbox).is_ok
    assert ws.save_coverage(CoverageStatus(state="complete", indexed_repos=("billing", "iam"))).is_ok
    assert ws.save_observed_facts(
        (
            ObservedFact(
                fact_id="obs-1",
                kind="symbol",
                context="billing",
                subject="svc:billing-api",
                predicate="DEFINES_CLASS",
                target="Account",
                provenance=prov,
            ),
            ObservedFact(
                fact_id="obs-2",
                kind="symbol",
                context="crm",
                subject="svc:crm-api",
                predicate="DEFINES_CLASS",
                target="Account",
                provenance=prov,
            ),
        )
    ).is_ok
    assert ws.save_drift_alerts(
        (
            DriftAlert(
                alert_id="drift-1",
                kind="boundary_sql_violation",
                severity="critical",
                rule_id="ONT-DRIFT-SQL-001",
                context="reporting",
                normative_rule="Billing::Invoice sole_reader is billing-api",
                observed_detail="reporting-worker performed table_read on billing_invoices",
                remediation="Use billing-api contract",
                provenance=prov,
            ),
        )
    ).is_ok
    return ws


def _parse_tool_json(call_result: object) -> dict[str, object]:
    content = getattr(call_result, "content", ())
    assert content, f"Expected non-empty content in {call_result!r}"
    return json.loads(content[0].text)


def test_implementation_mode_exposes_only_frozen_read_tools(tmp_path: Path) -> None:
    _seed_workspace(tmp_path)
    server = create_mcp_server(tmp_path, mode="implementation")

    async def _run() -> None:
        async with Client(server) as client:
            listed = await client.list_tools()
            names = {tool.name for tool in listed.tools}
            assert names == _IMPLEMENTATION_TOOLS
            assert names.isdisjoint(_ELICITATION_ONLY_TOOLS)

    anyio.run(_run)


def test_elicitation_mode_full_workflow(tmp_path: Path) -> None:
    ws = _seed_workspace(tmp_path)
    bad_file = tmp_path / "src_reporting.py"
    bad_file.write_text("SELECT * FROM billing_invoices;\n", encoding="utf-8")
    clean_file = tmp_path / "src_clean.py"
    clean_file.write_text("tenant_id = 't-1'\n", encoding="utf-8")

    server = create_mcp_server(tmp_path, mode="elicitation")

    async def _run() -> None:
        async with Client(server) as client:
            listed = await client.list_tools()
            names = {tool.name for tool in listed.tools}
            assert names == (_IMPLEMENTATION_TOOLS | _ELICITATION_ONLY_TOOLS)

            staged = _parse_tool_json(
                await client.call_tool(
                    "stage_proposal",
                    {
                        "proposal_id": "prop-1",
                        "context": "billing",
                        "proposal_kind": "invariant",
                        "target_name": "Invoice",
                        "payload": {"id": "INV-002", "rule": "Invoice total > 0"},
                    },
                )
            )
            assert staged["ok"] is True
            assert staged["status"] == "assumption"

            ratified = _parse_tool_json(
                await client.call_tool(
                    "ratify_proposal",
                    {
                        "proposal_id": "prop-1",
                        "policy": "ADR-001",
                        "actor": "architect",
                        "evidence_uri": "docs/adr/001.md",
                    },
                )
            )
            assert ratified["ok"] is True
            assert ratified["status"] == "ratified"

            sliced = _parse_tool_json(
                await client.call_tool("get_domain_slice", {"terms": ["Invoice"], "bounded_contexts": ["billing"]})
            )
            assert sliced["ok"] is True
            assert any(e["entity_id"] == "Billing::Invoice" for e in sliced["entities"])  # type: ignore[index]

            blast = _parse_tool_json(
                await client.call_tool(
                    "check_blast_radius",
                    {"entity_id": "Billing::Invoice", "proposed_change": "Add currency column"},
                )
            )
            assert blast["ok"] is True
            assert blast["entity_id"] == "Billing::Invoice"

            action = _parse_tool_json(
                await client.call_tool(
                    "get_action_contract",
                    {"entity_id": "Billing::Invoice", "action_name": "issue_invoice"},
                )
            )
            assert action["ok"] is True
            assert action["idempotent"] is True

            flow_res = _parse_tool_json(await client.call_tool("verify_flow", {"flow_id": "invoice_issuance"}))
            assert flow_res["ok"] is True
            assert flow_res["passed"] is True

            trace_res = _parse_tool_json(
                await client.call_tool(
                    "validate_traces",
                    {
                        "flow_id": "invoice_issuance",
                        "trace_events": [
                            {
                                "index": 0,
                                "timestamp": "2026-12-29T10:00:00Z",
                                "actor": "billing-api",
                                "operation": "issue_invoice",
                                "entity_states": {"Billing::Invoice": "issued"},
                            }
                        ],
                    },
                )
            )
            assert trace_res["ok"] is True
            assert trace_res["passed"] is True

            bad_contract = _parse_tool_json(
                await client.call_tool(
                    "validate_design_contract",
                    {"bounded_context": "reporting", "changed_files": ["src_reporting.py"]},
                )
            )
            assert bad_contract["ok"] is True
            assert bad_contract["passed"] is False
            assert len(bad_contract["violations"]) == 1  # type: ignore[arg-type]

            clean_contract = _parse_tool_json(
                await client.call_tool(
                    "validate_design_contract",
                    {"bounded_context": "reporting", "changed_files": ["src_clean.py"]},
                )
            )
            assert clean_contract["ok"] is True
            assert clean_contract["passed"] is True

            missing_contract = _parse_tool_json(
                await client.call_tool(
                    "validate_design_contract",
                    {"bounded_context": "reporting", "changed_files": ["does_not_exist.py"]},
                )
            )
            assert missing_contract["ok"] is False
            assert missing_contract["code"] == "file_read_error"

            quarantined = _parse_tool_json(
                await client.call_tool("quarantine_drift", {"alert_id": "drift-1", "ticket_ref": "JIRA-42"})
            )
            assert quarantined["ok"] is True
            assert quarantined["quarantined"] is True

            polysemy = _parse_tool_json(await client.call_tool("detect_polysemy", {}))
            assert polysemy["ok"] is True
            assert polysemy["collision_count"] == 1

    anyio.run(_run)
    proposals_res = ws.load_proposals()
    assert proposals_res.is_ok
    assert proposals_res.value[0].status == "ratified"
    alerts_res = ws.load_drift_alerts()
    assert alerts_res.is_ok
    assert alerts_res.value[0].quarantined is True
    assert alerts_res.value[0].ticket_ref == "JIRA-42"


def test_main_print_tools(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    _seed_workspace(tmp_path)
    rc_impl = main(["--root", str(tmp_path), "--mode", "implementation", "--print-tools"])
    assert rc_impl == 0
    impl_out = set(capsys.readouterr().out.strip().splitlines())
    assert impl_out == _IMPLEMENTATION_TOOLS

    rc_elicit = main(["--root", str(tmp_path), "--mode", "elicitation", "--print-tools"])
    assert rc_elicit == 0
    elicit_out = set(capsys.readouterr().out.strip().splitlines())
    assert elicit_out == (_IMPLEMENTATION_TOOLS | _ELICITATION_ONLY_TOOLS)


def test_validate_contract_handles_file_named_ok_and_binary_files(tmp_path: Path) -> None:
    _seed_workspace(tmp_path)
    (tmp_path / "ok").write_text("SELECT * FROM billing_invoices;\n", encoding="utf-8")
    (tmp_path / "binary.bin").write_bytes(b"\xff\xfe\x00\x80")
    server = create_mcp_server(tmp_path, mode="implementation")

    async def _run() -> None:
        async with Client(server) as client:
            ok_named = _parse_tool_json(
                await client.call_tool(
                    "validate_design_contract",
                    {"bounded_context": "reporting", "changed_files": ["ok"]},
                )
            )
            assert ok_named["ok"] is True
            assert ok_named["passed"] is False
            assert len(ok_named["violations"]) == 1  # type: ignore[arg-type]

            binary_res = _parse_tool_json(
                await client.call_tool(
                    "validate_design_contract",
                    {"bounded_context": "reporting", "changed_files": ["binary.bin"]},
                )
            )
            assert binary_res["ok"] is False
            assert binary_res["code"] == "file_read_error"

    anyio.run(_run)


def test_ratify_proposal_materializes_new_entity_into_domain_slice(tmp_path: Path) -> None:
    _seed_workspace(tmp_path)
    server = create_mcp_server(tmp_path, mode="elicitation")

    async def _run() -> None:
        async with Client(server) as client:
            staged = _parse_tool_json(
                await client.call_tool(
                    "stage_proposal",
                    {
                        "proposal_id": "prop-credit-note",
                        "context": "billing",
                        "proposal_kind": "entity",
                        "target_name": "CreditNote",
                        "payload": {
                            "owner": "billing-team",
                            "primary_store": "billing_credit_notes",
                            "summary": "Refund credit note.",
                        },
                    },
                )
            )
            assert staged["ok"] is True

            ratified = _parse_tool_json(
                await client.call_tool(
                    "ratify_proposal",
                    {
                        "proposal_id": "prop-credit-note",
                        "policy": "ADR-010",
                        "actor": "architect",
                        "evidence_uri": "docs/adr/010.md",
                        "apply_to_tbox": True,
                    },
                )
            )
            assert ratified["ok"] is True
            assert ratified["materialized"] is True

            sliced = _parse_tool_json(
                await client.call_tool("get_domain_slice", {"terms": ["CreditNote"], "bounded_contexts": ["billing"]})
            )
            assert sliced["ok"] is True
            assert any(e["entity_id"] == "Billing::CreditNote" for e in sliced["entities"])  # type: ignore[index]

    anyio.run(_run)


def test_verify_flow_runs_real_tlc_over_mcp(tmp_path: Path) -> None:
    _seed_workspace(tmp_path)
    server = create_mcp_server(tmp_path, mode="implementation")

    async def _run() -> None:
        async with Client(server) as client:
            res = _parse_tool_json(
                await client.call_tool("verify_flow", {"flow_id": "invoice_issuance", "engine": "tlc"})
            )
            assert res["ok"] is True
            assert res["engine"] == "tlc"
            assert res["passed"] is True
            assert res["vacuity_mutant_killed"] is True
            assert res["tool_version"] == "tlc-2.19"

    anyio.run(_run)


def test_validate_traces_replays_saved_regressions(tmp_path: Path) -> None:
    ws = _seed_workspace(tmp_path)
    assert ws.save_regression_trace(
        "invoice_happy",
        (
            TraceEvent(
                index=0,
                timestamp="2026-12-29T00:00:00Z",
                actor="billing-api",
                operation="issue_invoice",
                entity_states={"Billing::Invoice": "issued"},
            ),
        ),
    ).is_ok
    server = create_mcp_server(tmp_path, mode="implementation")

    async def _run() -> None:
        async with Client(server) as client:
            passed = _parse_tool_json(
                await client.call_tool(
                    "validate_traces",
                    {"flow_id": "invoice_issuance", "include_saved_regressions": True},
                )
            )
            assert passed["ok"] is True
            assert passed["passed"] is True
            assert passed["events_checked"] == 1

            assert ws.save_regression_trace(
                "invoice_bad",
                (
                    TraceEvent(
                        index=0,
                        timestamp="2026-12-29T00:01:00Z",
                        actor="reporting-worker",
                        operation="issue_invoice",
                        entity_states={"Billing::Invoice": "issued"},
                    ),
                ),
            ).is_ok
            failed = _parse_tool_json(
                await client.call_tool(
                    "validate_traces",
                    {"flow_id": "invoice_issuance", "include_saved_regressions": True},
                )
            )
            assert failed["ok"] is True
            assert failed["passed"] is False
            assert "forbidden caller" in str(failed["reason"])

    anyio.run(_run)


def test_extract_unstructured_returns_llm_not_configured(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("ONTOLOGY_LLM_BASE_URL", raising=False)
    monkeypatch.delenv("ONTOLOGY_LLM_MODEL", raising=False)
    _seed_workspace(tmp_path)
    server = create_mcp_server(tmp_path, mode="elicitation")

    async def _run() -> None:
        async with Client(server) as client:
            res = _parse_tool_json(
                await client.call_tool(
                    "extract_unstructured",
                    {"source_uri": "docs/notes.md", "text": "Billing::Invoice must have positive total."},
                )
            )
            assert res["ok"] is False
            assert res["code"] == "llm_not_configured"

    anyio.run(_run)


def test_stage_proposal_rejects_ratified_and_failed_materialization_rolls_back(tmp_path: Path) -> None:
    ws = _seed_workspace(tmp_path)
    server = create_mcp_server(tmp_path, mode="elicitation")

    async def _run() -> None:
        async with Client(server) as client:
            for bad_status in ("ratified", "superseded"):
                bad_stage = _parse_tool_json(
                    await client.call_tool(
                        "stage_proposal",
                        {
                            "proposal_id": f"prop-{bad_status}",
                            "context": "billing",
                            "proposal_kind": "entity",
                            "target_name": "Ghost",
                            "payload": {"owner": "billing-team"},
                            "status": bad_status,
                        },
                    )
                )
                assert bad_stage["ok"] is False
                assert bad_stage["code"] == "invalid_status"

            staged = _parse_tool_json(
                await client.call_tool(
                    "stage_proposal",
                    {
                        "proposal_id": "prop-bad-mat",
                        "context": "billing",
                        "proposal_kind": "invariant",
                        "target_name": "NonExistentEntity",
                        "payload": {"id": "INV-BAD", "rule": "total > 0"},
                        "status": "assumption",
                    },
                )
            )
            assert staged["ok"] is True

            failed_ratify = _parse_tool_json(
                await client.call_tool(
                    "ratify_proposal",
                    {
                        "proposal_id": "prop-bad-mat",
                        "policy": "ADR-999",
                        "actor": "architect",
                        "evidence_uri": "docs/adr/999.md",
                        "apply_to_tbox": True,
                    },
                )
            )
            assert failed_ratify["ok"] is False

    anyio.run(_run)
    loaded = ws.load_proposals()
    assert loaded.is_ok
    prop = next(p for p in loaded.value if p.proposal_id == "prop-bad-mat")
    assert prop.status == "assumption"
    assert prop.ratification is None


def test_validate_traces_rejects_boolean_index_and_missing_timestamp(tmp_path: Path) -> None:
    _seed_workspace(tmp_path)
    server = create_mcp_server(tmp_path, mode="implementation")

    async def _run() -> None:
        async with Client(server) as client:
            bool_res = _parse_tool_json(
                await client.call_tool(
                    "validate_traces",
                    {
                        "flow_id": "invoice_issuance",
                        "trace_events": [
                            {
                                "index": True,
                                "timestamp": "2026-12-29T10:00:00Z",
                                "actor": "billing-api",
                                "operation": "issue_invoice",
                            }
                        ],
                    },
                )
            )
            assert bool_res["ok"] is False
            assert bool_res["code"] == "invalid_trace_event"

            no_ts_res = _parse_tool_json(
                await client.call_tool(
                    "validate_traces",
                    {
                        "flow_id": "invoice_issuance",
                        "trace_events": [
                            {
                                "index": 0,
                                "actor": "billing-api",
                                "operation": "issue_invoice",
                            }
                        ],
                    },
                )
            )
            assert no_ts_res["ok"] is False
            assert no_ts_res["code"] == "invalid_trace_event"

    anyio.run(_run)


def test_mcp_input_validation_and_corrupt_yaml_surface(tmp_path: Path) -> None:
    _seed_workspace(tmp_path)
    server = create_mcp_server(tmp_path, mode="elicitation")

    async def _run_validation() -> None:
        async with Client(server) as client:
            for bad_args in (
                {
                    "proposal_id": "",
                    "context": "billing",
                    "proposal_kind": "entity",
                    "target_name": "Invoice",
                    "payload": {},
                },
                {
                    "proposal_id": "prop-x",
                    "context": "billing",
                    "proposal_kind": "entity",
                    "target_name": "   ",
                    "payload": {},
                },
                {
                    "proposal_id": "prop-x",
                    "context": "../../evil",
                    "proposal_kind": "entity",
                    "target_name": "Invoice",
                    "payload": {},
                },
            ):
                res = _parse_tool_json(await client.call_tool("stage_proposal", bad_args))
                assert res["ok"] is False
                assert res["code"] == "invalid_proposal"

            bad_budget = _parse_tool_json(
                await client.call_tool("get_domain_slice", {"terms": ["Invoice"], "token_budget": -100})
            )
            assert bad_budget["ok"] is False
            assert bad_budget["code"] == "invalid_token_budget"

            bad_depth = _parse_tool_json(
                await client.call_tool("get_domain_slice", {"terms": ["Invoice"], "max_depth": -5})
            )
            assert bad_depth["ok"] is False
            assert bad_depth["code"] == "invalid_max_depth"

            bad_blast = _parse_tool_json(
                await client.call_tool(
                    "check_blast_radius",
                    {"entity_id": "Billing::Invoice", "proposed_change": "x", "token_budget": 10},
                )
            )
            assert bad_blast["ok"] is False
            assert bad_blast["code"] == "invalid_token_budget"

    anyio.run(_run_validation)

    (tmp_path / ".ontology" / "tbox" / "billing.yaml").write_text(":::\n\t[unclosed", encoding="utf-8")

    async def _run_corrupt_yaml() -> None:
        async with Client(server) as client:
            s_res = _parse_tool_json(await client.call_tool("get_domain_slice", {"terms": ["Invoice"]}))
            assert s_res["ok"] is False
            assert s_res["code"] == "yaml_read_error"

            b_res = _parse_tool_json(
                await client.call_tool(
                    "check_blast_radius", {"entity_id": "Billing::Invoice", "proposed_change": "x"}
                )
            )
            assert b_res["ok"] is False
            assert b_res["code"] == "yaml_read_error"

            a_res = _parse_tool_json(
                await client.call_tool(
                    "get_action_contract", {"entity_id": "Billing::Invoice", "action_name": "issue_invoice"}
                )
            )
            assert a_res["ok"] is False
            assert a_res["code"] == "yaml_read_error"

    anyio.run(_run_corrupt_yaml)
