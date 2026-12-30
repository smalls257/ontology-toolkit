"""Shared brownfield multi-repo fixtures and helpers for E2E user journey tests."""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path

import pytest
from typer.testing import CliRunner

from ontology_toolkit.cli.main import app
from ontology_toolkit.domain import (
    ActionContract,
    BoundedContextTBox,
    EntitySpec,
    FlowSpec,
    FlowStep,
    InvariantSpec,
    ScopedEntityId,
    StateTransition,
)
from ontology_toolkit.store import OntologyWorkspace

ORDER_ID = ScopedEntityId(context="checkout", name="Order", display_context="Checkout")
INVOICE_ID = ScopedEntityId(context="billing", name="Invoice", display_context="Billing")
TENANT_ID = ScopedEntityId(context="identity", name="Tenant", display_context="Identity")
IDENTITY_ACCOUNT_ID = ScopedEntityId(context="identity", name="Account", display_context="Identity")


@dataclass(frozen=True)
class EstateFixture:
    """Paths to a realistic multi-repo brownfield workspace and repositories."""

    ws_root: Path
    repos_dir: Path
    identity_repo: Path
    checkout_repo: Path
    billing_repo: Path

    @property
    def all_repo_paths(self) -> tuple[Path, Path, Path]:
        return (self.identity_repo, self.checkout_repo, self.billing_repo)


