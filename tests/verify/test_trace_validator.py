"""Tests for runtime execution trace validation and AST table-write checks."""

from __future__ import annotations

from ontology_toolkit.domain import (
    ActionContract,
    EntitySpec,
    FlowSpec,
    ObservedFact,
    Provenance,
    ScopedEntityId,
    StateTransition,
    TraceEvent,
)
from ontology_toolkit.verify import validate_execution_traces

ORDER_ID = ScopedEntityId("checkout", "Order", "Checkout")


def _order_entity() -> EntitySpec:
    return EntitySpec(
        entity_id=ORDER_ID,
        owner="checkout-team",
        primary_store="orders_table",
        states=("pending", "paid", "canceled"),
        transitions=(
            StateTransition(from_state="pending", to_state="paid", trigger="pay_order"),
            StateTransition(from_state="pending", to_state="canceled", trigger="cancel_order"),
        ),
        actions=(
            ActionContract(
                name="pay_order",
                entity_id=ORDER_ID,
                allowed_callers=("api_gateway",),
                forbidden_callers=("cron_cleanup",),
                idempotent=False,
            ),
        ),
        implemented_by=("OrderService.pay", "OrderService.cancel"),
    )


def _order_flow() -> FlowSpec:
    return FlowSpec(
        flow_id="order-lifecycle",
        title="Order lifecycle",
        initial_states={"Checkout::Order": "pending"},
        terminal_states={"Checkout::Order": ("paid", "canceled")},
    )


def test_valid_trace_and_instrumented_write_pass() -> None:
    prov = Provenance(source_kind="code_ast", source_uri="src/order.py", line_number=10)
    facts = (
        ObservedFact(
            fact_id="f1",
            kind="table_write",
            context="checkout",
            subject="OrderService.pay",
            predicate="writes",
            target="orders_table",
            provenance=prov,
        ),
    )
    trace = (
        TraceEvent(
            index=0,
            timestamp="2026-01-01T00:00:00Z",
            actor="api_gateway",
            operation="pay_order",
            entity_states={"Checkout::Order": "paid"},
            correlation_id="corr-1",
            code_location="src/order.py:42",
        ),
    )
    verdict = validate_execution_traces(_order_flow(), (_order_entity(),), (trace,), facts)
    assert verdict.passed
    assert verdict.events_checked == 1
    assert verdict.uninstrumented_writes == ()


def test_illegal_transition_rejects_with_index_and_location() -> None:
    trace = (
        TraceEvent(
            index=0,
            timestamp="2026-01-01T00:00:00Z",
            actor="api_gateway",
            operation="pay_order",
            entity_states={"Checkout::Order": "paid"},
            correlation_id="corr-1",
            code_location="src/order.py:42",
        ),
        TraceEvent(
            index=1,
            timestamp="2026-01-01T00:00:01Z",
            actor="api_gateway",
            operation="cancel_order",
            entity_states={"Checkout::Order": "canceled"},
            correlation_id="corr-2",
            code_location="src/order.py:99",
        ),
    )
    verdict = validate_execution_traces(_order_flow(), (_order_entity(),), (trace,))
    assert not verdict.passed
    assert verdict.rejected_at_index == 1
    assert verdict.code_location == "src/order.py:99"
    assert verdict.reason is not None and "illegal transition" in verdict.reason


def test_duplicate_non_idempotent_operation_is_rejected() -> None:
    trace = (
        TraceEvent(
            index=0,
            timestamp="2026-01-01T00:00:00Z",
            actor="api_gateway",
            operation="pay_order",
            entity_states={"Checkout::Order": "paid"},
            correlation_id="dup-1",
            code_location="src/order.py:42",
        ),
        TraceEvent(
            index=1,
            timestamp="2026-01-01T00:00:01Z",
            actor="api_gateway",
            operation="pay_order",
            entity_states={"Checkout::Order": "paid"},
            correlation_id="dup-1",
            code_location="src/order.py:42",
        ),
    )
    verdict = validate_execution_traces(_order_flow(), (_order_entity(),), (trace,))
    assert not verdict.passed
    assert verdict.rejected_at_index == 1
    assert verdict.reason is not None and "duplicate non-idempotent" in verdict.reason


