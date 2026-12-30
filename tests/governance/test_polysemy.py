"""Tests for bounded-context polysemy collision detection and draft TBox bootstrapping."""

from ontology_toolkit.domain import BoundedContextTBox, EntitySpec, ObservedFact, Provenance, ScopedEntityId
from ontology_toolkit.governance import bootstrap_draft_tboxes, detect_polysemy_collisions


def _prov(uri: str = "src/app.py") -> Provenance:
    return Provenance(source_kind="code_ast", source_uri=uri)


def test_detect_polysemy_collisions_across_observed_contexts() -> None:
    observed = (
        ObservedFact("f1", "symbol", "billing", "svc:billing-api", "defines", "Account", _prov("billing/account.py")),
        ObservedFact("f2", "symbol", "identity", "svc:identity-api", "defines", "account", _prov("identity/account.py")),
        ObservedFact("f3", "symbol", "orders", "svc:orders-api", "defines", "Invoice", _prov("orders/invoice.py")),
    )
    collisions = detect_polysemy_collisions(observed)
    assert len(collisions) == 1
    collision = collisions[0]
    assert collision.raw_term.lower() == "account"
    assert collision.contexts == ("billing", "identity")
    assert ScopedEntityId("billing", "Account") in collision.candidates
    assert ScopedEntityId("identity", "account") in collision.candidates
    assert "bounded context" in collision.recommendation.lower()


def test_detect_polysemy_collisions_with_existing_tbox_aliases() -> None:
    identity_tbox = BoundedContextTBox(
        context="identity",
        display_name="Identity",
        owner="identity-team",
        entities=(
            EntitySpec(
                entity_id=ScopedEntityId("identity", "Tenant"),
                owner="identity-team",
                scoped_aliases=("Account", "Org"),
            ),
        ),
    )
    observed = (
        ObservedFact("f1", "symbol", "billing", "svc:billing-api", "defines", "Account", _prov()),
    )
    collisions = detect_polysemy_collisions(observed, existing_tboxes=(identity_tbox,))
    assert len(collisions) == 1
    assert collisions[0].contexts == ("billing", "identity")
    assert ScopedEntityId("identity", "Tenant") in collisions[0].candidates
    assert ScopedEntityId("billing", "Account") in collisions[0].candidates


def test_bootstrap_draft_tboxes_keeps_homonyms_distinct() -> None:
    observed = (
        ObservedFact("f1", "symbol", "billing", "svc:billing-api", "defines", "Account", _prov("billing/account.py")),
        ObservedFact(
            "f2",
            "table_ddl",
            "billing",
            "svc:billing-api",
            "owns_table",
            "postgres://billing.accounts",
            _prov("billing/schema.sql"),
        ),
        ObservedFact("f3", "symbol", "billing", "svc:billing-api", "defines", "calculate_tax", _prov("billing/tax.py")),
        ObservedFact("f4", "symbol", "identity", "svc:identity-api", "defines", "Account", _prov("identity/account.py")),
        ObservedFact("f5", "symbol", "identity", "svc:identity-api", "defines", "", _prov("identity/empty.py")),
        ObservedFact("f6", "table_read", "orders", "svc:orders-svc", "reads", "billing.accounts", _prov("orders/repo.py")),
    )
    tboxes = bootstrap_draft_tboxes(observed)
    assert [t.context for t in tboxes] == ["billing", "identity"]
    billing, identity = tboxes
    assert [e.entity_id for e in billing.entities] == [
        ScopedEntityId("billing", "Account"),
        ScopedEntityId("billing", "accounts"),
    ]
    assert billing.entities[1].primary_store == "postgres://billing.accounts"
    assert billing.entities[0].implemented_by == ("billing/account.py",)
    assert [e.entity_id for e in identity.entities] == [ScopedEntityId("identity", "Account")]
