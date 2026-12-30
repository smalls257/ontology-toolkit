"""Tests for incremental git-diff scanning and TBox-constrained LLM extraction."""

from __future__ import annotations

import json
import subprocess
from pathlib import Path

import pytest

from ontology_toolkit.domain.identifiers import ScopedEntityId
from ontology_toolkit.domain.models import BoundedContextTBox, EntitySpec
from ontology_toolkit.domain.result import Err, Ok
from ontology_toolkit.extractors import (
    build_http_completion_fn,
    extract_unstructured_proposals,
    scan_repositories_incremental,
)


def _git(repo: Path, *args: str) -> str:
    proc = subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True, check=True)
    return proc.stdout.strip()


def test_incremental_git_diff_rescan_only_changed_file(tmp_path: Path) -> None:
    repo = tmp_path / "orders-svc"
    repo.mkdir()
    _git(repo, "init")
    _git(repo, "config", "user.email", "test@example.com")
    _git(repo, "config", "user.name", "Test User")

    unchanged = repo / "unchanged.py"
    unchanged.write_text("class StableRepo:\n    pass\n", encoding="utf-8")
    mutable = repo / "mutable.py"
    mutable.write_text("def old_fn():\n    return 'SELECT id FROM orders'\n", encoding="utf-8")
    _git(repo, "add", ".")
    _git(repo, "commit", "-m", "initial")

    first_res = scan_repositories_incremental([repo], declared_repos=["orders-svc"])
    assert isinstance(first_res, Ok)
    first_facts, _, first_cov, first_shas = first_res.value
    assert first_cov.state == "complete"
    sha1 = first_shas["orders-svc"]
    assert sha1

    mutable.write_text("def new_fn():\n    return 'INSERT INTO order_events VALUES (1)'\n", encoding="utf-8")
    _git(repo, "add", "mutable.py")
    _git(repo, "commit", "-m", "update mutable only")

    second_res = scan_repositories_incremental(
        [repo],
        previous_facts=first_facts,
        previous_shas=first_shas,
        declared_repos=["orders-svc"],
    )
    assert isinstance(second_res, Ok)
    second_facts, _, _, second_shas = second_res.value
    sha2 = second_shas["orders-svc"]
    assert sha2 != sha1

    stable_facts = [f for f in second_facts if f.provenance.source_uri.endswith("unchanged.py")]
    assert len(stable_facts) == 1
    assert stable_facts[0].target == "StableRepo"
    assert stable_facts[0].provenance.git_sha == sha1

    updated_facts = [f for f in second_facts if f.provenance.source_uri.endswith("mutable.py")]
    assert {f.target for f in updated_facts} == {"new_fn", "postgres://order_events"}
    assert all(f.provenance.git_sha == sha2 for f in updated_facts)


