"""Tests for SHA256-pinned TLC v1.7.4 verifier, MCP integration configs, and gate_runner."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from integrations.gate_runner import (
    GateOutcome,
    run_formal_flow_gate,
    run_static_contract_gate,
    run_trace_conformance_gate,
)
from ontology_toolkit.domain import (
    ActionContract,
    BoundedContextTBox,
    EntitySpec,
    FlowSpec,
    FlowStep,
    ObservedFact,
    Provenance,
    ScopedEntityId,
    StateTransition,
)
from ontology_toolkit.store import OntologyWorkspace
from scripts.fetch_tlc_jar import TLC_SHA256, ensure_tlc_jar, main as fetch_tlc_main, verify_jar_sha256

REPO_ROOT = Path(__file__).resolve().parent.parent.parent


@pytest.fixture()
def integration_workspace(tmp_path: Path) -> Path:
    """Create a real .ontology/ workspace with Billing & Orders TBoxes and safe/unsafe flows."""
    ws = OntologyWorkspace(tmp_path)
    assert ws.init_workspace("integration-ws").is_ok
    invoice_id = ScopedEntityId(context="billing", name="Invoice", display_context="Billing")
    order_id = ScopedEntityId(context="orders", name="Order", display_context="Orders")

    safe_flow = FlowSpec(
        flow_id="invoice-pay-safe",
        title="Safe Invoice Payment",
        initial_states={"Billing::Invoice": "pending"},
        terminal_states={"Billing::Invoice": ("paid",)},
        invariants=("Billing::Invoice != 'corrupted'",),
        steps=(
            FlowStep(
                step_id="pay",
                kind="set_state",
                actor="billing-api",
                entity_id=invoice_id,
                from_state="pending",
                to_state="paid",
            ),
        ),
    )
    unsafe_flow = FlowSpec(
        flow_id="invoice-pay-unsafe",
        title="Unsafe Invoice Payment",
        initial_states={"Billing::Invoice": "pending"},
        terminal_states={"Billing::Invoice": ("paid",)},
        invariants=("Billing::Invoice != 'corrupted'",),
        steps=(
            FlowStep(
                step_id="corrupt",
                kind="set_state",
                actor="billing-api",
                entity_id=invoice_id,
                from_state="pending",
                to_state="corrupted",
            ),
        ),
    )

    billing_tbox = BoundedContextTBox(
        context="billing",
        display_name="Billing",
        owner="billing-team",
        entities=(
            EntitySpec(
                entity_id=invoice_id,
                owner="billing-team",
                scoped_aliases=("Account",),
                primary_store="postgres://invoices",
                sole_writer="billing-api",
                sole_reader="billing-api",
                states=("pending", "paid"),
                transitions=(StateTransition(from_state="pending", to_state="paid", trigger="pay_invoice"),),
                actions=(ActionContract(name="pay_invoice", entity_id=invoice_id, allowed_callers=("billing-api",)),),
                implemented_by=("billing-api",),
            ),
        ),
        flows=(safe_flow, unsafe_flow),
    )
    orders_tbox = BoundedContextTBox(
        context="orders",
        display_name="Orders",
        owner="orders-team",
        entities=(
            EntitySpec(
                entity_id=order_id,
                owner="orders-team",
                scoped_aliases=("Account",),
                primary_store="postgres://orders",
                sole_writer="orders-api",
                sole_reader="orders-api",
            ),
        ),
    )
    assert ws.save_tbox(billing_tbox).is_ok
    assert ws.save_tbox(orders_tbox).is_ok
    assert ws.save_observed_facts(
        [
            ObservedFact(
                fact_id="obs-1",
                kind="symbol",
                context="billing",
                subject="Invoice",
                predicate="defines",
                target="Billing::Invoice",
                provenance=Provenance(source_kind="code_ast", source_uri="billing/api.py"),
            )
        ]
    ).is_ok
    return tmp_path


def test_tlc_jar_pin_and_tamper_rejection(tmp_path: Path) -> None:
    pinned_jar = REPO_ROOT / ".tools" / "tla2tools.jar"
    assert pinned_jar.is_file(), f"Missing pinned TLC jar at {pinned_jar}"
    assert verify_jar_sha256(pinned_jar, TLC_SHA256) is True
    assert ensure_tlc_jar(pinned_jar, verify_only=True) == pinned_jar
    assert fetch_tlc_main(["--verify-only"]) == 0

    tampered = tmp_path / "tla2tools.jar"
    tampered.write_bytes(b"corrupted-jar-bytes")
    assert verify_jar_sha256(tampered) is False
    with pytest.raises(RuntimeError, match="Checksum mismatch"):
        ensure_tlc_jar(tampered, verify_only=False)
    assert not tampered.exists()

    missing = tmp_path / "missing.jar"
    assert fetch_tlc_main(["--dest", str(missing), "--verify-only"]) == 1


def test_mcp_integration_configs_use_expected_modes() -> None:
    vela_cfg = json.loads((REPO_ROOT / "integrations" / "vela" / "mcp.json").read_text(encoding="utf-8"))
    vela_args = vela_cfg["mcpServers"]["ontology"]["args"]
    assert vela_cfg["mcpServers"]["ontology"]["command"] == "ontology-mcp"
    assert "--mode" in vela_args
    assert vela_args[vela_args.index("--mode") + 1] == "elicitation"

    sf_cfg = json.loads((REPO_ROOT / "integrations" / "software_factory" / "mcp.json").read_text(encoding="utf-8"))
    sf_args = sf_cfg["mcpServers"]["ontology"]["args"]
    assert sf_cfg["mcpServers"]["ontology"]["command"] == "ontology-mcp"
    assert "--mode" in sf_args
    assert sf_args[sf_args.index("--mode") + 1] == "implementation"


def test_gate_runner_contract_flow_and_trace_outcomes(tmp_path: Path, integration_workspace: Path) -> None:
    clean_file = tmp_path / "clean.py"
    clean_file.write_text("def list_orders():\n    return []\n", encoding="utf-8")
    ok_contract = run_static_contract_gate(integration_workspace, "orders", [clean_file])
    assert isinstance(ok_contract, GateOutcome)
    assert ok_contract.passed is True
    assert ok_contract.exit_code == 0
    assert ok_contract.payload["passed"] is True

    bad_file = tmp_path / "violation.py"
    bad_file.write_text("def get_org(customerOrgId):\n    return customerOrgId\n", encoding="utf-8")
    bad_contract = run_static_contract_gate(integration_workspace, "orders", [bad_file])
    assert bad_contract.passed is False
    assert bad_contract.exit_code == 1
    assert bad_contract.payload["passed"] is False

    ok_flow = run_formal_flow_gate(integration_workspace, "invoice-pay-safe", engine="bfs")
    assert ok_flow.passed is True
    assert ok_flow.exit_code == 0

    bad_flow = run_formal_flow_gate(integration_workspace, "invoice-pay-unsafe", engine="bfs")
    assert bad_flow.passed is False
    assert bad_flow.exit_code == 1
    assert len(bad_flow.payload["counterexample"]) >= 1  # type: ignore[arg-type]

    valid_trace = tmp_path / "valid.jsonl"
    valid_trace.write_text(
        json.dumps(
            {
                "index": 0,
                "timestamp": "2026-12-29T00:00:00Z",
                "actor": "billing-api",
                "operation": "pay_invoice",
                "entity_states": {"Billing::Invoice": "paid"},
                "code_location": "billing/api.py:12",
            }
        )
        + "\n",
        encoding="utf-8",
    )
    ok_trace = run_trace_conformance_gate(integration_workspace, "invoice-pay-safe", [valid_trace])
    assert ok_trace.passed is True
    assert ok_trace.exit_code == 0

    bad_trace = tmp_path / "bad.jsonl"
    bad_trace.write_text(
        json.dumps(
            {
                "index": 0,
                "timestamp": "2026-12-29T00:00:00Z",
                "actor": "rogue-worker",
                "operation": "pay_invoice",
                "entity_states": {"Billing::Invoice": "paid"},
                "code_location": "rogue/worker.py:7",
            }
        )
        + "\n",
        encoding="utf-8",
    )
    fail_trace = run_trace_conformance_gate(integration_workspace, "invoice-pay-safe", [bad_trace])
    assert fail_trace.passed is False
    assert fail_trace.exit_code == 1
