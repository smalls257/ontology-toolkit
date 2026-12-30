"""Tests for token-budgeted domain slice, blast-radius, and action-contract compilers."""

from __future__ import annotations

from ontology_toolkit.context import (
    compile_action_contract_view,
    compile_blast_radius_report,
    compile_domain_slice,
    estimate_tokens,
)
from ontology_toolkit.domain import (
    ActionContract,
    BoundedContextTBox,
    CoverageStatus,
    DriftAlert,
    EntitySpec,
    Err,
    FlowSpec,
    FlowStep,
    InvariantSpec,
    ObservedFact,
    Ok,
    Proposal,
    Provenance,
    RelationEdge,
    ScopedEntityId,
    StateTransition,
)


def _prov(uri: str = "src/billing/invoice.py") -> Provenance:
    return Provenance(source_kind="code_ast", source_uri=uri, repo_name="billing-svc")


def _sample_tboxes() -> tuple[BoundedContextTBox, BoundedContextTBox]:
    inv_id = ScopedEntityId(context="billing", name="Invoice")
    pay_id = ScopedEntityId(context="billing", name="Payment")
    led_id = ScopedEntityId(context="accounting", name="LedgerEntry")
    invoice = EntitySpec(
        entity_id=inv_id,
        owner="team-billing",
        scoped_aliases=("Bill",),
        primary_store="billing_invoices",
        sole_writer="billing-svc",
        states=("draft", "issued", "paid"),
        transitions=(StateTransition("draft", "issued", "issue_invoice", "amount > 0"),),
        invariants=(InvariantSpec("INV-B1", "Invoice total must be non-negative", "ADR-001"),),
        actions=(
            ActionContract(
                name="issue_invoice",
                entity_id=inv_id,
                preconditions=("status == draft",),
                postconditions=("status == issued",),
                allowed_callers=("order-svc",),
                forbidden_callers=("reporting-svc",),
                idempotent=True,
                endpoint="POST /invoices/issue",
                emits_events=("InvoiceIssued",),
            ),
        ),
        summary="Customer billing invoice",
    )
    payment = EntitySpec(
        entity_id=pay_id,
        owner="team-payments",
        primary_store="billing_payments",
        states=("pending", "settled"),
        summary="Payment settlement record",
    )
    ledger = EntitySpec(
        entity_id=led_id,
        owner="team-accounting",
        primary_store="ledger_entries",
        states=("posted",),
        summary="General ledger posting",
    )
    billing_tbox = BoundedContextTBox(
        context="billing",
        display_name="Billing",
        owner="team-billing",
        entities=(invoice, payment),
        edges=(
            RelationEdge("Billing::Invoice", "settled_by", "Billing::Payment", "billing"),
            RelationEdge("Billing::Payment", "posts_to", "Accounting::LedgerEntry", "billing"),
        ),
        flows=(
            FlowSpec(
                flow_id="FLOW-RATIFIED",
                title="Issue Invoice Flow",
                invariants=("No double issue",),
                steps=(FlowStep("s1", "call", "order-svc", "issue_invoice", entity_id=inv_id),),
                status="ratified",
            ),
            FlowSpec(
                flow_id="FLOW-PROPOSED",
                title="Draft Refund Flow",
                invariants=("Unratified refund rule",),
                steps=(FlowStep("s1", "call", "support-svc", "refund", entity_id=inv_id),),
                status="proposed",
            ),
        ),
    )
    accounting_tbox = BoundedContextTBox(
        context="accounting",
        display_name="Accounting",
        owner="team-accounting",
        entities=(ledger,),
    )
    return billing_tbox, accounting_tbox


def test_estimate_tokens_is_deterministic() -> None:
    payload = {"entity": "Billing::Invoice", "states": ["draft", "issued"]}
    assert estimate_tokens(payload) == estimate_tokens(payload)
    assert estimate_tokens({}) >= 1