def test_incremental_git_diff_monorepo_subdirectory(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monorepo_root = tmp_path / "monorepo"
    monorepo_root.mkdir()
    _git(monorepo_root, "init")
    _git(monorepo_root, "config", "user.email", "test@example.com")
    _git(monorepo_root, "config", "user.name", "Test User")

    billing_dir = monorepo_root / "services" / "billing-api"
    (billing_dir / "src").mkdir(parents=True)
    other_dir = monorepo_root / "services" / "other-svc"
    other_dir.mkdir(parents=True)

    keep_file = billing_dir / "src" / "keep.py"
    keep_file.write_text("class KeepRepo:\n    pass\n", encoding="utf-8")
    modify_file = billing_dir / "src" / "modify.py"
    modify_file.write_text("def old_billing():\n    return 'SELECT id FROM old_invoices'\n", encoding="utf-8")
    delete_file = billing_dir / "src" / "delete_me.py"
    delete_file.write_text("class DeletedBilling:\n    pass\n", encoding="utf-8")
    other_file = other_dir / "other.py"
    other_file.write_text("class OtherService:\n    pass\n", encoding="utf-8")
    _git(monorepo_root, "add", ".")
    _git(monorepo_root, "commit", "-m", "initial monorepo commit")

    monkeypatch.chdir(monorepo_root)
    rel_billing = Path("services/billing-api")
    first_res = scan_repositories_incremental([rel_billing], declared_repos=["billing-api"])
    assert isinstance(first_res, Ok)
    first_facts, _, first_cov, first_shas = first_res.value
    assert first_cov.state == "complete"
    sha1 = first_shas["billing-api"]
    assert all(Path(f.provenance.source_uri) == Path(f.provenance.source_uri).resolve() for f in first_facts)

    delete_file.unlink()
    modify_file.write_text("def new_billing():\n    return 'INSERT INTO new_invoices VALUES (1)'\n", encoding="utf-8")
    other_file.write_text("class OtherServiceV2:\n    pass\n", encoding="utf-8")
    _git(monorepo_root, "add", "-A")
    _git(monorepo_root, "commit", "-m", "update billing and sibling")

    resolved_billing = billing_dir.resolve()
    second_res_abs = scan_repositories_incremental(
        [resolved_billing],
        previous_facts=first_facts,
        previous_shas=first_shas,
        declared_repos=["billing-api"],
    )
    second_res_rel = scan_repositories_incremental(
        [rel_billing],
        previous_facts=first_facts,
        previous_shas=first_shas,
        declared_repos=["billing-api"],
    )
    assert isinstance(second_res_abs, Ok)
    assert isinstance(second_res_rel, Ok)
    assert second_res_abs.value == second_res_rel.value

    second_facts, _, _, second_shas = second_res_abs.value
    sha2 = second_shas["billing-api"]
    assert sha2 != sha1

    assert not any("delete_me.py" in f.provenance.source_uri or f.target == "DeletedBilling" for f in second_facts)
    assert not any("OtherService" in f.target for f in second_facts)

    keep_facts = [f for f in second_facts if f.provenance.source_uri.endswith("keep.py")]
    assert len(keep_facts) == 1
    assert keep_facts[0].target == "KeepRepo"
    assert keep_facts[0].provenance.git_sha == sha1

    mod_facts = [f for f in second_facts if f.provenance.source_uri.endswith("modify.py")]
    assert {f.target for f in mod_facts} == {"new_billing", "postgres://new_invoices"}
    assert all(f.provenance.git_sha == sha2 for f in mod_facts)


def test_build_http_completion_fn_requires_env_config(monkeypatch: object) -> None:
    monkeypatch.delenv("ONTOLOGY_LLM_BASE_URL", raising=False)  # type: ignore[attr-defined]
    monkeypatch.delenv("ONTOLOGY_LLM_API_KEY", raising=False)  # type: ignore[attr-defined]
    monkeypatch.delenv("ONTOLOGY_LLM_MODEL", raising=False)  # type: ignore[attr-defined]
    res = build_http_completion_fn()
    assert isinstance(res, Err)
    assert res.code == "llm_not_configured"


def test_extract_unstructured_proposals_verifies_tbox_and_quotes() -> None:
    tboxes = (
        BoundedContextTBox(
            context="orders",
            display_name="Orders",
            owner="orders-svc",
            entities=(EntitySpec(entity_id=ScopedEntityId(context="orders", name="Order"), owner="orders-svc"),),
        ),
    )
    source_text = "In Slack: Orders::Order must never be deleted after shipment."
    llm_payload = json.dumps([
        {
            "proposal_kind": "invariant",
            "target_context": "orders",
            "target_entity": "Order",
            "verbatim_quote": "Orders::Order must never be deleted after shipment.",
            "payload": {"rule": "immutable after shipment"},
        },
        {
            "proposal_kind": "invariant",
            "target_context": "orders",
            "target_entity": "Order",
            "verbatim_quote": "This quote was hallucinated by the model.",
            "payload": {},
        },
        {
            "proposal_kind": "invariant",
            "target_context": "billing",
            "target_entity": "GhostEntity",
            "verbatim_quote": "Orders::Order must never be deleted",
            "payload": {},
        },
    ])

    res = extract_unstructured_proposals(
        source_uri="slack://orders/123",
        text=source_text,
        tboxes=tboxes,
        source_kind="unstructured",
        completion_fn=lambda _sys, _usr: Ok(llm_payload),
    )
    assert isinstance(res, Ok)
    assert len(res.value) == 1
    prop = res.value[0]
    assert prop.status == "assumption"
    assert prop.provenance.authority_tier == 0.60
    assert prop.target_name == "Orders::Order"

    adr_res = extract_unstructured_proposals(
        source_uri="docs/adr/001.md",
        text=source_text,
        tboxes=tboxes,
        source_kind="adr",
        completion_fn=lambda _sys, _usr: Ok(llm_payload),
    )
    assert isinstance(adr_res, Ok)
    assert len(adr_res.value) == 1
    assert adr_res.value[0].status == "proposed"
    assert adr_res.value[0].provenance.authority_tier == 0.75
