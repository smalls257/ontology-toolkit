"""CLI tests for init, scan, bootstrap-tbox, and triage commands."""

from __future__ import annotations

import json
import subprocess
from pathlib import Path

from typer.testing import CliRunner

from dataclasses import replace
from ontology_toolkit.cli.main import app
from ontology_toolkit.domain import FlowSpec, InvariantSpec, Proposal, Provenance, RatificationProof, RelationEdge
from ontology_toolkit.store import OntologyWorkspace

runner = CliRunner()


def test_init_creates_workspace_and_emits_json(tmp_path: Path) -> None:
    res = runner.invoke(app, ["init", "--root", str(tmp_path), "--name", "demo", "--json"])
    assert res.exit_code == 0, res.output
    payload = json.loads(res.stdout)
    assert payload["initialized"] is True
    assert payload["workspace_name"] == "demo"
    assert (tmp_path / ".ontology" / "config.yaml").is_file()


def test_scan_diff_normative_and_bootstrap_tbox(tmp_path: Path, seeded_workspace: Path) -> None:
    repo_a = tmp_path / "billing-svc"
    repo_b = tmp_path / "orders-svc"
    repo_a.mkdir()
    repo_b.mkdir()
    (repo_a / "models.py").write_text("class Invoice:\n    pass\n", encoding="utf-8")
    (repo_a / "models.proto").write_text("message Account {\n  string id = 1;\n}\n", encoding="utf-8")
    (repo_b / "models.proto").write_text("message Account {\n  string id = 1;\n}\n", encoding="utf-8")
    (repo_b / "rogue.py").write_text(
        'def steal(db):\n    db.execute("UPDATE invoices SET status = \'paid\'")\n',
        encoding="utf-8",
    )

    scan_res = runner.invoke(
        app,
        ["scan", str(repo_a), str(repo_b), "--root", str(seeded_workspace), "--diff-normative", "--json"],
    )
    assert scan_res.exit_code == 0, scan_res.output
    scan_json = json.loads(scan_res.stdout)
    assert scan_json["facts_count"] >= 2
    assert scan_json["coverage"]["state"] == "complete"
    assert any(c["raw_term"] == "Account" for c in scan_json["polysemy_collisions"])
    assert len(scan_json["drift_alerts"]) >= 1

    boot_res = runner.invoke(app, ["bootstrap-tbox", "--root", str(seeded_workspace), "--json"])
    assert boot_res.exit_code == 0, boot_res.output
    boot_json = json.loads(boot_res.stdout)
    assert len(boot_json["tboxes"]) >= 2
    assert (seeded_workspace / ".ontology" / "tbox" / "billing.yaml").is_file()


def test_triage_quarantine_and_ratify(tmp_path: Path, seeded_workspace: Path) -> None:
    repo = tmp_path / "orders-svc"
    repo.mkdir()
    (repo / "rogue.py").write_text(
        'def steal(db):\n    db.execute("UPDATE invoices SET status = \'paid\'")\n',
        encoding="utf-8",
    )
    scan_res = runner.invoke(
        app,
        ["scan", str(repo), "--root", str(seeded_workspace), "--diff-normative", "--json"],
    )
    assert scan_res.exit_code == 0, scan_res.output
    alert_id = json.loads(scan_res.stdout)["drift_alerts"][0]["alert_id"]

    quarantine_res = runner.invoke(
        app,
        [
            "triage",
            "--root",
            str(seeded_workspace),
            "--quarantine",
            alert_id,
            "--ticket",
            "JIRA-42",
            "--json",
        ],
    )
    assert quarantine_res.exit_code == 0, quarantine_res.output
    alerts = OntologyWorkspace(seeded_workspace).load_drift_alerts()
    assert alerts.is_ok
    assert any(a.alert_id == alert_id and a.quarantined and a.ticket_ref == "JIRA-42" for a in alerts.value)


def test_triage_ratify_and_errors(seeded_workspace: Path) -> None:
    ratify_res = runner.invoke(
        app,
        [
            "triage",
            "--root",
            str(seeded_workspace),
            "--ratify",
            "prop-001",
            "--policy",
            "arch-board-v1",
            "--actor",
            "alice",
            "--evidence",
            "adr/001.md",
            "--json",
        ],
    )
    assert ratify_res.exit_code == 0, ratify_res.output
    ratify_json = json.loads(ratify_res.stdout)
    assert ratify_json["materialized_context"] == "billing"
    proposals = OntologyWorkspace(seeded_workspace).load_proposals()
    assert proposals.is_ok
    assert proposals.value[0].status == "ratified"
    tboxes = OntologyWorkspace(seeded_workspace).load_all_tboxes()
    assert tboxes.is_ok
    billing_tb = next(tb for tb in tboxes.value if tb.context == "billing")
    assert any(e.entity_id.name == "CreditMemo" for e in billing_tb.entities)

    bad_triage = runner.invoke(app, ["triage", "--root", str(seeded_workspace), "--quarantine", "missing-id"])
    assert bad_triage.exit_code == 1


