"""Tests for ADR Markdown proposal extraction and multi-repo scanner."""

from __future__ import annotations

from pathlib import Path

from ontology_toolkit.domain.result import Ok
from ontology_toolkit.extractors import extract_adr_proposals, scan_repositories
from ontology_toolkit.extractors._walk import derive_context_slug


def test_extract_adr_proposals_accepted_vs_draft(tmp_path: Path) -> None:
    accepted_adr = tmp_path / "ADR-014-order-ownership.md"
    accepted_adr.write_text(
        "\n".join([
            "# ADR-014: Order Table Ownership",
            "Status: Accepted",
            "",
            "Orders::Order is owned exclusively by orders-svc.",
            "- Billing::Invoice MUST NOT query Orders::Order tables directly.",
            "- Orders::Order MUST emit OrderPlaced on confirmation.",
        ]),
        encoding="utf-8",
    )
    proposals = extract_adr_proposals(accepted_adr, context="orders")
    assert all(p.status == "proposed" for p in proposals)
    assert all(p.provenance.authority_tier == 0.90 for p in proposals)

    entities = [p for p in proposals if p.proposal_kind == "entity"]
    assert {e.target_name for e in entities} == {"Orders::Order", "Billing::Invoice"}

    invariants = [p for p in proposals if p.proposal_kind == "invariant"]
    assert len(invariants) == 2
    assert "MUST NOT query Orders::Order" in invariants[0].provenance.verbatim_quote

    draft_adr = tmp_path / "ADR-015-draft.md"
    draft_adr.write_text("# ADR-015: Draft\nStatus: Draft\nOrders::Shipment MUST have a carrier.\n", encoding="utf-8")
    draft_props = extract_adr_proposals(draft_adr, context="orders")
    assert all(p.provenance.authority_tier == 0.65 for p in draft_props)
    assert all(p.status == "proposed" for p in draft_props)


def test_scan_repositories_complete_and_partial_coverage(tmp_path: Path) -> None:
    orders_repo = tmp_path / "orders-svc"
    (orders_repo / "src").mkdir(parents=True)
    (orders_repo / "docs" / "adr").mkdir(parents=True)
    (orders_repo / "node_modules").mkdir()

    (orders_repo / "src" / "app.py").write_text(
        "class OrderHandler:\n    def create(self):\n        return 'INSERT INTO orders VALUES (1)'\n",
        encoding="utf-8",
    )
    (orders_repo / "node_modules" / "ignored.ts").write_text("export class Ignored {}\n", encoding="utf-8")
    (orders_repo / "docs" / "adr" / "ADR-001.md").write_text(
        "# ADR-001: Orders\nStatus: Accepted\nOrders::Order MUST be persisted.\n",
        encoding="utf-8",
    )

    billing_repo = tmp_path / "billing-svc"
    billing_repo.mkdir()
    (billing_repo / "schema.sql").write_text("CREATE TABLE invoices (id INT);\n", encoding="utf-8")

    complete_res = scan_repositories([orders_repo, billing_repo], declared_repos=["orders-svc", "billing-svc"])
    assert isinstance(complete_res, Ok)
    facts, proposals, coverage = complete_res.value
    assert coverage.state == "complete"
    assert coverage.indexed_repos == ("orders-svc", "billing-svc")
    assert coverage.unindexed_repos == ()
    assert any(f.context == "orders" and f.kind == "table_write" for f in facts)
    assert any(f.context == "billing" and f.kind == "table_ddl" for f in facts)
    assert not any(f.target == "Ignored" for f in facts)
    assert len(proposals) >= 2

    partial_res = scan_repositories(
        [orders_repo, tmp_path / "missing-svc"],
        declared_repos=["orders-svc", "billing-svc", "missing-svc"],
    )
    assert isinstance(partial_res, Ok)
    _, _, partial_cov = partial_res.value
    assert partial_cov.state == "partial"
    assert partial_cov.indexed_repos == ("orders-svc",)
    assert set(partial_cov.unindexed_repos) == {"billing-svc", "missing-svc"}


def test_scan_repositories_records_openapi_parse_warning_in_coverage_note(tmp_path: Path) -> None:
    repo = tmp_path / "checkout-svc"
    repo.mkdir()
    (repo / "openapi.yaml").write_text("not_openapi:\n  - 1\n", encoding="utf-8")

    res = scan_repositories([repo], declared_repos=["checkout-svc"])
    assert isinstance(res, Ok)
    _, _, coverage = res.value
    assert coverage.state == "complete"
    assert "openapi.yaml" in coverage.note
    assert "openapi parse warning" in coverage.note


def test_derive_context_slug_and_corrupt_file_warning(tmp_path: Path) -> None:
    assert derive_context_slug("2026-billing") == "billing"
    assert derive_context_slug("billing_service") == "billing"
    assert derive_context_slug("my billing") == "my"
    assert derive_context_slug("acme.billing.api") == "acme"
    assert derive_context_slug("billing-svc") == "billing"
    assert derive_context_slug("identity-api") == "identity"
    assert derive_context_slug("checkout-svc") == "checkout"
    assert derive_context_slug("orders-svc") == "orders"
    assert derive_context_slug("csharp-checkout") == "csharp"
    assert derive_context_slug("ts-gateway") == "ts"
    assert derive_context_slug("py-billing") == "py"

    repo = tmp_path / "2026-billing"
    repo.mkdir()
    (repo / "corrupt.py").write_bytes(b"\xff\xfe\x00\x80")
    (repo / "valid.py").write_text("def ok():\n    return 'SELECT * FROM invoices'\n", encoding="utf-8")

    res = scan_repositories([repo], declared_repos=["2026-billing"])
    assert isinstance(res, Ok)
    facts, _, coverage = res.value
    assert any(f.context == "billing" and f.target == "postgres://invoices" for f in facts)
    assert "corrupt.py" in coverage.note
    assert "unreadable file skipped" in coverage.note