def test_uninstrumented_table_write_is_flagged() -> None:
    prov = Provenance(source_kind="code_ast", source_uri="src/rogue.py", line_number=7)
    facts = (
        ObservedFact(
            fact_id="f-rogue",
            kind="table_write",
            context="checkout",
            subject="rogue_backfill_job",
            predicate="writes",
            target="orders_table",
            provenance=prov,
        ),
    )
    verdict = validate_execution_traces(_order_flow(), (_order_entity(),), (), facts)
    assert not verdict.passed
    assert verdict.uninstrumented_writes == ("rogue_backfill_job",)


def test_extractor_shaped_facts_match_normalized_store_and_action_metadata() -> None:
    invoice_id = ScopedEntityId("billing", "Invoice", "Billing")
    invoice_entity = EntitySpec(
        entity_id=invoice_id,
        owner="billing-team",
        primary_store="billing.invoices",
        states=("unpaid", "paid"),
        actions=(ActionContract(name="issue_invoice", entity_id=invoice_id),),
    )
    flow = FlowSpec(
        flow_id="invoice-flow",
        title="Invoice flow",
        initial_states={"Billing::Invoice": "unpaid"},
        terminal_states={"Billing::Invoice": ("paid",)},
    )
    prov = Provenance(
        source_kind="code_ast",
        source_uri="services/billing-api/src/invoice.ts",
        line_number=21,
    )
    instrumented_fact = ObservedFact(
        fact_id="f-ok",
        kind="table_write",
        context="billing",
        subject="svc:billing-api",
        predicate="writes",
        target="postgres://billing.invoices",
        metadata={"function": "issue_invoice"},
        provenance=prov,
    )
    ok_verdict = validate_execution_traces(flow, (invoice_entity,), (), (instrumented_fact,))
    assert ok_verdict.passed
    assert ok_verdict.uninstrumented_writes == ()

    rogue_fact = ObservedFact(
        fact_id="f-rogue-fn",
        kind="table_write",
        context="billing",
        subject="svc:billing-api",
        predicate="writes",
        target="postgres://billing.invoices",
        metadata={"function": "rogue_hotfix"},
        provenance=prov,
    )
    bad_verdict = validate_execution_traces(flow, (invoice_entity,), (), (rogue_fact,))
    assert not bad_verdict.passed
    assert bad_verdict.uninstrumented_writes == ("svc:billing-api:rogue_hotfix",)


def test_unqualified_orm_write_matches_schema_qualified_primary_store() -> None:
    invoice_id = ScopedEntityId("billing", "Invoice", "Billing")
    invoice_entity = EntitySpec(
        entity_id=invoice_id,
        owner="billing-team",
        primary_store="postgres://billing.invoices",
        states=("unpaid", "paid"),
        actions=(ActionContract(name="issue_invoice", entity_id=invoice_id),),
    )
    flow = FlowSpec(
        flow_id="invoice-flow",
        title="Invoice flow",
        initial_states={"Billing::Invoice": "unpaid"},
        terminal_states={"Billing::Invoice": ("paid",)},
    )
    prov = Provenance(source_kind="code_ast", source_uri="src/orm_backfill.py", line_number=14)
    orm_write = ObservedFact(
        fact_id="f-orm-unqualified",
        kind="table_write",
        context="billing",
        subject="orm_backfill_worker",
        predicate="writes",
        target="postgres://invoices",
        provenance=prov,
    )
    verdict = validate_execution_traces(flow, (invoice_entity,), (), (orm_write,))
    assert not verdict.passed
    assert verdict.uninstrumented_writes == ("orm_backfill_worker",)


def test_substring_source_uri_bypass_is_rejected() -> None:
    order_entity = EntitySpec(
        entity_id=ORDER_ID,
        owner="checkout-team",
        primary_store="orders_table",
        states=("pending", "paid"),
        actions=(ActionContract(name="pay", entity_id=ORDER_ID),),
    )
    prov = Provenance(source_kind="code_ast", source_uri="checkout-api/payment_sneak.py", line_number=9)
    sneak_fact = ObservedFact(
        fact_id="f-sneak",
        kind="table_write",
        context="checkout",
        subject="svc:checkout-api",
        predicate="writes",
        target="orders_table",
        metadata={"function": "sneak_write"},
        provenance=prov,
    )
    verdict = validate_execution_traces(_order_flow(), (order_entity,), (), (sneak_fact,))
    assert not verdict.passed
    assert verdict.uninstrumented_writes == ("svc:checkout-api:sneak_write",)


