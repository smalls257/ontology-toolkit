"""Tests for ratified proposal materialization into canonical TBoxes."""

from ontology_toolkit.domain import (
    BoundedContextTBox,
    EntitySpec,
    Err,
    InvariantSpec,
    Ok,
    Proposal,
    Provenance,
    RatificationProof,
    ScopedEntityId,
)
from ontology_toolkit.governance import materialize_ratified_proposal


def _proof() -> RatificationProof:
    return RatificationProof(
        policy="adr-010",
        actor="arch@example.com",
        evidence_uri="docs/adr/010.md",
        ratified_at="2026-12-29T00:00:00Z",
    )


def _ratified_proposal(
    proposal_id: str,
    context: str,
    kind: str,
    target_name: str,
    payload: dict[str, object],
    status: str = "ratified",
) -> Proposal:
    return Proposal(
        proposal_id=proposal_id,
        status=status,  # type: ignore[arg-type]
        context=context,
        proposal_kind=kind,  # type: ignore[arg-type]
        target_name=target_name,
        payload=payload,
        provenance=Provenance(source_kind="adr", source_uri="docs/adr/010.md"),
        ratification=_proof() if status == "ratified" else None,
    )


def test_materialize_rejects_unratified_proposal() -> None:
    prop = _ratified_proposal("p-1", "billing", "entity", "Invoice", {"owner": "billing-team"}, status="proposed")
    res = materialize_ratified_proposal((), prop)
    assert isinstance(res, Err)
    assert res.code == "proposal_not_ratified"


def test_materialize_ratified_entity_creates_and_updates_without_losing_fields() -> None:
    create_prop = _ratified_proposal(
        "p-entity-1",
        "billing",
        "entity",
        "Invoice",
        {
            "owner": "billing-team",
            "primary_store": "postgres://billing.invoices",
            "sole_reader": "billing-api",
            "sole_writer": "billing-api",
            "states": ["draft", "issued", "paid"],
            "summary": "Customer billing invoice",
        },
    )
    created = materialize_ratified_proposal((), create_prop)
    assert isinstance(created, Ok)
    assert len(created.value) == 1
    invoice = created.value[0].entities[0]
    assert invoice.entity_id == ScopedEntityId("billing", "Invoice")
    assert invoice.primary_store == "postgres://billing.invoices"
    assert invoice.states == ("draft", "issued", "paid")

    update_prop = _ratified_proposal(
        "p-entity-2",
        "billing",
        "entity",
        "Invoice",
        {"states": ["draft", "issued", "paid", "void"]},
    )
    updated = materialize_ratified_proposal(created.value, update_prop)
    assert isinstance(updated, Ok)
    updated_invoice = updated.value[0].entities[0]
    assert updated_invoice.primary_store == "postgres://billing.invoices"
    assert updated_invoice.states == ("draft", "issued", "paid", "void")


def test_materialize_ratified_invariant_with_supersession() -> None:
    billing = BoundedContextTBox(
        context="billing",
        display_name="Billing",
        owner="billing-team",
        entities=(
            EntitySpec(
                entity_id=ScopedEntityId("billing", "Invoice"),
                owner="billing-team",
                invariants=(
                    InvariantSpec(id="INV-001", rule="amount > 0", adr_ref="ADR-001"),
                    InvariantSpec(id="INV-002", rule="currency == 'USD'", adr_ref="ADR-002"),
                ),
            ),
        ),
    )
    prop = _ratified_proposal(
        "p-inv-3",
        "billing",
        "invariant",
        "Billing::Invoice",
        {
            "id": "INV-003",
            "rule": "currency in {'USD', 'EUR'}",
            "adr_ref": "ADR-010",
            "supersedes_invariant_id": "INV-002",
        },
    )
    res = materialize_ratified_proposal((billing,), prop)
    assert isinstance(res, Ok)
    inv_ids = [inv.id for inv in res.value[0].entities[0].invariants]
    assert inv_ids == ["INV-001", "INV-003"]


def test_materialize_ratified_alias_and_disjoint_conflict() -> None:
    identity = BoundedContextTBox(
        context="identity",
        display_name="Identity",
        owner="identity-team",
        entities=(
            EntitySpec(
                entity_id=ScopedEntityId("identity", "Tenant"),
                owner="identity-team",
                disjoint_from=(ScopedEntityId("billing", "Account"),),
            ),
        ),
    )
    conflict_prop = _ratified_proposal("p-alias-bad", "identity", "alias", "Tenant", {"alias": "Account"})
    conflict_res = materialize_ratified_proposal((identity,), conflict_prop)
    assert isinstance(conflict_res, Err)
    assert conflict_res.code == "disjoint_alias_conflict"

    valid_prop = _ratified_proposal("p-alias-ok", "identity", "alias", "Tenant", {"alias": "Workspace"})
    valid_res = materialize_ratified_proposal((identity,), valid_prop)
    assert isinstance(valid_res, Ok)
    assert valid_res.value[0].entities[0].scoped_aliases == ("Workspace",)


def test_materialize_ratified_relation_adds_edge() -> None:
    billing = BoundedContextTBox(context="billing", display_name="Billing", owner="billing-team")
    prop = _ratified_proposal(
        "p-rel-1",
        "billing",
        "relation",
        "Invoice",
        {"subject": "Invoice", "predicate": "billed_to", "target": "Account", "cardinality": "N:1"},
    )
    res = materialize_ratified_proposal((billing,), prop)
    assert isinstance(res, Ok)
    edges = res.value[0].edges
    assert len(edges) == 1
    assert edges[0].subject == "Invoice"
    assert edges[0].predicate == "billed_to"
    assert edges[0].target == "Account"
    assert edges[0].cardinality == "N:1"