def _git(repo: Path, *args: str) -> str:
    proc = subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True, check=True)
    return proc.stdout.strip()


def test_scan_incremental_across_two_git_commits(tmp_path: Path) -> None:
    ws_root = tmp_path / "ws"
    ws_root.mkdir()
    assert runner.invoke(app, ["init", "--root", str(ws_root)]).exit_code == 0

    repo = tmp_path / "billing-svc"
    repo.mkdir()
    _git(repo, "init")
    _git(repo, "config", "user.email", "dev@example.com")
    _git(repo, "config", "user.name", "Dev")

    (repo / "invoice.py").write_text("class Invoice:\n    pass\n", encoding="utf-8")
    _git(repo, "add", "invoice.py")
    _git(repo, "commit", "-m", "add invoice")
    sha1 = _git(repo, "rev-parse", "HEAD")

    first = runner.invoke(app, ["scan", str(repo), "--root", str(ws_root), "--full", "--json"])
    assert first.exit_code == 0, first.output
    first_json = json.loads(first.stdout)
    assert first_json["repo_shas"] == {"billing-svc": sha1}

    (repo / "payment.py").write_text("class Payment:\n    pass\n", encoding="utf-8")
    _git(repo, "add", "payment.py")
    _git(repo, "commit", "-m", "add payment")
    sha2 = _git(repo, "rev-parse", "HEAD")

    second = runner.invoke(app, ["scan", str(repo), "--root", str(ws_root), "--incremental", "--json"])
    assert second.exit_code == 0, second.output
    second_json = json.loads(second.stdout)
    assert second_json["incremental"] is True
    assert second_json["repo_shas"] == {"billing-svc": sha2}

    facts = OntologyWorkspace(ws_root).load_observed_facts()
    assert facts.is_ok
    targets = {f.target for f in facts.value}
    assert {"Invoice", "Payment"} <= targets


def test_ingest_doc_unconfigured_and_mocked_llm(tmp_path: Path, seeded_workspace: Path, monkeypatch) -> None:
    doc = tmp_path / "notes.md"
    doc.write_text("Billing::Invoice must remain immutable after payment.", encoding="utf-8")
    monkeypatch.delenv("ONTOLOGY_LLM_BASE_URL", raising=False)
    monkeypatch.delenv("ONTOLOGY_LLM_MODEL", raising=False)

    unconfigured = runner.invoke(app, ["ingest-doc", str(doc), "--root", str(seeded_workspace), "--json"])
    assert unconfigured.exit_code == 1
    assert json.loads(unconfigured.stdout)["code"] == "llm_not_configured"

    monkeypatch.setenv("ONTOLOGY_LLM_BASE_URL", "http://localhost:9999/v1")
    monkeypatch.setenv("ONTOLOGY_LLM_MODEL", "test-model")

    class _FakeResp:
        def raise_for_status(self) -> None:
            return None

        def json(self) -> dict:
            payload = [
                {
                    "proposal_kind": "invariant",
                    "target_context": "billing",
                    "target_entity": "Invoice",
                    "verbatim_quote": "Billing::Invoice must remain immutable after payment.",
                    "payload": {"id": "inv-immutable", "rule": "immutable after paid"},
                }
            ]
            return {"choices": [{"message": {"content": json.dumps(payload)}}]}

    monkeypatch.setattr("ontology_toolkit.extractors.unstructured_llm.httpx.post", lambda *a, **kw: _FakeResp())
    ok_res = runner.invoke(app, ["ingest-doc", str(doc), "--root", str(seeded_workspace), "--json"])
    assert ok_res.exit_code == 0, ok_res.output
    ok_json = json.loads(ok_res.stdout)
    assert ok_json["staged_count"] == 1
    proposals = OntologyWorkspace(seeded_workspace).load_proposals()
    assert proposals.is_ok
    assert any(p.proposal_id == ok_json["proposal_ids"][0] for p in proposals.value)