def _write_file(path: Path, content: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")


def _seed_identity_repo(repo: Path) -> None:
    _write_file(
        repo / "src/domain/tenant.ts",
        (
            "export class Tenant {\n"
            "  id: string;\n"
            "}\n\n"
            "export class Account {\n"
            "  legacyCrmSlug: string;\n"
            "}\n"
        ),
    )
    _write_file(
        repo / "schema.sql",
        "CREATE TABLE identity.tenants (\n  id UUID PRIMARY KEY\n);\n",
    )


def _seed_checkout_repo(repo: Path) -> None:
    _write_file(
        repo / "src/models/order.ts",
        "export class Order {\n  id: string;\n  status: string;\n}\n",
    )
    _write_file(
        repo / "src/jobs/reconcile.ts",
        (
            "export async function reconcileInvoices(db: any) {\n"
            '  return db.query("SELECT status, total_cents FROM billing.invoices WHERE order_id = $1");\n'
            "}\n"
        ),
    )


def _seed_billing_repo(repo: Path) -> None:
    _write_file(
        repo / "src/domain/invoice.ts",
        (
            "export class Invoice {\n"
            "  id: string;\n"
            "  status: string;\n"
            "  total_cents: number;\n"
            "}\n\n"
            "export class Account {\n"
            "  ledgerCode: string;\n"
            "}\n\n"
            "export async function issue_invoice(db: any) {\n"
            '  await db.query("INSERT INTO billing.invoices VALUES ($1)");\n'
            "}\n"
        ),
    )
    _write_file(
        repo / "schema.sql",
        "CREATE TABLE billing.invoices (\n  id UUID PRIMARY KEY,\n  total_cents BIGINT NOT NULL\n);\n",
    )
    _write_file(
        repo / "openapi.yaml",
        (
            "openapi: 3.0.3\n"
            "info:\n"
            "  title: Billing API\n"
            '  version: "2.0.0"\n'
            "paths:\n"
            "  /v2/refunds:\n"
            "    post:\n"
            "      summary: Issue refund\n"
            "      requestBody:\n"
            "        content:\n"
            "          application/json:\n"
            "            schema:\n"
            "              type: object\n"
            "              properties:\n"
            "                account_id:\n"
            "                  type: string\n"
            "                  description: Legacy account reference\n"
        ),
    )
    _write_file(
        repo / "docs/adr/014-immutable-invoices.md",
        (
            "# ADR-014: Immutable Invoices\n"
            "Status: Accepted\n\n"
            "Billing::Invoice MUST NOT mutate total_cents once issued.\n"
        ),
    )


@pytest.fixture()
def brownfield_estate(tmp_path: Path) -> EstateFixture:
    """Create a realistic 3-repo brownfield estate on disk."""
    ws_root = tmp_path / "workspace"
    ws_root.mkdir()
    repos_dir = tmp_path / "repos"
    identity_repo = repos_dir / "identity-api"
    checkout_repo = repos_dir / "checkout-svc"
    billing_repo = repos_dir / "billing-api"
    _seed_identity_repo(identity_repo)
    _seed_checkout_repo(checkout_repo)
    _seed_billing_repo(billing_repo)
    return EstateFixture(
        ws_root=ws_root,
        repos_dir=repos_dir,
        identity_repo=identity_repo,
        checkout_repo=checkout_repo,
        billing_repo=billing_repo,
    )


def run_ont(args: list[str]) -> tuple[int, dict[str, object]]:
    """Invoke the real `ont` CLI and parse JSON stdout."""
    runner = CliRunner()
    res = runner.invoke(app, args)
    payload = json.loads(res.stdout) if res.stdout.strip().startswith("{") else {"raw": res.stdout}
    return res.exit_code, payload


def build_ratified_billing_tbox(flows: tuple[FlowSpec, ...] = ()) -> BoundedContextTBox:
    """Construct the ratified Billing BoundedContextTBox with store ownership locks."""
    invoice = EntitySpec(
        entity_id=INVOICE_ID,
        owner="billing-team",
        primary_store="postgres://billing/invoices",
        sole_reader="svc:billing-api",
        sole_writer="svc:billing-api",
        states=("draft", "issued", "payment_pending", "paid", "void"),
        transitions=(
            StateTransition(from_state="draft", to_state="issued", trigger="issue_invoice"),
            StateTransition(from_state="payment_pending", to_state="issued", trigger="issue_invoice"),
            StateTransition(from_state="issued", to_state="paid", trigger="charge_card"),
            StateTransition(from_state="issued", to_state="void", trigger="void_invoice"),
        ),
        invariants=(
            InvariantSpec(
                id="ADR-014",
                rule="Billing::Invoice MUST NOT mutate total_cents once issued.",
                adr_ref="docs/adr/014-immutable-invoices.md",
            ),
        ),
        actions=(
            ActionContract(
                name="issue_invoice",
                entity_id=INVOICE_ID,
                preconditions=("invoice.status == 'draft'",),
                postconditions=("invoice.status == 'issued'",),
                allowed_callers=("billing-api",),
                forbidden_callers=("checkout-svc",),
                idempotent=True,
                emits_events=("invoice.issued",),
            ),
            ActionContract(
                name="charge_card",
                entity_id=INVOICE_ID,
                preconditions=("invoice.status == 'issued'",),
                postconditions=("invoice.status == 'paid'",),
                allowed_callers=("billing-api",),
                forbidden_callers=("checkout-svc",),
                idempotent=False,
                emits_events=("invoice.paid",),
            ),
        ),
        disjoint_from=(IDENTITY_ACCOUNT_ID,),
        implemented_by=("issue_invoice", "billing-api"),
        summary="Canonical immutable billing invoice.",
    )
    return BoundedContextTBox(
        context="billing",
        display_name="Billing",
        owner="billing-team",
        entities=(invoice,),
        flows=flows,
    )


def build_ratified_checkout_tbox(flows: tuple[FlowSpec, ...] = ()) -> BoundedContextTBox:
    """Construct the ratified Checkout BoundedContextTBox."""
    order = EntitySpec(
        entity_id=ORDER_ID,
        owner="checkout-team",
        primary_store="postgres://checkout/orders",
        sole_reader="svc:checkout-svc",
        sole_writer="svc:checkout-svc",
        states=("payment_pending", "paid", "canceled"),
        transitions=(
            StateTransition(from_state="payment_pending", to_state="paid", trigger="confirm_order"),
            StateTransition(from_state="payment_pending", to_state="canceled", trigger="cancel_order"),
        ),
        implemented_by=("checkout-svc",),
        summary="Canonical checkout order.",
    )
    return BoundedContextTBox(
        context="checkout",
        display_name="Checkout",
        owner="checkout-team",
        entities=(order,),
        flows=flows,
    )


def build_ratified_identity_tbox() -> BoundedContextTBox:
    """Construct the ratified Identity BoundedContextTBox."""
    tenant = EntitySpec(
        entity_id=TENANT_ID,
        owner="identity-team",
        primary_store="postgres://identity/tenants",
        sole_reader="svc:identity-api",
        sole_writer="svc:identity-api",
        scoped_aliases=("tenant_id",),
        implemented_by=("identity-api",),
        summary="Canonical identity tenant.",
    )
    return BoundedContextTBox(
        context="identity",
        display_name="Identity",
        owner="identity-team",
        entities=(tenant,),
    )


def bootstrap_and_ratify_estate(estate: EstateFixture) -> OntologyWorkspace:
    """Run CLI init, scan, bootstrap-tbox, save ratified TBoxes, and diff normative drift."""
    rc, _ = run_ont(["init", "--root", str(estate.ws_root), "--name", "commerce", "--json"])
    assert rc == 0
    scan_args = [
        "scan",
        *[str(p) for p in estate.all_repo_paths],
        "--root",
        str(estate.ws_root),
        "--declared-repo",
        "identity-api",
        "--declared-repo",
        "checkout-svc",
        "--declared-repo",
        "billing-api",
        "--declared-repo",
        "legacy-mailer",
        "--json",
    ]
    rc, _ = run_ont(scan_args)
    assert rc == 0
    rc, _ = run_ont(["bootstrap-tbox", "--root", str(estate.ws_root), "--json"])
    assert rc == 0

    ws = OntologyWorkspace(estate.ws_root)
    assert ws.save_tbox(build_ratified_identity_tbox()).is_ok
    assert ws.save_tbox(build_ratified_checkout_tbox()).is_ok
    assert ws.save_tbox(build_ratified_billing_tbox()).is_ok

    rc, _ = run_ont([*scan_args[:-1], "--diff-normative", "--json"])
    assert rc == 0
    return ws


def parse_mcp_json(call_result: object) -> dict[str, object]:
    """Extract and parse JSON text from an MCP CallToolResult."""
    content = getattr(call_result, "content", ())
    assert content, f"Expected non-empty MCP content in {call_result!r}"
    return json.loads(content[0].text)


def buggy_tidepay_flow() -> FlowSpec:
    """Tidepay delayed at_least_once webhook + hold-expiry timer race."""
    return FlowSpec(
        flow_id="tidepay_checkout",
        title="Tidepay Webhook vs Hold Expiry",
        initial_states={"Checkout::Order": "payment_pending", "Billing::Invoice": "payment_pending"},
        terminal_states={
            "Checkout::Order": ("paid", "canceled"),
            "Billing::Invoice": ("paid", "void"),
        },
        invariants=("Checkout::Order == canceled => Billing::Invoice != paid",),
        steps=(
            FlowStep(
                step_id="emit_tidepay_webhook",
                kind="emit_event",
                actor="tidepay",
                event_name="payment_succeeded",
                delivery="at_least_once",
            ),
            FlowStep(
                step_id="settle_invoice",
                kind="handle_event",
                actor="billing-api",
                entity_id=INVOICE_ID,
                from_state=None,
                to_state="paid",
                event_name="payment_succeeded",
            ),
            FlowStep(
                step_id="hold_expiry_timer",
                kind="timer",
                actor="checkout_timer",
                entity_id=ORDER_ID,
                from_state="payment_pending",
                to_state="canceled",
            ),
        ),
        status="ratified",
    )


def guarded_tidepay_flow() -> FlowSpec:
    """Guarded Tidepay flow where hold expiry prevents late webhook from settling invoice."""
    return FlowSpec(
        flow_id="tidepay_checkout",
        title="Tidepay Webhook vs Hold Expiry (Guarded)",
        initial_states={"Checkout::Order": "payment_pending", "Billing::Invoice": "payment_pending"},
        terminal_states={
            "Checkout::Order": ("paid", "canceled"),
            "Billing::Invoice": ("paid", "void"),
        },
        invariants=("Checkout::Order == canceled => Billing::Invoice != paid",),
        steps=(
            FlowStep(
                step_id="emit_tidepay_webhook",
                kind="emit_event",
                actor="tidepay",
                event_name="payment_succeeded",
                delivery="at_least_once",
            ),
            FlowStep(
                step_id="confirm_order_on_webhook",
                kind="handle_event",
                actor="checkout-svc",
                entity_id=ORDER_ID,
                from_state="payment_pending",
                to_state="paid",
                event_name="payment_succeeded",
            ),
            FlowStep(
                step_id="hold_expiry_timer",
                kind="timer",
                actor="checkout_timer",
                entity_id=ORDER_ID,
                from_state="payment_pending",
                to_state="canceled",
            ),
            FlowStep(
                step_id="void_unsettled_invoice",
                kind="set_state",
                actor="billing-api",
                entity_id=INVOICE_ID,
                from_state="payment_pending",
                to_state="void",
            ),
        ),
        status="ratified",
    )
