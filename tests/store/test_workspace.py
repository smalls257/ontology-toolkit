"""Tests for OntologyWorkspace atomic YAML/JSONL persistence."""

from __future__ import annotations

from pathlib import Path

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
    Proposal,
    Provenance,
    RatificationProof,
    RelationEdge,
    ScopedEntityId,
    StateTransition,
)
from ontology_toolkit.store import OntologyWorkspace


def _sample_provenance() -> Provenance:
    return Provenance(
        source_kind="code_ast",
        source_uri="src/billing/invoice.py",
        repo_name="billing-svc",
        git_sha="abc1234",
        line_number=42,
        authority_tier=1.0,
        verbatim_quote="class Invoice:",
        captured_at="2026-12-29T10:00:00Z",
    )


def _sample_tbox() -> BoundedContextTBox:
    invoice_id = ScopedEntityId("billing", "Invoice", "Billing")
    ledger_id = ScopedEntityId("ledger", "JournalEntry", "Ledger")
    entity = EntitySpec(
        entity_id=invoice_id,
        owner="billing-team",
        scoped_aliases=("bill_inv", "ar_invoice"),
        disjoint_from=(ledger_id,),
        primary_store="billing_db.invoices",
        sole_writer="billing-worker",
        sole_reader="billing-api",
        states=("draft", "issued", "paid"),
        transitions=(StateTransition("draft", "issued", "issue_invoice", "amount > 0"),),
        invariants=(InvariantSpec("INV-01", "Total must be positive", "docs/adr/001.md"),),
        actions=(
            ActionContract(
                name="issue_invoice",
                entity_id=invoice_id,
                preconditions=("state == draft",),
                postconditions=("state == issued",),
                allowed_callers=("billing-api",),
                forbidden_callers=("checkout-web",),
                idempotent=True,
                endpoint="POST /invoices/{id}/issue",
                emits_events=("InvoiceIssued",),
            ),
        ),
        implemented_by=("src/billing/invoice.py",),
        summary="Customer billing invoice",
    )
    edge = RelationEdge(
        subject="Billing::Invoice",
        predicate="posts_to",
        target="Ledger::JournalEntry",
        context="billing",
        cardinality="1:N",
        provenance_uri="docs/adr/001.md",
    )
    flow = FlowSpec(
        flow_id="issue-flow",
        title="Issue Invoice Flow",
        initial_states={"Billing::Invoice": "draft"},
        terminal_states={"Billing::Invoice": ("issued", "paid")},
        invariants=("INV-01",),
        steps=(
            FlowStep(
                step_id="s1",
                kind="set_state",
                actor="billing-api",
                target="Billing::Invoice",
                entity_id=invoice_id,
                from_state="draft",
                to_state="issued",
                delivery="exactly_once",
                idempotent=True,
            ),
        ),
        status="ratified",
    )
    return BoundedContextTBox(
        context="billing",
        display_name="Billing",
        owner="billing-team",
        entities=(entity,),
        edges=(edge,),
        flows=(flow,),
    )


def test_init_workspace_creates_expected_layout(tmp_path: Path) -> None:
    ws = OntologyWorkspace(tmp_path)
    res = ws.init_workspace("acme-core")
    assert res.is_ok
    assert res.value == tmp_path / ".ontology"
    for subdir in ("tbox", "observed", "proposals", "drift", "traces"):
        assert (ws.ontology_dir / subdir).is_dir()
    config_text = (ws.ontology_dir / "config.yaml").read_text(encoding="utf-8")
    assert "acme-core" in config_text


def test_tbox_yaml_round_trip_is_lossless(tmp_path: Path) -> None:
    ws = OntologyWorkspace(tmp_path)
    ws.init_workspace()
    tbox = _sample_tbox()
    save_res = ws.save_tbox(tbox)
    assert save_res.is_ok
    assert save_res.value == ws.ontology_dir / "tbox" / "billing.yaml"

    load_res = ws.load_all_tboxes()
    assert load_res.is_ok
    assert load_res.value == (tbox,)


def test_save_tbox_rejects_path_traversal_context(tmp_path: Path) -> None:
    ws = OntologyWorkspace(tmp_path)
    bad = BoundedContextTBox(context="../escape", display_name="Bad", owner="none")
    res = ws.save_tbox(bad)
    assert not res.is_ok
    assert res.code == "invalid_context"


def test_observed_facts_jsonl_round_trip(tmp_path: Path) -> None:
    ws = OntologyWorkspace(tmp_path)
    assert ws.load_observed_facts().value == ()
    fact = ObservedFact(
        fact_id="f-1",
        kind="table_write",
        context="billing",
        subject="billing-worker",
        predicate="writes",
        target="billing_db.invoices",
        provenance=_sample_provenance(),
        metadata={"op": "INSERT"},
    )
    assert ws.save_observed_facts((fact,)).is_ok
    loaded = ws.load_observed_facts()
    assert loaded.is_ok
    assert loaded.value == (fact,)


def test_proposals_and_drift_alerts_round_trip(tmp_path: Path) -> None:
    ws = OntologyWorkspace(tmp_path)
    prov = _sample_provenance()
    proposal = Proposal(
        proposal_id="prop-1",
        status="ratified",
        context="billing",
        proposal_kind="entity",
        target_name="Billing::Invoice",
        payload={"owner": "billing-team"},
        provenance=prov,
        ttl_days=14,
        ratification=RatificationProof("two-man-rule", "alice", "pr/123", "2026-12-29T12:00:00Z"),
    )
    alert = DriftAlert(
        alert_id="drift-1",
        kind="boundary_sql_violation",
        severity="critical",
        rule_id="BOUND-01",
        context="billing",
        normative_rule="sole_writer == billing-worker",
        observed_detail="checkout-svc wrote to billing_db.invoices",
        remediation="Route writes through billing-api",
        provenance=prov,
        quarantined=True,
        ticket_ref="JIRA-42",
    )
    assert ws.save_proposals((proposal,)).is_ok
    assert ws.load_proposals().value == (proposal,)
    assert ws.save_drift_alerts((alert,)).is_ok
    assert ws.load_drift_alerts().value == (alert,)


def test_coverage_round_trip_and_missing_error(tmp_path: Path) -> None:
    ws = OntologyWorkspace(tmp_path)
    missing = ws.load_coverage()
    assert not missing.is_ok
    assert missing.code == "not_found"

    cov = CoverageStatus(
        state="partial",
        indexed_repos=("billing-svc",),
        unindexed_repos=("ledger-svc",),
        note="ledger-svc pending clone",
    )
    assert ws.save_coverage(cov).is_ok
    loaded = ws.load_coverage()
    assert loaded.is_ok
    assert loaded.value == cov


def test_malformed_jsonl_returns_err(tmp_path: Path) -> None:
    ws = OntologyWorkspace(tmp_path)
    ws.init_workspace()
    (ws.ontology_dir / "observed" / "facts.jsonl").write_text("{bad json\n", encoding="utf-8")
    res = ws.load_observed_facts()
    assert not res.is_ok
    assert res.code == "json_decode_error"