def test_scan_preserves_existing_staged_and_ratified_proposals(tmp_path: Path, seeded_workspace: Path) -> None:
    ws = OntologyWorkspace(seeded_workspace)
    staged = Proposal(
        proposal_id="prop-keep-staged",
        status="assumption",
        context="billing",
        proposal_kind="entity",
        target_name="CreditNote",
        payload={"owner": "billing-team"},
        provenance=Provenance(source_kind="adr", source_uri="docs/adr/001.md"),
    )
    ratified = Proposal(
        proposal_id="prop-keep-ratified",
        status="ratified",
        context="billing",
        proposal_kind="entity",
        target_name="Payment",
        payload={"owner": "billing-team"},
        provenance=Provenance(source_kind="adr", source_uri="docs/adr/002.md"),
        ratification=RatificationProof(
            policy="arch-board-v1",
            actor="architect",
            evidence_uri="docs/adr/002.md",
            ratified_at="2026-12-29T10:00:00Z",
        ),
    )
    assert ws.save_proposals([staged, ratified]).is_ok

    repo = tmp_path / "billing-svc"
    repo.mkdir()
    (repo / "models.py").write_text("class Refund:\n    pass\n", encoding="utf-8")

    scan_res = runner.invoke(app, ["scan", str(repo), "--root", str(seeded_workspace), "--json"])
    assert scan_res.exit_code == 0, scan_res.output

    loaded = ws.load_proposals()
    assert loaded.is_ok
    by_id = {p.proposal_id: p for p in loaded.value}
    assert "prop-keep-staged" in by_id
    assert by_id["prop-keep-staged"].status == "assumption"
    assert "prop-keep-ratified" in by_id
    assert by_id["prop-keep-ratified"].status == "ratified"
    assert by_id["prop-keep-ratified"].ratification is not None


def test_triage_ratify_failed_materialization_does_not_mutate_queue(seeded_workspace: Path) -> None:
    ws = OntologyWorkspace(seeded_workspace)
    bad_mat = Proposal(
        proposal_id="prop-cli-bad-mat",
        status="assumption",
        context="billing",
        proposal_kind="invariant",
        target_name="NonExistentEntity",
        payload={"id": "INV-BAD", "rule": "total > 0"},
        provenance=Provenance(source_kind="adr", source_uri="docs/adr/003.md"),
    )
    assert ws.save_proposals([bad_mat]).is_ok

    res = runner.invoke(
        app,
        [
            "triage",
            "--root",
            str(seeded_workspace),
            "--ratify",
            "prop-cli-bad-mat",
            "--policy",
            "ADR-003",
            "--actor",
            "architect",
            "--evidence",
            "docs/adr/003.md",
            "--json",
        ],
    )
    assert res.exit_code == 1
    loaded = ws.load_proposals()
    assert loaded.is_ok
    prop = next(p for p in loaded.value if p.proposal_id == "prop-cli-bad-mat")
    assert prop.status == "assumption"
    assert prop.ratification is None


def test_ui_export_and_loopback_rejection(tmp_path: Path, seeded_workspace: Path) -> None:
    out_html = tmp_path / "atlas_export.html"
    exp = runner.invoke(
        app,
        ["ui", "--root", str(seeded_workspace), "--export", str(out_html), "--json"],
    )
    assert exp.exit_code == 0, exp.output
    assert out_html.is_file()
    assert "Current-State Ontology Atlas" in out_html.read_text(encoding="utf-8")

    lan_blocked = runner.invoke(
        app,
        ["ui", "--root", str(seeded_workspace), "--host", "0.0.0.0", "--json"],
    )
    assert lan_blocked.exit_code == 1
    assert json.loads(lan_blocked.stdout)["code"] == "non_loopback_forbidden"


