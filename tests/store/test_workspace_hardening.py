"""Tests for workspace_lock, transactional updates, repo_shas, and regression traces."""

from __future__ import annotations

import multiprocessing
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from ontology_toolkit.domain import DriftAlert, Err, Ok, Proposal, Provenance, Result, TraceEvent
from ontology_toolkit.store import OntologyWorkspace, workspace_lock


def _sample_provenance() -> Provenance:
    return Provenance(
        source_kind="code_ast",
        source_uri="src/billing/invoice.py",
        repo_name="billing-svc",
        git_sha="abc1234",
        line_number=42,
        authority_tier=1.0,
        verbatim_quote="class Invoice:",
        captured_at="2026-12-29T10:00:00Z",
    )


def _make_proposal(prop_id: str) -> Proposal:
    return Proposal(
        proposal_id=prop_id,
        status="pending",
        context="billing",
        proposal_kind="entity",
        target_name=f"Billing::{prop_id}",
        payload={"owner": "billing-team"},
        provenance=_sample_provenance(),
    )


def _process_append_proposals(workspace_root: str, worker_idx: int, count: int) -> None:
    ws = OntologyWorkspace(Path(workspace_root))
    for item_idx in range(count):
        prop_id = f"proc-{worker_idx}-{item_idx}"

        def _append(existing: tuple[Proposal, ...], pid: str = prop_id) -> Result[tuple[Proposal, ...]]:
            return Ok(existing + (_make_proposal(pid),))

        res = ws.update_proposals(_append)
        assert res.is_ok


def test_concurrent_threads_update_proposals_loses_zero_updates(tmp_path: Path) -> None:
    ws = OntologyWorkspace(tmp_path)
    assert ws.init_workspace().is_ok

    def _worker(worker_idx: int) -> None:
        for item_idx in range(5):
            prop_id = f"thr-{worker_idx}-{item_idx}"

            def _append(existing: tuple[Proposal, ...], pid: str = prop_id) -> Result[tuple[Proposal, ...]]:
                return Ok(existing + (_make_proposal(pid),))

            assert ws.update_proposals(_append).is_ok

    with ThreadPoolExecutor(max_workers=8) as pool:
        list(pool.map(_worker, range(8)))

    loaded = ws.load_proposals()
    assert loaded.is_ok
    ids = {p.proposal_id for p in loaded.value}
    assert len(loaded.value) == 40
    assert len(ids) == 40


def test_concurrent_processes_update_proposals_loses_zero_updates(tmp_path: Path) -> None:
    ws = OntologyWorkspace(tmp_path)
    assert ws.init_workspace().is_ok

    ctx = multiprocessing.get_context("spawn")
    procs = [
        ctx.Process(target=_process_append_proposals, args=(str(tmp_path), worker_idx, 5))
        for worker_idx in range(4)
    ]
    for proc in procs:
        proc.start()
    for proc in procs:
        proc.join(timeout=30)
        assert proc.exitcode == 0

    loaded = ws.load_proposals()
    assert loaded.is_ok
    ids = {p.proposal_id for p in loaded.value}
    assert len(loaded.value) == 20
    assert len(ids) == 20


def test_update_drift_alerts_round_trip_and_abort_on_err(tmp_path: Path) -> None:
    ws = OntologyWorkspace(tmp_path)
    assert ws.init_workspace().is_ok
    alert = DriftAlert(
        alert_id="drift-1",
        kind="boundary_sql_violation",
        severity="critical",
        rule_id="BOUND-01",
        context="billing",
        normative_rule="sole_writer == billing-worker",
        observed_detail="checkout-svc wrote to billing_db.invoices",
        remediation="Route writes through billing-api",
        provenance=_sample_provenance(),
    )
    res = ws.update_drift_alerts(lambda existing: Ok(existing + (alert,)))
    assert res.is_ok
    assert res.value == (alert,)

    aborted = ws.update_drift_alerts(lambda _existing: Err(error="abort mutation", code="aborted"))
    assert not aborted.is_ok
    assert aborted.code == "aborted"
    assert ws.load_drift_alerts().value == (alert,)


def test_repo_shas_round_trip_and_malformed_yaml_err(tmp_path: Path) -> None:
    ws = OntologyWorkspace(tmp_path)
    assert ws.init_workspace().is_ok

    empty = ws.load_repo_shas()
    assert empty.is_ok
    assert empty.value == {}

    shas = {"billing-svc": "abc1234", "ledger-svc": "def5678"}
    saved = ws.save_repo_shas(shas)
    assert saved.is_ok
    assert saved.value == ws.ontology_dir / "observed" / "repo_shas.yaml"

    loaded = ws.load_repo_shas()
    assert loaded.is_ok
    assert loaded.value == shas

    (ws.ontology_dir / "observed" / "repo_shas.yaml").write_text(":::\n  - [unclosed", encoding="utf-8")
    malformed = ws.load_repo_shas()
    assert not malformed.is_ok
    assert malformed.code == "yaml_read_error"


def test_regression_traces_round_trip_and_sorted_order(tmp_path: Path) -> None:
    ws = OntologyWorkspace(tmp_path)
    assert ws.init_workspace().is_ok
    assert ws.load_regression_traces().value == {}

    ev1 = TraceEvent(
        index=0,
        timestamp="2026-12-29T10:00:00Z",
        actor="billing-api",
        operation="issue_invoice",
        entity_states={"Billing::Invoice": "issued"},
        correlation_id="corr-1",
        code_location="src/billing/invoice.py:42",
    )
    ev2 = TraceEvent(
        index=1,
        timestamp="2026-12-29T10:00:01Z",
        actor="billing-worker",
        operation="mark_paid",
        entity_states={"Billing::Invoice": "paid"},
    )
    assert ws.save_regression_trace("z-flow", (ev1,)).is_ok
    assert ws.save_regression_trace("a-flow", (ev1, ev2)).is_ok

    loaded = ws.load_regression_traces()
    assert loaded.is_ok
    assert list(loaded.value.keys()) == ["a-flow", "z-flow"]
    assert loaded.value["a-flow"] == (ev1, ev2)
    assert loaded.value["z-flow"] == (ev1,)


def test_save_regression_trace_rejects_path_traversal(tmp_path: Path) -> None:
    ws = OntologyWorkspace(tmp_path)
    assert ws.init_workspace().is_ok
    for bad_name in ("../escape", "sub/dir", "sub\\dir", "", ".hidden", "bad name"):
        res = ws.save_regression_trace(bad_name, ())
        assert not res.is_ok
        assert res.code == "invalid_trace_name"


def test_load_regression_traces_fails_on_corrupt_jsonl(tmp_path: Path) -> None:
    ws = OntologyWorkspace(tmp_path)
    assert ws.init_workspace().is_ok
    (ws.ontology_dir / "traces" / "broken.jsonl").write_text("{not valid json\n", encoding="utf-8")

    res = ws.load_regression_traces()
    assert not res.is_ok
    assert res.code == "json_decode_error"


def test_nested_workspace_lock_is_reentrant_on_same_thread(tmp_path: Path) -> None:
    ws = OntologyWorkspace(tmp_path)
    assert ws.init_workspace().is_ok

    with workspace_lock(ws.ontology_dir):
        assert ws.save_proposals([_make_proposal("nested-1")]).is_ok
        with workspace_lock(ws.ontology_dir):
            updated = ws.update_proposals(lambda existing: Ok(existing + (_make_proposal("nested-2"),)))
            assert updated.is_ok

    loaded = ws.load_proposals()
    assert loaded.is_ok
    assert [p.proposal_id for p in loaded.value] == ["nested-1", "nested-2"]
