"""Tests for SqliteOntologyIndex and build_sqlite_index."""

from __future__ import annotations

from pathlib import Path

from ontology_toolkit.domain import (
    ActionContract,
    BoundedContextTBox,
    DriftAlert,
    EntitySpec,
    InvariantSpec,
    ObservedFact,
    Provenance,
    RelationEdge,
    ScopedEntityId,
)
from ontology_toolkit.store import build_sqlite_index


def _prov() -> Provenance:
    return Provenance(source_kind="code_ast", source_uri="src/app.py")


def _sample_tboxes() -> tuple[BoundedContextTBox, ...]:
    inv_id = ScopedEntityId("billing", "Invoice", "Billing")
    cust_id = ScopedEntityId("billing", "Customer", "Billing")
    ledger_id = ScopedEntityId("ledger", "JournalEntry", "Ledger")
    audit_id = ScopedEntityId("audit", "AuditLog", "Audit")

    invoice = EntitySpec(
        entity_id=inv_id,
        owner="billing-team",
        scoped_aliases=("ar_invoice",),
        primary_store="billing_db.invoices",
        sole_writer="billing-worker",
        invariants=(InvariantSpec("INV-01", "Positive invoice total"),),
        actions=(ActionContract(name="issue_invoice", entity_id=inv_id),),
        summary="Tracks customer amounts due",
    )
    customer = EntitySpec(entity_id=cust_id, owner="crm-team", summary="Billed account holder")
    journal = EntitySpec(entity_id=ledger_id, owner="ledger-team", summary="Double-entry posting")
    audit = EntitySpec(entity_id=audit_id, owner="sec-team", summary="Immutable compliance log")

    billing_tbox = BoundedContextTBox(
        context="billing",
        display_name="Billing",
        owner="billing-team",
        entities=(invoice, customer),
        edges=(
            RelationEdge("Billing::Invoice", "belongs_to", "Billing::Customer", "billing"),
            RelationEdge("Billing::Invoice", "posts_to", "Ledger::JournalEntry", "billing"),
        ),
    )
    ledger_tbox = BoundedContextTBox(
        context="ledger",
        display_name="Ledger",
        owner="ledger-team",
        entities=(journal,),
        edges=(RelationEdge("Ledger::JournalEntry", "audited_by", "Audit::AuditLog", "ledger"),),
    )
    audit_tbox = BoundedContextTBox(
        context="audit",
        display_name="Audit",
        owner="sec-team",
        entities=(audit,),
        edges=(RelationEdge("Audit::AuditLog", "archives_to", "ColdArchive::Bucket", "audit"),),
    )
    return (billing_tbox, ledger_tbox, audit_tbox)


def test_search_concepts_matches_id_alias_summary_invariant_and_action() -> None:
    res = build_sqlite_index(Path(":memory:"), _sample_tboxes())
    assert res.is_ok
    index = res.value

    assert [e.entity_id.canonical for e in index.search_concepts("Billing::Invoice")] == ["Billing::Invoice"]
    assert [e.entity_id.canonical for e in index.search_concepts("ar_invoice")] == ["Billing::Invoice"]
    assert [e.entity_id.canonical for e in index.search_concepts("amounts due")] == ["Billing::Invoice"]
    assert [e.entity_id.canonical for e in index.search_concepts("Positive invoice")] == ["Billing::Invoice"]
    assert [e.entity_id.canonical for e in index.search_concepts("issue_invoice")] == ["Billing::Invoice"]
    assert index.search_concepts(":::") == ()
    index.close()


def test_get_neighborhood_caps_depth_at_two_and_filters_context() -> None:
    res = build_sqlite_index(Path(":memory:"), _sample_tboxes())
    assert res.is_ok
    index = res.value

    entities, edges = index.get_neighborhood(["Invoice"], contexts=["billing"], max_depth=5)
    entity_ids = {e.entity_id.canonical for e in entities}
    assert "Billing::Invoice" in entity_ids
    assert "Billing::Customer" in entity_ids
    assert "Ledger::JournalEntry" in entity_ids
    assert "Audit::AuditLog" in entity_ids
    # ColdArchive::Bucket is 3 hops from Billing::Invoice, so depth cap (2) must exclude it.
    assert all(edge.target != "ColdArchive::Bucket" for edge in edges)

    # Context filter excludes Ledger::JournalEntry as a seed when only "audit" is requested.
    audit_entities, _ = index.get_neighborhood(["Invoice"], contexts=["audit"], max_depth=2)
    assert audit_entities == ()
    index.close()


def test_compute_blast_radius_respects_observed_and_drift_flag(tmp_path: Path) -> None:
    db_path = tmp_path / "index.db"
    observed = (
        ObservedFact(
            fact_id="obs-1",
            kind="table_read",
            context="billing",
            subject="Billing::Invoice",
            predicate="reads",
            target="analytics_db.invoice_view",
            provenance=_prov(),
        ),
    )
    drift = (
        DriftAlert(
            alert_id="d-1",
            kind="boundary_sql_violation",
            severity="high",
            rule_id="BOUND-01",
            context="billing",
            normative_rule="sole_writer == billing-worker",
            observed_detail="rogue read",
            remediation="use API",
            provenance=_prov(),
        ),
    )
    res = build_sqlite_index(db_path, _sample_tboxes(), observed=observed, drift=drift)
    assert res.is_ok
    index = res.value

    inv_id = ScopedEntityId("billing", "Invoice", "Billing")
    without_obs = index.compute_blast_radius(inv_id, include_observed_drift=False)
    assert "analytics_db.invoice_view" not in without_obs["hop1"]
    assert "Billing::Customer" in without_obs["hop1"]
    assert "Audit::AuditLog" in without_obs["hop2"]
    assert "billing-team" in without_obs["owners"]
    assert "ledger-team" in without_obs["owners"]

    with_obs = index.compute_blast_radius(inv_id, include_observed_drift=True)
    assert "analytics_db.invoice_view" in with_obs["hop1"]
    index.close()

    # Rebuild on the same db_path replaces stale data cleanly.
    rebuilt = build_sqlite_index(db_path, ())
    assert rebuilt.is_ok
    assert rebuilt.value.search_concepts("Invoice") == ()
    rebuilt.value.close()


def test_compute_blast_radius_joins_normalized_store_to_hop1() -> None:
    inv_id = ScopedEntityId("billing", "Invoice", "Billing")
    invoice = EntitySpec(
        entity_id=inv_id,
        owner="billing-team",
        primary_store="postgres://billing/invoices",
    )
    billing_tbox = BoundedContextTBox(
        context="billing",
        display_name="Billing",
        owner="billing-team",
        entities=(invoice,),
    )
    observed = (
        ObservedFact(
            fact_id="obs-norm",
            kind="table_read",
            context="checkout",
            subject="svc:checkout-svc",
            predicate="READS_TABLE_DIRECTLY",
            target="postgres://billing.invoices",
            provenance=_prov(),
        ),
    )
    res = build_sqlite_index(Path(":memory:"), (billing_tbox,), observed=observed)
    assert res.is_ok
    index = res.value
    blast = index.compute_blast_radius(inv_id, include_observed_drift=True)
    assert "svc:checkout-svc" in blast["hop1"]
    index.close()