def test_compile_domain_slice_clamps_depth_and_filters_unratified() -> None:
    billing_tbox, accounting_tbox = _sample_tboxes()
    coverage = CoverageStatus(state="partial", indexed_repos=("billing-svc",), unindexed_repos=("legacy-etl",))
    proposals = (
        Proposal(
            proposal_id="PROP-1",
            status="assumption",
            context="billing",
            proposal_kind="entity",
            target_name="ShadowFee",
            payload={"note": "speculative"},
            provenance=_prov(),
        ),
        Proposal(
            proposal_id="PROP-2",
            status="proposed",
            context="billing",
            proposal_kind="invariant",
            target_name="UnratifiedRule",
            payload={"rule": "never_ratified"},
            provenance=_prov(),
        ),
    )
    alerts = (
        DriftAlert(
            alert_id="DRIFT-1",
            kind="boundary_sql_violation",
            severity="critical",
            rule_id="ONT-DRIFT-1",
            context="billing",
            normative_rule="sole_writer == billing-svc",
            observed_detail="reporting-svc reads billing_invoices directly",
            remediation="Use Billing API",
            provenance=_prov("src/reporting/query.py"),
        ),
        DriftAlert(
            alert_id="DRIFT-Q",
            kind="stale_proposal",
            severity="medium",
            rule_id="ONT-DRIFT-2",
            context="billing",
            normative_rule="TTL",
            observed_detail="quarantined alert",
            remediation="ignore",
            provenance=_prov(),
            quarantined=True,
        ),
    )

    slice_data = compile_domain_slice(
        tboxes=(billing_tbox, accounting_tbox),
        terms=("Invoice",),
        coverage=coverage,
        drift_alerts=alerts,
        proposals=proposals,
        max_depth=5,
        token_budget=4000,
    )

    assert slice_data["effective_depth"] == 2
    entity_ids = [e["entity_id"] for e in slice_data["entities"]]  # type: ignore[index]
    assert entity_ids == ["Billing::Invoice", "Billing::Payment", "Accounting::LedgerEntry"]
    invariant_rules = [inv["rule"] for inv in slice_data["invariants"]]  # type: ignore[index]
    assert "No double issue" in invariant_rules
    assert "Unratified refund rule" not in invariant_rules
    serialized = str(slice_data)
    assert "ShadowFee" not in serialized
    assert "UnratifiedRule" not in serialized
    assert len(slice_data["active_drift_warnings"]) == 1  # type: ignore[arg-type]


def test_compile_domain_slice_preserves_sensors_under_tight_budget() -> None:
    billing_tbox, accounting_tbox = _sample_tboxes()
    coverage = CoverageStatus(state="partial", indexed_repos=("billing-svc",), unindexed_repos=("legacy-etl",))
    alert = DriftAlert(
        alert_id="DRIFT-1",
        kind="boundary_sql_violation",
        severity="critical",
        rule_id="ONT-DRIFT-1",
        context="billing",
        normative_rule="sole_writer == billing-svc",
        observed_detail="reporting-svc reads billing_invoices",
        remediation="Use Billing API",
        provenance=_prov(),
    )

    tight_slice = compile_domain_slice(
        tboxes=(billing_tbox, accounting_tbox),
        terms=("Invoice",),
        coverage=coverage,
        drift_alerts=(alert,),
        max_depth=1,
        token_budget=220,
    )

    assert tight_slice["effective_depth"] == 1
    assert tight_slice["coverage_status"]["state"] == "partial"  # type: ignore[index]
    assert len(tight_slice["invariants"]) >= 1  # type: ignore[arg-type]
    assert len(tight_slice["active_drift_warnings"]) == 1  # type: ignore[arg-type]
    assert tight_slice["entities"] == []
    assert tight_slice["relations"] == []


def test_compile_blast_radius_report_includes_observed_hidden_coupling() -> None:
    billing_tbox, accounting_tbox = _sample_tboxes()
    observed = (
        ObservedFact(
            fact_id="OBS-1",
            kind="table_read",
            context="reporting",
            subject="reporting_job",
            predicate="SELECT",
            target="billing_invoices",
            provenance=_prov("src/reporting/job.py"),
        ),
    )
    drift = (
        DriftAlert(
            alert_id="DRIFT-2",
            kind="unmodeled_table_mutation",
            severity="high",
            rule_id="ONT-DRIFT-3",
            context="reporting",
            normative_rule="sole_writer == billing-svc",
            observed_detail="ETL writes billing_invoices",
            remediation="Route through issue_invoice",
            provenance=_prov("src/etl/sync.py"),
        ),
    )

    res = compile_blast_radius_report(
        tboxes=(billing_tbox, accounting_tbox),
        entity_id=ScopedEntityId(context="billing", name="Invoice"),
        proposed_change="Add currency_code column",
        observed=observed,
        drift_alerts=drift,
        include_observed_drift=True,
    )

    assert isinstance(res, Ok)
    report = res.value
    severities = [item["severity"] for item in report["direct_1hop_impacts"]]  # type: ignore[index]
    assert "critical_hidden_coupling" in severities
    assert len(report["transitive_2hop_impacts"]) == 1  # type: ignore[arg-type]
    assert "team-billing" in report["required_reviewers"]  # type: ignore[operator]
    assert "team-accounting" in report["required_reviewers"]  # type: ignore[operator]


def test_compile_blast_radius_report_missing_entity_returns_err() -> None:
    billing_tbox, _ = _sample_tboxes()
    res = compile_blast_radius_report(
        tboxes=(billing_tbox,),
        entity_id=ScopedEntityId(context="billing", name="Missing"),
        proposed_change="Drop field",
    )
    assert isinstance(res, Err)
    assert res.code == "entity_not_found"


def test_compile_action_contract_view_success_and_errors() -> None:
    billing_tbox, _ = _sample_tboxes()
    inv_id = ScopedEntityId(context="billing", name="Invoice")

    ok_res = compile_action_contract_view((billing_tbox,), inv_id, "issue_invoice")
    assert isinstance(ok_res, Ok)
    assert ok_res.value["action_name"] == "issue_invoice"
    assert ok_res.value["idempotent"] is True
    assert len(ok_res.value["transitions"]) == 1  # type: ignore[arg-type]

    no_action = compile_action_contract_view((billing_tbox,), inv_id, "delete_invoice")
    assert isinstance(no_action, Err)
    assert no_action.code == "action_not_found"

    no_entity = compile_action_contract_view(
        (billing_tbox,), ScopedEntityId(context="billing", name="Unknown"), "issue_invoice"
    )
    assert isinstance(no_entity, Err)
    assert no_entity.code == "entity_not_found"