def test_materialize_rejects_ratified_status_without_proof() -> None:
    missing_proof = Proposal(
        proposal_id="p-no-proof",
        status="ratified",
        context="billing",
        proposal_kind="entity",
        target_name="Invoice",
        payload={"owner": "billing-team"},
        provenance=Provenance(source_kind="adr", source_uri="docs/adr/010.md"),
        ratification=None,
    )
    res = materialize_ratified_proposal((), missing_proof)
    assert isinstance(res, Err)
    assert res.code == "proposal_not_ratified"


def test_materialize_ratified_flow_adds_flow_spec() -> None:
    billing = BoundedContextTBox(context="billing", display_name="Billing", owner="billing-team")
    prop = _ratified_proposal(
        "p-flow-1",
        "billing",
        "flow",
        "FLOW-INVOICE-ISSUE",
        {
            "title": "Invoice Issuance Flow",
            "invariants": ["Amount must be positive", "Idempotent issuance"],
            "initial_states": {"Invoice": "draft"},
            "terminal_states": {"Invoice": ["issued", "void"]},
        },
    )
    res = materialize_ratified_proposal((billing,), prop)
    assert isinstance(res, Ok)
    flows = res.value[0].flows
    assert len(flows) == 1
    assert flows[0].flow_id == "FLOW-INVOICE-ISSUE"
    assert flows[0].title == "Invoice Issuance Flow"
    assert flows[0].status == "ratified"
    assert flows[0].invariants == ("Amount must be positive", "Idempotent issuance")
    assert flows[0].initial_states == {"Invoice": "draft"}
    assert flows[0].terminal_states == {"Invoice": ("issued", "void")}


def test_materialize_flow_decodes_and_preserves_steps_on_title_only_update() -> None:
    billing = BoundedContextTBox(context="billing", display_name="Billing", owner="billing-team")
    create_flow = _ratified_proposal(
        "p-flow-steps-1",
        "billing",
        "flow",
        "FLOW-INVOICE-PAY",
        {
            "title": "Invoice Payment",
            "initial_states": {"Invoice": "issued"},
            "terminal_states": {"Invoice": ["paid"]},
            "invariants": ["Idempotent charge"],
            "steps": [
                {
                    "step_id": "s1",
                    "kind": "set_state",
                    "actor": "billing-api",
                    "target": "Invoice",
                    "entity_id": "billing::Invoice",
                    "from_state": "issued",
                    "to_state": "paid",
                    "delivery": "exactly_once",
                    "idempotent": True,
                    "can_timeout": False,
                    "max_retries": 2,
                }
            ],
        },
    )
    created = materialize_ratified_proposal((billing,), create_flow)
    assert isinstance(created, Ok)
    flow = created.value[0].flows[0]
    assert len(flow.steps) == 1
    assert flow.steps[0].step_id == "s1"
    assert flow.steps[0].entity_id is not None
    assert flow.steps[0].entity_id.canonical == "billing::Invoice"
    assert flow.steps[0].max_retries == 2

    title_only = _ratified_proposal(
        "p-flow-steps-2",
        "billing",
        "flow",
        "FLOW-INVOICE-PAY",
        {"title": "Invoice Payment v2"},
    )
    updated = materialize_ratified_proposal(created.value, title_only)
    assert isinstance(updated, Ok)
    updated_flow = updated.value[0].flows[0]
    assert updated_flow.title == "Invoice Payment v2"
    assert updated_flow.steps == flow.steps
    assert updated_flow.initial_states == {"Invoice": "issued"}
    assert updated_flow.terminal_states == {"Invoice": ("paid",)}
    assert updated_flow.invariants == ("Idempotent charge",)


def test_materialize_flow_rejects_malformed_steps() -> None:
    bad_flow = _ratified_proposal(
        "p-flow-bad",
        "billing",
        "flow",
        "FLOW-BAD",
        {"steps": [{"step_id": "s1", "kind": "unknown_kind", "actor": "billing-api"}]},
    )
    res = materialize_ratified_proposal((), bad_flow)
    assert isinstance(res, Err)
    assert res.code == "invalid_proposal_payload"


def test_materialize_entity_rejects_disjoint_alias_and_relation_deduplicates() -> None:
    prop_bad = _ratified_proposal(
        "p-ent-bad",
        "identity",
        "entity",
        "Tenant",
        {"disjoint_from": ["billing::Account"], "scoped_aliases": ["account_id"]},
    )
    res_bad = materialize_ratified_proposal((), prop_bad)
    assert isinstance(res_bad, Err)
    assert res_bad.code == "disjoint_alias_conflict"

    prop_ok = _ratified_proposal(
        "p-ent-ok",
        "identity",
        "entity",
        "Tenant",
        {"disjoint_from": ["billing::Account"], "implemented_by": ["src/identity/tenant.py"]},
    )
    res_ok = materialize_ratified_proposal((), prop_ok)
    assert isinstance(res_ok, Ok)
    assert res_ok.value[0].entities[0].implemented_by == ("src/identity/tenant.py",)

    rel1 = _ratified_proposal(
        "p-rel-dup-1",
        "billing",
        "relation",
        "Invoice",
        {"subject": "Invoice", "predicate": "billed_to", "target": "Account"},
    )
    rel2 = _ratified_proposal(
        "p-rel-dup-2",
        "billing",
        "relation",
        "Invoice",
        {"subject": "Invoice", "predicate": "billed_to", "target": "Account"},
    )
    after_one = materialize_ratified_proposal(res_ok.value, rel1)
    assert isinstance(after_one, Ok)
    after_two = materialize_ratified_proposal(after_one.value, rel2)
    assert isinstance(after_two, Ok)
    billing_tb = next(tb for tb in after_two.value if tb.context == "billing")
    assert len(billing_tb.edges) == 1
