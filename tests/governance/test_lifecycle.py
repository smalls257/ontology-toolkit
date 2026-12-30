"""Tests for proposal staging, ratification with proof, and TTL expiration."""

from ontology_toolkit.domain import Err, Ok, Proposal, Provenance, RatificationProof
from ontology_toolkit.governance import ratify_proposal, stage_proposal, supersede_proposal, sweep_expired_proposals


def _make_proposal(
    proposal_id: str,
    status: str = "proposed",
    ttl_days: int = 21,
) -> Proposal:
    return Proposal(
        proposal_id=proposal_id,
        status=status,  # type: ignore[arg-type]
        context="identity",
        proposal_kind="entity",
        target_name="Tenant",
        payload={"name": "Tenant"},
        provenance=Provenance(source_kind="code_ast", source_uri="identity/tenant.py"),
        ttl_days=ttl_days,
    )


def test_stage_proposal_appends_and_replaces_without_mutation() -> None:
    p1 = _make_proposal("prop-1")
    initial = [p1]
    p2 = _make_proposal("prop-2")
    staged = stage_proposal(initial, p2)
    assert len(initial) == 1
    assert [p.proposal_id for p in staged] == ["prop-1", "prop-2"]

    p1_updated = _make_proposal("prop-1", ttl_days=14)
    replaced = stage_proposal(staged, p1_updated)
    assert len(replaced) == 2
    assert replaced[0].ttl_days == 14


def test_ratify_proposal_success_and_error_modes() -> None:
    p1 = _make_proposal("prop-1", status="assumption")
    proof = RatificationProof(
        policy="adr-004",
        actor="alice@example.com",
        evidence_uri="docs/adr/004.md",
        ratified_at="2026-12-29T00:00:00Z",
    )

    missing = ratify_proposal((p1,), "prop-missing", proof)
    assert isinstance(missing, Err)
    assert missing.code == "proposal_not_found"

    bad_proof = RatificationProof(policy="", actor="alice", evidence_uri="x", ratified_at="now")
    invalid = ratify_proposal((p1,), "prop-1", bad_proof)
    assert isinstance(invalid, Err)
    assert invalid.code == "invalid_ratification_proof"

    ratified = ratify_proposal((p1,), "prop-1", proof)
    assert isinstance(ratified, Ok)
    assert ratified.value[0].status == "ratified"
    assert ratified.value[0].ratification == proof


def test_sweep_expired_proposals_respects_status_and_ttl() -> None:
    p_assumption = _make_proposal("p1", status="assumption", ttl_days=7)
    p_proposed = _make_proposal("p2", status="proposed", ttl_days=21)
    p_ratified = _make_proposal("p3", status="ratified", ttl_days=7)

    active, expired = sweep_expired_proposals(
        (p_assumption, p_proposed, p_ratified),
        {"p1": 7, "p2": 10, "p3": 99},
    )
    assert [p.proposal_id for p in active] == ["p2", "p3"]
    assert [p.proposal_id for p in expired] == ["p1"]


def test_supersede_proposal_preserves_bitemporal_history() -> None:
    p_old = _make_proposal("prop-1", status="ratified")
    p_new = _make_proposal("prop-2", status="ratified")

    missing = supersede_proposal((p_old,), "prop-missing", p_new)
    assert isinstance(missing, Err)
    assert missing.code == "proposal_not_found"

    same_id = supersede_proposal((p_old,), "prop-1", _make_proposal("prop-1", status="ratified"))
    assert isinstance(same_id, Err)
    assert same_id.code == "invalid_supersession"

    superseded = supersede_proposal((p_old,), "prop-1", p_new)
    assert isinstance(superseded, Ok)
    assert len(superseded.value) == 2
    assert superseded.value[0].proposal_id == "prop-1"
    assert superseded.value[0].status == "superseded"
    assert superseded.value[0].superseded_by == "prop-2"
    assert superseded.value[1].proposal_id == "prop-2"
    assert superseded.value[1].status == "ratified"
