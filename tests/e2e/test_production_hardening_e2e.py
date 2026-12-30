"""Wave-5 Production-Hardening End-to-End Test Suite.

Exercises all 4 Wave-4 production pillars together with zero mocks:
1. Polyglot tree-sitter AST/ORM extraction + <50ms contract linting.
2. Incremental git-diff repository scanning with prune/add/update.
3. Real TLC 2.19 subprocess model checking + vacuity mutant kill.
4. LLM quote-guard extraction, bitemporal supersession, TBox materialization, and slice compilation.
"""

from __future__ import annotations

import json
import subprocess
import time
from pathlib import Path

from ontology_toolkit.context import compile_domain_slice
from ontology_toolkit.domain import (
    BoundedContextTBox,
    CoverageStatus,
    EntitySpec,
    FlowSpec,
    FlowStep,
    InvariantSpec,
    Proposal,
    Provenance,
    RatificationProof,
    Result,
    ScopedEntityId,
)
from ontology_toolkit.domain.result import Ok
from ontology_toolkit.extractors import (
    extract_unstructured_proposals,
    scan_repositories,
    scan_repositories_incremental,
)
from ontology_toolkit.governance import (
    diff_observed_vs_normative,
    materialize_ratified_proposal,
    ratify_proposal,
    stage_proposal,
    supersede_proposal,
    validate_design_contract,
)
from ontology_toolkit.store import OntologyWorkspace
from ontology_toolkit.verify import verify_flow_tlc
from tests.e2e.conftest import (
    INVOICE_ID,
    ORDER_ID,
    buggy_tidepay_flow,
    build_ratified_billing_tbox,
    build_ratified_checkout_tbox,
)

_CSHARP_SOURCE = (
    "public class OrderReconciler {\n"
    "    public async Task ReconcileAsync() {\n"
    "        // SELECT * FROM identity.tenants\n"
    '        await dbContext.Invoices.Where(x => x.Status == "open").ToListAsync();\n'
    "    }\n"
    "}\n"
)

_TS_SOURCE = (
    "export const wipeInvoice = async () => {\n"
    "  await prisma.invoice.update({ where: { id }, data: { total: 0 } });\n"
    "};\n"
)

_PY_SOURCE = (
    "def issue_invoice():\n"
    "    session.execute(insert(Invoice))\n"
)