def test_compile_blast_radius_normalizes_store_and_preserves_quarantined_sql_alerts() -> None:
    inv_id = ScopedEntityId(context="billing", name="Invoice")
    invoice = EntitySpec(
        entity_id=inv_id,
        owner="team-billing",
        primary_store="postgres://billing/invoices",
    )
    billing_tbox = BoundedContextTBox(
        context="billing",
        display_name="Billing",
        owner="team-billing",
        entities=(invoice,),
    )
    observed = (
        ObservedFact(
            fact_id="OBS-NORM",
            kind="table_read",
            context="checkout",
            subject="svc:checkout-svc",
            predicate="READS_TABLE_DIRECTLY",
            target="postgres://billing.invoices",
            provenance=_prov("src/checkout/query.py"),
        ),
    )
    alerts = (
        DriftAlert(
            alert_id="DRIFT-Q-SQL",
            kind="boundary_sql_violation",
            severity="critical",
            rule_id="ONT-DRIFT-1",
            context="checkout",
            normative_rule="sole_writer == billing-svc",
            observed_detail="svc:checkout-svc reads billing.invoices directly",
            remediation="Use Billing API",
            provenance=_prov("src/checkout/query.py"),
            quarantined=True,
        ),
        DriftAlert(
            alert_id="DRIFT-Q-STALE",
            kind="stale_proposal",
            severity="low",
            rule_id="ONT-DRIFT-2",
            context="billing",
            normative_rule="TTL",
            observed_detail="stale proposal for Invoice",
            remediation="archive",
            provenance=_prov(),
            quarantined=True,
        ),
    )

    res = compile_blast_radius_report(
        tboxes=(billing_tbox,),
        entity_id=inv_id,
        proposed_change="Rename amount column",
        observed=observed,
        drift_alerts=alerts,
    )
    assert isinstance(res, Ok)
    impacts = res.value["direct_1hop_impacts"]
    assert isinstance(impacts, list)
    assert any(item.get("subject") == "svc:checkout-svc" and item.get("kind") == "table_read" for item in impacts)
    assert any(item.get("alert_id") == "DRIFT-Q-SQL" for item in impacts)
    assert all(item.get("alert_id") != "DRIFT-Q-STALE" for item in impacts)


def test_compile_blast_radius_matches_unambiguous_bare_target_and_skips_ambiguous() -> None:
    inv_id = ScopedEntityId(context="billing", name="Invoice")
    acc_id = ScopedEntityId(context="billing", name="Account")
    billing_tbox = BoundedContextTBox(
        context="billing",
        display_name="Billing",
        owner="team-billing",
        entities=(
            EntitySpec(entity_id=inv_id, owner="team-billing", primary_store="postgres://billing.invoices"),
            EntitySpec(entity_id=acc_id, owner="team-billing", primary_store="postgres://billing.accounts"),
        ),
    )
    crm_tbox = BoundedContextTBox(
        context="crm",
        display_name="Crm",
        owner="team-crm",
        entities=(
            EntitySpec(
                entity_id=ScopedEntityId(context="crm", name="Account"),
                owner="team-crm",
                primary_store="postgres://crm.accounts",
            ),
        ),
    )
    observed = (
        ObservedFact(
            fact_id="OBS-BARE-INV",
            kind="table_write",
            context="checkout",
            subject="svc:checkout-svc",
            predicate="WRITES_TABLE",
            target="postgres://invoices",
            provenance=_prov("src/checkout/writer.py"),
        ),
        ObservedFact(
            fact_id="OBS-BARE-ACC",
            kind="table_write",
            context="checkout",
            subject="svc:checkout-svc",
            predicate="WRITES_TABLE",
            target="postgres://accounts",
            provenance=_prov("src/checkout/writer.py"),
        ),
    )

    inv_res = compile_blast_radius_report(
        tboxes=(billing_tbox, crm_tbox),
        entity_id=inv_id,
        proposed_change="Add tax column",
        observed=observed,
    )
    assert isinstance(inv_res, Ok)
    inv_impacts = inv_res.value["direct_1hop_impacts"]
    assert isinstance(inv_impacts, list)
    assert any(item.get("target") == "postgres://invoices" for item in inv_impacts)

    acc_res = compile_blast_radius_report(
        tboxes=(billing_tbox, crm_tbox),
        entity_id=acc_id,
        proposed_change="Rename account column",
        observed=observed,
    )
    assert isinstance(acc_res, Ok)
    acc_impacts = acc_res.value["direct_1hop_impacts"]
    assert isinstance(acc_impacts, list)
    assert all(item.get("target") != "postgres://accounts" for item in acc_impacts)