def test_trace_validator_enforces_invariants_terminal_and_empty_corr_id() -> None:
    open_entity = EntitySpec(
        entity_id=ORDER_ID,
        owner="checkout-team",
        states=("pending", "paid", "broken"),
    )
    flow_with_inv = FlowSpec(
        flow_id="inv-flow",
        title="Invariant flow",
        initial_states={"Checkout::Order": "pending"},
        terminal_states={"Checkout::Order": ("paid",)},
        invariants=("Checkout::Order != broken",),
    )
    bad_inv_trace = (
        TraceEvent(
            index=0,
            timestamp="2026-01-01T00:00:00Z",
            actor="api_gateway",
            operation="break",
            entity_states={"Checkout::Order": "broken"},
        ),
    )
    verdict = validate_execution_traces(flow_with_inv, (open_entity,), (bad_inv_trace,))
    assert not verdict.passed
    assert verdict.reason is not None and "invariant violated" in verdict.reason

    dup_empty_corr = (
        TraceEvent(
            index=0,
            timestamp="2026-01-01T00:00:00Z",
            actor="api_gateway",
            operation="pay_order",
            entity_states={"Checkout::Order": "paid"},
            correlation_id="",
        ),
        TraceEvent(
            index=1,
            timestamp="2026-01-01T00:00:01Z",
            actor="api_gateway",
            operation="pay_order",
            entity_states={"Checkout::Order": "paid"},
            correlation_id="",
        ),
    )
    dup_verdict = validate_execution_traces(_order_flow(), (_order_entity(),), (dup_empty_corr,))
    assert not dup_verdict.passed
    assert dup_verdict.reason is not None and "duplicate non-idempotent" in dup_verdict.reason


def test_trace_validator_handles_shared_action_names_and_ordering() -> None:
    invoice_id = ScopedEntityId("billing", "Invoice", "Billing")
    ent_a = EntitySpec(
        entity_id=ORDER_ID,
        owner="checkout",
        states=("pending", "paid"),
        actions=(ActionContract(name="pay", entity_id=ORDER_ID, allowed_callers=("checkout_gw",)),),
    )
    ent_b = EntitySpec(
        entity_id=invoice_id,
        owner="billing",
        states=("unpaid", "paid"),
        actions=(ActionContract(name="pay", entity_id=invoice_id, allowed_callers=("billing_gw",)),),
    )
    flow = FlowSpec(
        flow_id="shared-action-flow",
        title="Shared action name",
        initial_states={"Checkout::Order": "pending", "Billing::Invoice": "unpaid"},
        terminal_states={"Checkout::Order": ("paid",), "Billing::Invoice": ("paid",)},
    )
    ok_trace = (
        TraceEvent(index=0, timestamp="2026-01-01T00:00:00Z", actor="checkout_gw", operation="pay", entity_states={"Checkout::Order": "paid"}),
        TraceEvent(index=1, timestamp="2026-01-01T00:00:01Z", actor="billing_gw", operation="pay", entity_states={"Billing::Invoice": "paid"}),
    )
    assert validate_execution_traces(flow, (ent_a, ent_b), (ok_trace,)).passed

    non_mono = (
        TraceEvent(index=1, timestamp="2026-01-01T00:00:05Z", actor="checkout_gw", operation="pay", entity_states={"Checkout::Order": "paid"}),
        TraceEvent(index=1, timestamp="2026-01-01T00:00:06Z", actor="billing_gw", operation="pay", entity_states={"Billing::Invoice": "paid"}),
    )
    bad_idx = validate_execution_traces(flow, (ent_a, ent_b), (non_mono,))
    assert not bad_idx.passed
    assert bad_idx.reason is not None and "non-monotonic" in bad_idx.reason

    bad_ts_trace = (
        TraceEvent(index=0, timestamp="2026-01-01T00:00:05Z", actor="checkout_gw", operation="pay", entity_states={"Checkout::Order": "paid"}),
        TraceEvent(index=1, timestamp="2026-01-01T00:00:01Z", actor="billing_gw", operation="pay", entity_states={"Billing::Invoice": "paid"}),
    )
    bad_ts = validate_execution_traces(flow, (ent_a, ent_b), (bad_ts_trace,))
    assert not bad_ts.passed
    assert bad_ts.reason is not None and "decreasing event timestamp" in bad_ts.reason
