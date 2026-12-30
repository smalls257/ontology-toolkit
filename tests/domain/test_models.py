from __future__ import annotations

from ontology_toolkit.domain import (
    ActionContract,
    BoundedContextTBox,
    CoverageStatus,
    EntitySpec,
    Err,
    FlowSpec,
    FlowStep,
    InvariantSpec,
    Ok,
    Proposal,
    Provenance,
    RatificationProof,
    ScopedEntityId,
    StateTransition,
)


def test_scoped_entity_id_parses_valid_context_and_name() -> None:
    parsed = ScopedEntityId.parse("Billing::Invoice")
    match parsed:
        case Ok(entity_id):
            assert entity_id.context == "billing"
            assert entity_id.display_context == "Billing"
            assert entity_id.name == "Invoice"
            assert entity_id.canonical == "Billing::Invoice"
        case Err(error=msg):
            raise AssertionError(f"unexpected error: {msg}")


def test_scoped_entity_id_rejects_unscoped_global_names() -> None:
    unscoped = ScopedEntityId.parse("Account")
    match unscoped:
        case Ok():
            raise AssertionError("global unscoped entity names must be rejected")
        case Err(code=error_code):
            assert error_code == "unscoped_entity_id"


def test_distinct_bounded_contexts_keep_polysemous_entities_separate() -> None:
    identity_acct = ScopedEntityId(context="identity", name="Account", display_context="Identity")
    billing_acct = ScopedEntityId(context="billing", name="Account", display_context="Billing")
    assert identity_acct != billing_acct
    assert str(identity_acct) == "Identity::Account"
    assert str(billing_acct) == "Billing::Account"


def test_entity_and_flow_models_construct_immutably() -> None:
    inv_id = ScopedEntityId(context="billing", name="Invoice", display_context="Billing")
    void_action = ActionContract(
        name="void_invoice",
        entity_id=inv_id,
        preconditions=("status == 'issued'", "settled_cents == 0"),
        postconditions=("status == 'void'",),
        allowed_callers=("svc:billing-api",),
        idempotent=True,
    )
    invoice = EntitySpec(
        entity_id=inv_id,
        owner="@billing-core",
        scoped_aliases=("Bill", "TaxInvoice"),
        primary_store="postgres://billing.invoices",
        sole_writer="svc:billing-api",
        sole_reader="svc:billing-api",
        states=("draft", "issued", "paid", "void"),
        transitions=(StateTransition("draft", "issued", "issue_invoice"),),
        invariants=(InvariantSpec("INV-BIL-01", "total_cents immutable once issued", "ADR-014"),),
        actions=(void_action,),
    )
    flow = FlowSpec(
        flow_id="checkout-settlement",
        title="Order to Invoice Settlement",
        initial_states={"Billing::Invoice": "draft"},
        terminal_states={"Billing::Invoice": ("paid", "void")},
        steps=(FlowStep(step_id="s1", kind="set_state", actor="svc:billing-api", entity_id=inv_id, to_state="issued"),),
    )
    tbox = BoundedContextTBox(context="billing", display_name="Billing", owner="@billing-core", entities=(invoice,), flows=(flow,))
    assert tbox.entities[0].actions[0].idempotent is True
    assert tbox.flows[0].steps[0].to_state == "issued"


def test_proposal_and_coverage_status_preserve_sensor_metadata() -> None:
    prov = Provenance(source_kind="adr", source_uri="docs/adr/014.md", authority_tier=0.9)
    proof = RatificationProof(policy="vela:grill", actor="@architect", evidence_uri="session://1", ratified_at="2026-12-29T18:00:00Z")
    prop = Proposal(
        proposal_id="prop-1",
        status="ratified",
        context="billing",
        proposal_kind="entity",
        target_name="CreditNote",
        payload={"owner": "@billing-core"},
        provenance=prov,
        ratification=proof,
    )
    cov = CoverageStatus(state="partial", indexed_repos=("billing-api",), unindexed_repos=("legacy-mailer",))
    assert prop.ratification is not None and prop.ratification.policy == "vela:grill"
    assert cov.unindexed_repos == ("legacy-mailer",)
