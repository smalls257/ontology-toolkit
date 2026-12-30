"""Tests for observed-vs-normative drift sensors and alert quarantine."""

from ontology_toolkit.domain import (
    BoundedContextTBox,
    DriftAlert,
    EntitySpec,
    Err,
    ObservedFact,
    Ok,
    Provenance,
    ScopedEntityId,
)
from ontology_toolkit.governance import diff_observed_vs_normative, quarantine_drift_alert


def _prov(uri: str = "orders/repo.py") -> Provenance:
    return Provenance(source_kind="sql_query", source_uri=uri, line_number=42)


def _identity_tbox() -> BoundedContextTBox:
    return BoundedContextTBox(
        context="identity",
        display_name="Identity",
        owner="identity-team",
        entities=(
            EntitySpec(
                entity_id=ScopedEntityId("identity", "Tenant"),
                owner="identity-team",
                disjoint_from=(ScopedEntityId("billing", "Account"),),
                primary_store="identity_tenants",
                sole_writer="identity-service",
                sole_reader="identity-service",
            ),
        ),
    )


def test_diff_detects_sql_boundary_and_alias_drift() -> None:
    tbox = _identity_tbox()
    observed = (
        ObservedFact("f1", "table_read", "orders", "orders-service", "reads", "identity_tenants", _prov()),
        ObservedFact("f2", "table_write", "billing", "billing-service", "writes", "identity_tenants", _prov()),
        ObservedFact("f3", "table_read", "identity", "identity-service", "reads", "identity_tenants", _prov()),
        ObservedFact("f4", "dto_field", "orders", "CreateOrderDTO", "has_field", "customerOrgId", _prov("orders/dto.py")),
        ObservedFact("f5", "dto_field", "identity", "TenantDTO", "has_field", "account_id", _prov("identity/dto.py")),
    )
    alerts = diff_observed_vs_normative((tbox,), observed)
    assert len(alerts) == 4
    sql_alerts = [a for a in alerts if a.kind == "boundary_sql_violation"]
    alias_alerts = [a for a in alerts if a.kind == "glossary_alias_drift"]
    assert len(sql_alerts) == 2
    assert all(a.severity == "critical" for a in sql_alerts)
    assert len(alias_alerts) == 2
    assert all(a.severity == "high" for a in alias_alerts)


def test_quarantine_drift_alert_and_preserve_across_rediff() -> None:
    tbox = _identity_tbox()
    observed = (
        ObservedFact("f1", "table_read", "orders", "orders-service", "reads", "identity_tenants", _prov()),
    )
    initial_alerts = diff_observed_vs_normative((tbox,), observed)
    assert len(initial_alerts) == 1
    target_id = initial_alerts[0].alert_id

    missing = quarantine_drift_alert(initial_alerts, "nonexistent", ticket_ref="JIRA-1")
    assert isinstance(missing, Err)
    assert missing.code == "alert_not_found"

    quarantined = quarantine_drift_alert(initial_alerts, target_id, ticket_ref="TECH-42")
    assert isinstance(quarantined, Ok)
    assert quarantined.value[0].quarantined is True
    assert quarantined.value[0].ticket_ref == "TECH-42"

    rediffed: tuple[DriftAlert, ...] = diff_observed_vs_normative(
        (tbox,),
        observed,
        existing_alerts=quarantined.value,
    )
    assert len(rediffed) == 1
    assert rediffed[0].quarantined is True
    assert rediffed[0].ticket_ref == "TECH-42"


def test_diff_normalizes_store_uris_and_actor_prefixes() -> None:
    billing = BoundedContextTBox(
        context="billing",
        display_name="Billing",
        owner="billing-team",
        entities=(
            EntitySpec(
                entity_id=ScopedEntityId("billing", "Invoice"),
                owner="billing-team",
                primary_store="postgres://billing/invoices",
                sole_writer="billing-api",
                sole_reader="billing-api",
            ),
        ),
    )
    observed = (
        ObservedFact("f1", "table_read", "billing", "svc:billing-api", "reads", "postgres://billing.invoices", _prov()),
        ObservedFact("f2", "table_read", "checkout", "svc:checkout-svc", "reads", "postgres://billing.invoices", _prov()),
    )
    alerts = diff_observed_vs_normative((billing,), observed)
    assert len(alerts) == 1
    assert alerts[0].kind == "boundary_sql_violation"
    assert "svc:checkout-svc" in alerts[0].observed_detail


def test_diff_matches_unambiguous_bare_orm_target_and_skips_ambiguous() -> None:
    billing = BoundedContextTBox(
        context="billing",
        display_name="Billing",
        owner="billing-team",
        entities=(
            EntitySpec(
                entity_id=ScopedEntityId("billing", "Invoice"),
                owner="billing-team",
                primary_store="postgres://billing.invoices",
                sole_writer="billing-api",
            ),
            EntitySpec(
                entity_id=ScopedEntityId("billing", "Account"),
                owner="billing-team",
                primary_store="postgres://billing.accounts",
                sole_writer="billing-api",
            ),
        ),
    )
    crm = BoundedContextTBox(
        context="crm",
        display_name="Crm",
        owner="crm-team",
        entities=(
            EntitySpec(
                entity_id=ScopedEntityId("crm", "Account"),
                owner="crm-team",
                primary_store="postgres://crm.accounts",
                sole_writer="crm-api",
            ),
        ),
    )
    observed = (
        ObservedFact("f-inv", "table_write", "checkout", "svc:checkout-svc", "writes", "postgres://invoices", _prov()),
        ObservedFact("f-acc", "table_write", "checkout", "svc:checkout-svc", "writes", "postgres://accounts", _prov()),
    )
    alerts = diff_observed_vs_normative((billing, crm), observed)
    assert len(alerts) == 1
    assert "postgres://invoices" in alerts[0].observed_detail
    assert "Billing::Invoice" in alerts[0].normative_rule
