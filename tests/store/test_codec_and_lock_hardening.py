"""Regression tests for defensive YAML/JSONL codec validation and lock-free reads."""

from __future__ import annotations

from pathlib import Path

import pytest

from ontology_toolkit.store import OntologyWorkspace, workspace_lock
from ontology_toolkit.store.codec_evidence import decode_coverage, decode_observed_fact
from ontology_toolkit.store.codec_governance import decode_drift_alert, decode_proposal


def _write_tbox_yaml(ws: OntologyWorkspace, body: str) -> None:
    tbox_dir = ws.ontology_dir / "tbox"
    tbox_dir.mkdir(parents=True, exist_ok=True)
    (tbox_dir / "billing.yaml").write_text(body, encoding="utf-8")


def test_tbox_null_sequence_fields_decode_as_empty_tuples(tmp_path: Path) -> None:
    ws = OntologyWorkspace(tmp_path)
    ws.init_workspace()
    _write_tbox_yaml(
        ws,
        """
context: billing
display_name: Billing
owner: billing-team
entities:
  - entity_id: billing::Invoice
    owner: billing-team
    states:
    transitions:
    invariants:
    actions:
    scoped_aliases:
    disjoint_from:
    implemented_by:
edges:
flows:
""",
    )
    res = ws.load_all_tboxes()
    assert res.is_ok
    assert len(res.value) == 1
    entity = res.value[0].entities[0]
    assert entity.states == ()
    assert entity.transitions == ()
    assert entity.invariants == ()
    assert entity.actions == ()
    assert res.value[0].edges == ()
    assert res.value[0].flows == ()


@pytest.mark.parametrize(
    ("yaml_body", "expected_code"),
    [
        ('"just a string"\n', "invalid_tbox"),
        (
            """
context: billing
display_name: Billing
owner: billing-team
entities:
  - entity_id: billing::Invoice
    owner: billing-team
    states: "not-a-list"
""",
            "invalid_yaml_schema",
        ),
        (
            """
context: billing
display_name: Billing
owner: billing-team
entities:
  - entity_id: billing::Invoice
    owner: billing-team
    invariants: ["amount > 0"]
""",
            "invalid_yaml_schema",
        ),
        (
            """
context: billing
display_name: Billing
owner: billing-team
entities:
  - entity_id: billing::Invoice
    owner: billing-team
    transitions: ["a -> b"]
""",
            "invalid_yaml_schema",
        ),
        (
            """
context: billing
display_name: Billing
owner: billing-team
entities:
  - entity_id: billing::Invoice
    owner: billing-team
    actions: [123]
""",
            "invalid_action",
        ),
        (
            """
context: billing
display_name: Billing
owner: billing-team
edges: ["e1"]
""",
            "invalid_edge",
        ),
        (
            """
context: billing
display_name: Billing
owner: billing-team
flows: ["f1"]
""",
            "invalid_flow",
        ),
    ],
)
def test_malformed_hand_edited_tbox_yaml_returns_clean_err(
    tmp_path: Path,
    yaml_body: str,
    expected_code: str,
) -> None:
    ws = OntologyWorkspace(tmp_path)
    ws.init_workspace()
    _write_tbox_yaml(ws, yaml_body)
    res = ws.load_all_tboxes()
    assert not res.is_ok
    assert res.code == expected_code


def test_governance_and_evidence_decoders_reject_malformed_inputs_cleanly() -> None:
    assert not decode_proposal("scalar").is_ok
    assert not decode_proposal({"proposal_id": "p1"}).is_ok
    assert not decode_drift_alert(["list"]).is_ok
    assert not decode_drift_alert({"alert_id": "a1"}).is_ok
    assert not decode_observed_fact(123).is_ok
    assert not decode_observed_fact({"fact_id": "f1"}).is_ok
    assert not decode_coverage("partial").is_ok
    cov_bad_seq = decode_coverage({"state": "partial", "indexed_repos": "repo-a"})
    assert not cov_bad_seq.is_ok
    assert cov_bad_seq.code == "invalid_yaml_schema"


def test_reads_and_default_lock_on_uninitialized_dir_create_no_dot_ontology(tmp_path: Path) -> None:
    ws = OntologyWorkspace(tmp_path)
    assert not ws.is_initialized()

    assert ws.load_all_tboxes().is_ok
    assert ws.load_observed_facts().is_ok
    assert ws.load_proposals().is_ok
    assert ws.load_drift_alerts().is_ok
    assert not ws.load_coverage().is_ok
    assert ws.load_repo_shas().is_ok
    assert ws.load_regression_traces().is_ok

    with workspace_lock(ws.ontology_dir):
        pass

    assert not ws.ontology_dir.exists()
    assert not (ws.ontology_dir / ".lock").exists()

    assert ws.init_workspace().is_ok
    assert ws.is_initialized()
