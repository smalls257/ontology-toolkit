"""CLI tests for slice, blast, validate-contract, verify, and validate-traces."""

from __future__ import annotations

import json
from pathlib import Path

from typer.testing import CliRunner

from ontology_toolkit.cli.main import app

runner = CliRunner()


def test_slice_and_blast_json(seeded_workspace: Path) -> None:
    slice_res = runner.invoke(
        app,
        ["slice", "--root", str(seeded_workspace), "-t", "Invoice", "-c", "billing", "--json"],
    )
    assert slice_res.exit_code == 0, slice_res.output
    slice_json = json.loads(slice_res.stdout)
    assert any(e["entity_id"] == "Billing::Invoice" for e in slice_json["entities"])

    blast_res = runner.invoke(
        app,
        ["blast", "Billing::Invoice", "--root", str(seeded_workspace), "--change", "add field", "--json"],
    )
    assert blast_res.exit_code == 0, blast_res.output
    blast_json = json.loads(blast_res.stdout)
    assert blast_json["entity_id"] == "Billing::Invoice"
    assert len(blast_json["direct_1hop_impacts"]) >= 1

    bad_blast = runner.invoke(app, ["blast", "Invoice", "--root", str(seeded_workspace)])
    assert bad_blast.exit_code == 1

    missing_blast = runner.invoke(app, ["blast", "Billing::Missing", "--root", str(seeded_workspace)])
    assert missing_blast.exit_code == 1


def test_validate_contract_pass_and_fail(tmp_path: Path, seeded_workspace: Path) -> None:
    clean_file = tmp_path / "clean.py"
    clean_file.write_text("def list_orders():\n    return []\n", encoding="utf-8")
    ok_res = runner.invoke(
        app,
        ["validate-contract", str(clean_file), "--context", "orders", "--root", str(seeded_workspace), "--json"],
    )
    assert ok_res.exit_code == 0, ok_res.output
    assert json.loads(ok_res.stdout)["passed"] is True

    bad_file = tmp_path / "violation.py"
    bad_file.write_text("def get_org(customerOrgId):\n    return customerOrgId\n", encoding="utf-8")
    fail_res = runner.invoke(
        app,
        ["validate-contract", str(bad_file), "--context", "orders", "--root", str(seeded_workspace), "--json"],
    )
    assert fail_res.exit_code == 1
    assert json.loads(fail_res.stdout)["passed"] is False


def test_verify_safe_and_counterexample(seeded_workspace: Path) -> None:
    safe_res = runner.invoke(
        app,
        ["verify", "--flow", "invoice-pay-safe", "--engine", "bfs", "--root", str(seeded_workspace), "--json"],
    )
    assert safe_res.exit_code == 0, safe_res.output
    assert json.loads(safe_res.stdout)["passed"] is True

    unsafe_res = runner.invoke(
        app,
        ["verify", "--flow", "invoice-pay-unsafe", "--engine", "bfs", "--root", str(seeded_workspace), "--json"],
    )
    assert unsafe_res.exit_code == 1
    unsafe_json = json.loads(unsafe_res.stdout)
    assert unsafe_json["passed"] is False
    assert len(unsafe_json["counterexample"]) >= 1

    missing_res = runner.invoke(
        app,
        ["verify", "--flow", "no-such-flow", "--root", str(seeded_workspace)],
    )
    assert missing_res.exit_code == 1


def test_validate_traces_pass_and_reject(tmp_path: Path, seeded_workspace: Path) -> None:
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
    ok_res = runner.invoke(
        app,
        ["validate-traces", str(valid_trace), "--flow", "invoice-pay-safe", "--root", str(seeded_workspace), "--json"],
    )
    assert ok_res.exit_code == 0, ok_res.output
    assert json.loads(ok_res.stdout)["passed"] is True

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
    fail_res = runner.invoke(
        app,
        ["validate-traces", str(bad_trace), "--flow", "invoice-pay-safe", "--root", str(seeded_workspace), "--json"],
    )
    assert fail_res.exit_code == 1
    assert json.loads(fail_res.stdout)["passed"] is False


def test_verify_tlc_real_engine(seeded_workspace: Path) -> None:
    safe_res = runner.invoke(
        app,
        ["verify", "--flow", "invoice-pay-safe", "--engine", "tlc", "--root", str(seeded_workspace), "--json"],
    )
    assert safe_res.exit_code == 0, safe_res.output
    safe_json = json.loads(safe_res.stdout)
    assert safe_json["passed"] is True
    assert safe_json["engine"] == "tlc"
    assert safe_json["vacuity_mutant_killed"] is True

    unsafe_res = runner.invoke(
        app,
        ["verify", "--flow", "invoice-pay-unsafe", "--engine", "tlc", "--root", str(seeded_workspace), "--json"],
    )
    assert unsafe_res.exit_code == 1
    unsafe_json = json.loads(unsafe_res.stdout)
    assert unsafe_json["passed"] is False
    assert unsafe_json["engine"] == "tlc"
    assert len(unsafe_json["counterexample"]) >= 1


def test_validate_traces_save_regression_and_all(tmp_path: Path, seeded_workspace: Path) -> None:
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
    save_res = runner.invoke(
        app,
        [
            "validate-traces",
            str(valid_trace),
            "--flow",
            "invoice-pay-safe",
            "--save-regression",
            "happy-pay",
            "--root",
            str(seeded_workspace),
            "--json",
        ],
    )
    assert save_res.exit_code == 0, save_res.output
    assert (seeded_workspace / ".ontology" / "traces" / "happy-pay.jsonl").is_file()

    all_res = runner.invoke(
        app,
        ["validate-traces", "--flow", "invoice-pay-safe", "--all", "--root", str(seeded_workspace), "--json"],
    )
    assert all_res.exit_code == 0, all_res.output
    assert json.loads(all_res.stdout)["passed"] is True

    missing_args = runner.invoke(
        app,
        ["validate-traces", "--flow", "invoice-pay-safe", "--root", str(seeded_workspace)],
    )
    assert missing_args.exit_code == 1