def _write_repo_file(path: Path, content: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")


def _run_git(repo: Path, *args: str) -> None:
    proc = subprocess.run(["git", *args], cwd=str(repo), capture_output=True, text=True, check=False)
    assert proc.returncode == 0, f"git {' '.join(args)} failed: {proc.stderr}"


def _init_git_repo(repo: Path) -> None:
    repo.mkdir(parents=True, exist_ok=True)
    _run_git(repo, "init")
    _run_git(repo, "config", "user.name", "Ontology Test")
    _run_git(repo, "config", "user.email", "ontology-test@example.com")


def test_polyglot_treesitter_orm_extraction_and_contract_linting(tmp_path: Path) -> None:
    """Scan C#/TS/Py ORM code, ignore comment decoys, flag drift, and lint contracts in <50ms."""
    cs_repo = tmp_path / "csharp-checkout"
    ts_repo = tmp_path / "ts-gateway"
    py_repo = tmp_path / "py-billing"
    _write_repo_file(cs_repo / "OrderReconciler.cs", _CSHARP_SOURCE)
    _write_repo_file(ts_repo / "refund.ts", _TS_SOURCE)
    _write_repo_file(py_repo / "ledger.py", _PY_SOURCE)

    scan_res = scan_repositories([cs_repo, ts_repo, py_repo])
    assert isinstance(scan_res, Ok)
    facts, _, coverage = scan_res.value
    assert coverage.state == "complete"

    table_facts = [f for f in facts if f.kind in ("table_read", "table_write")]
    assert not any("identity.tenants" in f.target for f in table_facts)

    cs_reads = [f for f in table_facts if f.subject == "svc:csharp-checkout" and f.kind == "table_read"]
    ts_writes = [f for f in table_facts if f.subject == "svc:ts-gateway" and f.kind == "table_write"]
    py_writes = [f for f in table_facts if f.subject == "svc:py-billing" and f.kind == "table_write"]
    assert len(cs_reads) == 1 and cs_reads[0].target == "postgres://invoices"
    assert cs_reads[0].metadata.get("orm") == "ef_core"
    assert cs_reads[0].metadata.get("function") == "ReconcileAsync"
    assert len(ts_writes) == 1 and ts_writes[0].target == "postgres://invoices"
    assert ts_writes[0].metadata.get("orm") == "prisma"
    assert ts_writes[0].metadata.get("function") == "wipeInvoice"
    assert len(py_writes) == 1 and py_writes[0].target == "postgres://invoices"
    assert py_writes[0].metadata.get("orm") == "sqlalchemy"
    assert py_writes[0].metadata.get("function") == "issue_invoice"

    billing_tbox = BoundedContextTBox(
        context="billing",
        display_name="Billing",
        owner="billing-team",
        entities=(
            EntitySpec(
                entity_id=INVOICE_ID,
                owner="billing-team",
                primary_store="postgres://invoices",
                sole_reader="svc:py-billing",
                sole_writer="svc:py-billing",
            ),
        ),
    )
    alerts = diff_observed_vs_normative([billing_tbox], facts)
    alert_subjects = {a.provenance.repo_name for a in alerts}
    assert alert_subjects == {"csharp-checkout", "ts-gateway"}

    start = time.perf_counter()
    report = validate_design_contract(
        [billing_tbox],
        context="checkout",
        file_contents={
            "csharp-checkout/OrderReconciler.cs": _CSHARP_SOURCE,
            "ts-gateway/refund.ts": _TS_SOURCE,
        },
    )
    elapsed_ms = (time.perf_counter() - start) * 1000.0
    assert elapsed_ms < 50.0, f"Contract lint exceeded 50ms budget: {elapsed_ms:.2f}ms"
    assert report.passed is False
    violated_files = {v.file_path for v in report.violations if v.rule_id == "ONT-CONTRACT-ORM-001"}
    assert violated_files == {"csharp-checkout/OrderReconciler.cs", "ts-gateway/refund.ts"}


def test_incremental_git_diff_scan_updates_only_changed_and_prunes_deleted(tmp_path: Path) -> None:
    """Incremental git-diff scan prunes deleted files, adds new files, and updates modified files."""
    repo = tmp_path / "billing-api"
    _init_git_repo(repo)
    _write_repo_file(repo / "a.ts", "export async function readA() { await prisma.invoice.findMany(); }\n")
    _write_repo_file(
        repo / "b.ts",
        'export async function readB(db: any) { return db.query("SELECT id FROM billing.orders"); }\n',
    )
    _run_git(repo, "add", ".")
    _run_git(repo, "commit", "-m", "initial commit")

    first_res = scan_repositories_incremental([repo])
    assert isinstance(first_res, Ok)
    facts_1, _, cov_1, shas_1 = first_res.value
    assert cov_1.state == "complete"
    assert repo.name in shas_1
    assert any(f.provenance.source_uri.endswith("a.ts") for f in facts_1)
    assert any(f.provenance.source_uri.endswith("b.ts") and f.target == "postgres://billing.orders" for f in facts_1)

    (repo / "a.ts").unlink()
    _write_repo_file(repo / "b.ts", "export async function writeB() { await prisma.payment.create({ data: {} }); }\n")
    _write_repo_file(repo / "c.ts", "export async function readC() { await prisma.ledger.findFirst(); }\n")
    _run_git(repo, "add", "-A")
    _run_git(repo, "commit", "-m", "modify b, delete a, add c")

    second_res = scan_repositories_incremental([repo], previous_facts=facts_1, previous_shas=shas_1)
    assert isinstance(second_res, Ok)
    facts_2, _, cov_2, shas_2 = second_res.value
    assert cov_2.state == "complete"
    assert shas_2[repo.name] != shas_1[repo.name]

    assert not any(f.provenance.source_uri.endswith("a.ts") for f in facts_2)
    assert any(
        f.provenance.source_uri.endswith("c.ts") and f.target == "postgres://ledgers"
        for f in facts_2
    )
    b_facts = [f for f in facts_2 if f.provenance.source_uri.endswith("b.ts") and f.kind == "table_write"]
    assert len(b_facts) == 1
    assert b_facts[0].target == "postgres://payments"
    assert b_facts[0].provenance.git_sha == shas_2[repo.name]
    assert not any(f.provenance.source_uri.endswith("b.ts") and f.target == "postgres://billing.orders" for f in facts_2)


def _guarded_compensated_tidepay_flow() -> FlowSpec:
    """Guarded Tidepay flow where voiding the invoice prevents late webhook settlement."""
    return FlowSpec(
        flow_id="tidepay-compensated-guarded",
        title="Guarded Tidepay Webhook vs Hold Expiry",
        initial_states={"Checkout::Order": "payment_pending", "Billing::Invoice": "unpaid"},
        terminal_states={
            "Checkout::Order": ("payment_pending", "canceled"),
            "Billing::Invoice": ("paid", "void"),
        },
        invariants=("Checkout::Order == canceled => Billing::Invoice != paid",),
        steps=(
            FlowStep(
                step_id="emit_paid",
                kind="emit_event",
                actor="tidepay",
                event_name="payment_succeeded",
                delivery="at_least_once",
            ),
            FlowStep(
                step_id="void_invoice",
                kind="set_state",
                actor="billing-api",
                entity_id=INVOICE_ID,
                from_state="unpaid",
                to_state="void",
            ),
            FlowStep(
                step_id="expire_order",
                kind="set_state",
                actor="checkout_timer",
                entity_id=ORDER_ID,
                from_state="payment_pending",
                to_state="canceled",
            ),
            FlowStep(
                step_id="settle_invoice",
                kind="handle_event",
                actor="billing-api",
                entity_id=INVOICE_ID,
                from_state="unpaid",
                to_state="paid",
                event_name="payment_succeeded",
            ),
        ),
        status="ratified",
    )


def test_real_tlc_219_concurrent_race_detection_and_mutant_kill_e2e() -> None:
    """Run real OpenJDK + TLC 2.19 on uncompensated race and guarded flow with mutant kill."""
    entities = (*build_ratified_checkout_tbox().entities, *build_ratified_billing_tbox().entities)

    buggy_res = verify_flow_tlc(buggy_tidepay_flow(), entities=entities, auto_discover_jar=True)
    assert isinstance(buggy_res, Ok), f"TLC failed to run: {buggy_res}"
    buggy_verdict = buggy_res.value
    assert buggy_verdict.engine == "tlc"
    assert buggy_verdict.passed is False
    assert len(buggy_verdict.counterexample) > 0

    guarded_res = verify_flow_tlc(_guarded_compensated_tidepay_flow(), entities=entities, auto_discover_jar=True)
    assert isinstance(guarded_res, Ok), f"TLC failed to run: {guarded_res}"
    guarded_verdict = guarded_res.value
    assert guarded_verdict.engine == "tlc"
    assert guarded_verdict.passed is True
    assert guarded_verdict.vacuity_mutant_killed is True


def test_tbox_materialization_bitemporal_supersession_and_llm_quote_guard_e2e(tmp_path: Path) -> None:
    """Verify quote-guarded LLM extraction, bitemporal supersession, TBox materialization, and slice compilation."""
    ws = OntologyWorkspace(tmp_path)
    assert ws.init_workspace("hardening").is_ok

    legacy_inv = InvariantSpec(id="ADR-010", rule="Legacy invoice rule.")
    initial_invoice = EntitySpec(
        entity_id=INVOICE_ID,
        owner="billing-team",
        primary_store="postgres://billing/invoices",
        invariants=(legacy_inv,),
        summary="Canonical billing invoice.",
    )
    tboxes = (
        BoundedContextTBox(
            context="billing",
            display_name="Billing",
            owner="billing-team",
            entities=(initial_invoice,),
        ),
    )
    assert ws.save_tbox(tboxes[0]).is_ok

    old_proposal = Proposal(
        proposal_id="prop:billing:legacy-010",
        status="ratified",
        context="billing",
        proposal_kind="invariant",
        target_name="Billing::Invoice",
        payload={"id": "ADR-010", "rule": "Legacy invoice rule."},
        provenance=Provenance(source_kind="adr", source_uri="docs/adr/010.md", authority_tier=0.75),
        ratification=RatificationProof(
            policy="arch-review-v1",
            actor="staff-eng",
            evidence_uri="pr://10",
            ratified_at="2026-01-01T00:00:00Z",
        ),
    )
    assert ws.update_proposals(lambda existing: Ok(stage_proposal(existing, old_proposal))).is_ok

    valid_quote = "Billing::Invoice MUST retain an immutable audit_hash after settlement."
    unstructured_notes = (
        "Architecture review notes:\n"
        f"{valid_quote}\n"
        "All other legacy rules are deprecated.\n"
    )

    def _deterministic_llm(_system: str, _user: str) -> Result[str]:
        return Ok(
            json.dumps([
                {
                    "proposal_kind": "invariant",
                    "target_context": "billing",
                    "target_entity": "Invoice",
                    "verbatim_quote": valid_quote,
                    "payload": {
                        "id": "ADR-021",
                        "rule": valid_quote,
                        "supersedes_invariant_id": "ADR-010",
                    },
                },
                {
                    "proposal_kind": "invariant",
                    "target_context": "billing",
                    "target_entity": "Invoice",
                    "verbatim_quote": "Billing::Invoice MUST allow negative totals for VIP accounts.",
                    "payload": {"id": "ADR-999", "rule": "Hallucinated rule."},
                },
            ])
        )

    extracted_res = extract_unstructured_proposals(
        "docs/notes.md", unstructured_notes, tboxes, completion_fn=_deterministic_llm
    )
    assert isinstance(extracted_res, Ok)
    assert len(extracted_res.value) == 1
    new_proposal = extracted_res.value[0]
    assert new_proposal.provenance.verbatim_quote == valid_quote

    proof = RatificationProof(
        policy="arch-review-v2",
        actor="principal-eng",
        evidence_uri="pr://42",
        ratified_at="2026-12-29T00:00:00Z",
    )

    def _supersede_and_ratify(existing: tuple[Proposal, ...]) -> Result[tuple[Proposal, ...]]:
        sup_res = supersede_proposal(existing, old_proposal.proposal_id, new_proposal)
        if not isinstance(sup_res, Ok):
            return sup_res
        return ratify_proposal(sup_res.value, new_proposal.proposal_id, proof)

    updated_props_res = ws.update_proposals(_supersede_and_ratify)
    assert isinstance(updated_props_res, Ok)
    props_by_id = {p.proposal_id: p for p in updated_props_res.value}
    assert props_by_id[old_proposal.proposal_id].status == "superseded"
    assert props_by_id[old_proposal.proposal_id].superseded_by == new_proposal.proposal_id
    ratified_new = props_by_id[new_proposal.proposal_id]
    assert ratified_new.status == "ratified"

    mat_res = materialize_ratified_proposal(tboxes, ratified_new)
    assert isinstance(mat_res, Ok)
    updated_tboxes = mat_res.value
    assert ws.save_tbox(updated_tboxes[0]).is_ok

    coverage = CoverageStatus(state="complete", indexed_repos=("billing",), unindexed_repos=())
    compiled = compile_domain_slice(
        updated_tboxes,
        terms=["Invoice"],
        coverage=coverage,
        proposals=updated_props_res.value,
    )
    invariants = compiled["invariants"]
    assert isinstance(invariants, list)
    inv_rules = [inv["rule"] for inv in invariants if isinstance(inv, dict)]
    assert valid_quote in inv_rules
    assert "Legacy invoice rule." not in inv_rules
