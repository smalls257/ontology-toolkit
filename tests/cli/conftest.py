"""Shared fixtures for CLI tests using real domain objects and temporary workspaces."""

from __future__ import annotations

from pathlib import Path

import pytest

from ontology_toolkit.domain import (
    ActionContract,
    BoundedContextTBox,
    EntitySpec,
    FlowSpec,
    FlowStep,
    ObservedFact,
    Proposal,
    Provenance,
    RelationEdge,
    ScopedEntityId,
    StateTransition,
)
from ontology_toolkit.store import OntologyWorkspace


@pytest.fixture()
def seeded_workspace(tmp_path: Path) -> Path:
    """Create a workspace with normative Billing & Orders TBoxes, flows, and a staged proposal."""
    ws = OntologyWorkspace(tmp_path)
    assert ws.init_workspace("test-ws").is_ok
    invoice_id = ScopedEntityId(context="billing", name="Invoice", display_context="Billing")
    order_id = ScopedEntityId(context="orders", name="Order", display_context="Orders")

    safe_flow = FlowSpec(
        flow_id="invoice-pay-safe",
        title="Safe Invoice Payment",
        initial_states={"Billing::Invoice": "pending"},
        terminal_states={"Billing::Invoice": ("paid",)},
        invariants=('Billing::Invoice != "error"',),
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
        invariants=('Billing::Invoice != "corrupted"',),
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
                actions=(
                    ActionContract(
                        name="pay_invoice",
                        entity_id=invoice_id,
                        allowed_callers=("billing-api",),
                    ),
                ),
                implemented_by=("billing-api",),
            ),
        ),
        edges=(
            RelationEdge(
                subject="Billing::Invoice",
                predicate="bills_for",
                target="Orders::Order",
                context="billing",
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

    prop = Proposal(
        proposal_id="prop-001",
        status="proposed",
        context="billing",
        proposal_kind="entity",
        target_name="Billing::CreditMemo",
        payload={"summary": "Credit memo entity"},
        provenance=Provenance(source_kind="adr", source_uri="adr/001.md"),
    )
    assert ws.save_proposals([prop]).is_ok
    assert ws.save_observed_facts(
        [
            ObservedFact(
                fact_id="obs-1",
                kind="symbol",
                context="billing",
                subject="Invoice",
                predicate="defines",
                target="Billing::Invoice",
                provenance=Provenance(source_kind="code_ast", source_uri="billing/models.py"),
            )
        ]
    ).is_ok
    return tmp_path