def test_bootstrap_tbox_preserves_curated_fields_by_default_and_overwrites_with_flag(tmp_path: Path) -> None:
    ws_root = tmp_path / "ws"
    ws_root.mkdir()
    assert runner.invoke(app, ["init", "--root", str(ws_root)]).exit_code == 0

    repo = tmp_path / "billing-svc"
    repo.mkdir()
    (repo / "models.py").write_text("class Invoice:\n    pass\n", encoding="utf-8")

    assert runner.invoke(app, ["scan", str(repo), "--root", str(ws_root)]).exit_code == 0
    assert runner.invoke(app, ["bootstrap-tbox", "--root", str(ws_root)]).exit_code == 0

    ws = OntologyWorkspace(ws_root)
    tboxes_res = ws.load_all_tboxes()
    assert tboxes_res.is_ok
    billing_tb = next(tb for tb in tboxes_res.value if tb.context == "billing")
    curated_entities = tuple(
        replace(
            e,
            sole_writer="billing-api",
            sole_reader="billing-api",
            primary_store="postgres://invoices",
            states=("draft", "paid"),
            invariants=(InvariantSpec(id="INV-1", rule="total > 0"),),
            summary="Curated invoice entity",
        )
        if e.entity_id.name == "Invoice"
        else e
        for e in billing_tb.entities
    )
    curated_tb = replace(
        billing_tb,
        owner="billing-core-team",
        entities=curated_entities,
        edges=(RelationEdge(subject="Billing::Invoice", predicate="bills", target="Orders::Order", context="billing"),),
        flows=(FlowSpec(flow_id="f1", title="Pay"),),
    )
    assert ws.save_tbox(curated_tb).is_ok

    (repo / "refund.py").write_text("class Refund:\n    pass\n", encoding="utf-8")
    assert runner.invoke(app, ["scan", str(repo), "--root", str(ws_root)]).exit_code == 0
    reboot = runner.invoke(app, ["bootstrap-tbox", "--root", str(ws_root), "--json"])
    assert reboot.exit_code == 0, reboot.output

    merged_tboxes = ws.load_all_tboxes()
    assert merged_tboxes.is_ok
    merged_billing = next(tb for tb in merged_tboxes.value if tb.context == "billing")
    assert merged_billing.owner == "billing-core-team"
    assert len(merged_billing.edges) == 1
    assert len(merged_billing.flows) == 1
    by_name = {e.entity_id.name: e for e in merged_billing.entities}
    assert "Refund" in by_name
    inv = by_name["Invoice"]
    assert inv.sole_writer == "billing-api"
    assert inv.sole_reader == "billing-api"
    assert inv.primary_store == "postgres://invoices"
    assert inv.states == ("draft", "paid")
    assert inv.invariants == (InvariantSpec(id="INV-1", rule="total > 0"),)
    assert inv.summary == "Curated invoice entity"

    overwrite_res = runner.invoke(app, ["bootstrap-tbox", "--root", str(ws_root), "--overwrite", "--json"])
    assert overwrite_res.exit_code == 0, overwrite_res.output
    wiped_tboxes = ws.load_all_tboxes()
    assert wiped_tboxes.is_ok
    wiped_billing = next(tb for tb in wiped_tboxes.value if tb.context == "billing")
    wiped_inv = next(e for e in wiped_billing.entities if e.entity_id.name == "Invoice")
    assert wiped_inv.sole_writer is None
    assert wiped_inv.states == ()
    assert wiped_inv.invariants == ()


def test_scan_sequential_across_repos_is_additive_and_bootstraps_both(tmp_path: Path) -> None:
    ws_root = tmp_path / "ws"
    ws_root.mkdir()
    assert runner.invoke(app, ["init", "--root", str(ws_root)]).exit_code == 0

    repo_a = tmp_path / "billing-svc"
    repo_b = tmp_path / "orders-svc"
    repo_a.mkdir()
    repo_b.mkdir()
    (repo_a / "invoice.py").write_text("class Invoice:\n    pass\n", encoding="utf-8")
    (repo_b / "order.py").write_text("class Order:\n    pass\n", encoding="utf-8")

    res_a = runner.invoke(app, ["scan", str(repo_a), "--root", str(ws_root), "--json"])
    assert res_a.exit_code == 0, res_a.output
    res_b = runner.invoke(app, ["scan", str(repo_b), "--root", str(ws_root), "--json"])
    assert res_b.exit_code == 0, res_b.output

    ws = OntologyWorkspace(ws_root)
    facts_res = ws.load_observed_facts()
    assert facts_res.is_ok
    repo_names = {f.provenance.repo_name for f in facts_res.value}
    assert {"billing-svc", "orders-svc"} <= repo_names

    cov_res = ws.load_coverage()
    assert cov_res.is_ok
    assert set(cov_res.value.indexed_repos) == {"billing-svc", "orders-svc"}

    boot_res = runner.invoke(app, ["bootstrap-tbox", "--root", str(ws_root), "--json"])
    assert boot_res.exit_code == 0, boot_res.output
    assert (ws_root / ".ontology" / "tbox" / "billing.yaml").is_file()
    assert (ws_root / ".ontology" / "tbox" / "orders.yaml").is_file()


def test_scan_nonexistent_repo_and_pre_init_checks(tmp_path: Path) -> None:
    uninit = tmp_path / "uninit"
    uninit.mkdir()
    repo_a = tmp_path / "billing-svc"
    repo_a.mkdir()
    doc = tmp_path / "adr.md"
    doc.write_text("Billing::Invoice", encoding="utf-8")

    for args in (
        ["bootstrap-tbox", "--root", str(uninit), "--json"],
        ["scan", str(repo_a), "--root", str(uninit), "--json"],
        ["triage", "--root", str(uninit), "--quarantine", "a1", "--json"],
        ["ingest-doc", str(doc), "--root", str(uninit), "--json"],
    ):
        res = runner.invoke(app, args)
        assert res.exit_code == 1
        assert json.loads(res.stdout)["code"] == "workspace_not_initialized"
        assert not (uninit / ".ontology").exists()

    ws_root = tmp_path / "ws"
    ws_root.mkdir()
    assert runner.invoke(app, ["init", "--root", str(ws_root)]).exit_code == 0
    missing_res = runner.invoke(app, ["scan", str(tmp_path / "does-not-exist"), "--root", str(ws_root), "--json"])
    assert missing_res.exit_code == 1
    assert json.loads(missing_res.stdout)["code"] == "repo_not_found"
