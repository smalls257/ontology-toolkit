"""Tests for the 1D Hybrid Blueprint Atlas UI compiler, renderer, and server."""

from __future__ import annotations

import json
import re
import subprocess
import threading
import urllib.request
from pathlib import Path

from ontology_toolkit.domain import (
    ActionContract,
    BoundedContextTBox,
    DriftAlert,
    EntitySpec,
    FlowSpec,
    FlowStep,
    InvariantSpec,
    ObservedFact,
    Provenance,
    RelationEdge,
    ScopedEntityId,
    StateTransition,
)
from ontology_toolkit.store.workspace import OntologyWorkspace
from ontology_toolkit.ui import (
    AtlasServerConfig,
    compile_atlas_payload,
    create_atlas_http_server,
    export_static_atlas,
)


def _prov(uri: str = "services/billing/invoice.py:10") -> Provenance:
    return Provenance(source_kind="code_ast", source_uri=uri, repo_name="billing")


def _seed_realistic_workspace(root: Path, *, xss_payload: bool = False) -> OntologyWorkspace:
    ws = OntologyWorkspace(root)
    assert ws.init_workspace("test").is_ok
    summary_suffix = "</script><img onerror=alert(1)>" if xss_payload else ""

    identity = BoundedContextTBox(
        context="identity",
        display_name="Identity & Tenancy",
        owner="@identity-platform",
        entities=(
            EntitySpec(
                entity_id=ScopedEntityId("identity", "Account"),
                owner="@identity-platform",
                scoped_aliases=("Org",),
                primary_store="postgres://identity.accounts",
                sole_writer="svc:identity-api",
                states=("provisioning", "active", "suspended"),
                transitions=(
                    StateTransition("provisioning", "active", "verify"),
                    StateTransition("active", "suspended", "suspend"),
                ),
                invariants=(InvariantSpec("INV-ID-1", "Immutable tenant_id", adr_ref="ADR-002"),),
                actions=(
                    ActionContract(
                        name="activate_account",
                        entity_id=ScopedEntityId("identity", "Account"),
                        allowed_callers=("svc:identity-api",),
                        postconditions=("status -> active",),
                    ),
                ),
                summary=f"Canonical tenant account{summary_suffix}",
            ),
        ),
    )

    billing = BoundedContextTBox(
        context="billing",
        display_name="Billing & Ledger",
        owner="@billing-core",
        entities=(
            EntitySpec(
                entity_id=ScopedEntityId("billing", "Account"),
                owner="@billing-core",
                primary_store="postgres://billing.ledger_accounts",
                sole_writer="svc:billing-api",
                states=("open", "frozen"),
                summary="Double-entry ledger account",
            ),
            EntitySpec(
                entity_id=ScopedEntityId("billing", "Invoice"),
                owner="@billing-core",
                primary_store="postgres://billing.invoices",
                sole_writer="svc:billing-api",
                sole_reader="svc:billing-api",
                states=("draft", "issued", "paid", "void"),
                transitions=(
                    StateTransition("draft", "issued", "issue"),
                    StateTransition("issued", "paid", "settle"),
                    StateTransition("issued", "void", "void"),
                ),
                invariants=(InvariantSpec("INV-BIL-1", "Sole writer is svc:billing-api", adr_ref="ADR-011"),),
                actions=(
                    ActionContract(
                        name="issue_invoice",
                        entity_id=ScopedEntityId("billing", "Invoice"),
                        allowed_callers=("svc:billing-api",),
                        emits_events=("InvoiceIssued",),
                    ),
                ),
                summary="Legal tax receivable",
            ),
        ),
        edges=(
            RelationEdge(
                subject="Identity::Account",
                predicate="BILLED_ON",
                target="Billing::Invoice",
                context="billing",
                cardinality="1:N",
            ),
        ),
        flows=(
            FlowSpec(
                flow_id="order_to_cash",
                title="Order to Cash",
                steps=(
                    FlowStep("s1", "call", "svc:identity-api", entity_id=ScopedEntityId("identity", "Account")),
                    FlowStep("s2", "emit_event", "svc:billing-api", event_name="InvoiceIssued"),
                ),
            ),
        ),
    )

    assert ws.save_tbox(identity).is_ok
    assert ws.save_tbox(billing).is_ok
    assert ws.save_observed_facts([
        ObservedFact(
            fact_id="f1",
            kind="table_read",
            context="checkout",
            subject="svc:checkout-worker",
            predicate="reads_table",
            target="billing.invoices",
            provenance=_prov("services/checkout/reconcile.py:84"),
        ),
    ]).is_ok
    assert ws.save_drift_alerts([
        DriftAlert(
            alert_id="DRIFT-01",
            kind="boundary_sql_violation",
            severity="critical",
            rule_id="ADR-011",
            context="checkout",
            normative_rule="Only svc:billing-api may read postgres://billing.invoices",
            observed_detail="svc:checkout-worker SELECT FROM billing.invoices at reconcile.py:84",
            remediation="Replace direct SQL read with GET /v2/invoices",
            provenance=_prov("services/checkout/reconcile.py:84"),
        ),
    ]).is_ok
    return ws


def test_compile_atlas_payload_realistic_workspace(tmp_path: Path) -> None:
    ws = _seed_realistic_workspace(tmp_path)
    res = compile_atlas_payload(ws)
    assert res.is_ok
    payload = res.value

    zones = payload["zones"]
    assert [z["id"] for z in zones] == ["billing", "checkout", "identity"]
    assert payload["coverage"]["state"] == "partial"
    assert payload["coverage"]["note"] == "no scan run yet"

    nodes = payload["nodes"]
    assert "ent_billing_invoice" in nodes
    assert "ent_identity_account" in nodes
    assert "ent_billing_account" in nodes
    assert "svc_checkout_checkout_worker" in nodes

    chips = payload["chip_xrays"]
    assert len(chips["ent_billing_invoice"]["states"]) == 4
    assert len(chips["ent_billing_invoice"]["transitions"]) == 3
    assert any(not op["ok"] for op in chips["ent_billing_invoice"]["outPorts"])

    assert "flow_billing_order_to_cash" in payload["flow_plays"]
    assert len(payload["drift_items"]) == 1
    assert any(t["drift"] for t in payload["tracks"])

    poly = payload["polysemy_collisions"]
    assert len(poly) == 1
    assert poly[0]["rawTerm"] == "Account"
    assert set(poly[0]["contexts"]) == {"billing", "identity"}


def test_export_static_atlas_escapes_xss_and_handles_empty_workspace(tmp_path: Path) -> None:
    empty_ws = OntologyWorkspace(tmp_path / "empty")
    assert empty_ws.init_workspace("empty").is_ok
    empty_out = tmp_path / "empty_atlas.html"
    res_empty = export_static_atlas(empty_ws, empty_out)
    assert res_empty.is_ok
    empty_html = empty_out.read_text(encoding="utf-8")
    assert "No Entities Indexed Yet" in empty_html
    assert "__ATLAS_PAYLOAD__" not in empty_html

    xss_ws = _seed_realistic_workspace(tmp_path / "xss", xss_payload=True)
    xss_out = tmp_path / "xss_atlas.html"
    res_xss = export_static_atlas(xss_ws, xss_out)
    assert res_xss.is_ok
    xss_html = xss_out.read_text(encoding="utf-8")
    assert "</script><img onerror=alert(1)>" not in xss_html
    assert "\\u003c/script\\u003e\\u003cimg onerror=alert(1)\\u003e" in xss_html
    assert "escapeHtml(" in xss_html
    assert "cdn.tailwindcss.com" not in xss_html
    assert 'onclick="' not in xss_html
    assert 'ondblclick="' not in xss_html


def test_atlas_http_server_loopback_and_endpoints(tmp_path: Path) -> None:
    _seed_realistic_workspace(tmp_path)

    forbidden = create_atlas_http_server(
        tmp_path,
        AtlasServerConfig(host="0.0.0.0", port=0, bind_scope="loopback"),
    )
    assert not forbidden.is_ok
    assert forbidden.code == "non_loopback_forbidden"

    srv_res = create_atlas_http_server(
        tmp_path,
        AtlasServerConfig(host="127.0.0.1", port=0, bind_scope="loopback"),
    )
    assert srv_res.is_ok
    server = srv_res.value
    port = server.server_address[1]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/", timeout=5) as resp_html:
            assert resp_html.status == 200
            assert resp_html.headers.get("X-Content-Type-Options") == "nosniff"
            assert resp_html.headers.get("X-Frame-Options") == "DENY"
            assert "default-src 'self'" in (resp_html.headers.get("Content-Security-Policy") or "")
            html = resp_html.read().decode("utf-8")
            assert "Refresh from .ontology/" in html
            assert "const LIVE_API = true;" in html

        with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/atlas", timeout=5) as resp_api:
            assert resp_api.status == 200
            assert resp_api.headers.get("Cache-Control") == "no-store"
            data = json.loads(resp_api.read().decode("utf-8"))
            assert "ent_billing_invoice" in data["nodes"]
            assert len(data["polysemy_collisions"]) == 1
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)


def test_atlas_template_js_syntax_and_offline_hardening(tmp_path: Path) -> None:
    template_path = Path("src/ontology_toolkit/ui/atlas_1d.html")
    template_html = template_path.read_text(encoding="utf-8")
    assert "cdn.tailwindcss.com" not in template_html
    assert 'onclick="' not in template_html
    assert 'ondblclick="' not in template_html

    ws = _seed_realistic_workspace(tmp_path / "js_check")
    out_html = tmp_path / "check.html"
    assert export_static_atlas(ws, out_html).is_ok
    rendered = out_html.read_text(encoding="utf-8")
    match = re.search(r"<script>(.*)</script>", rendered, re.DOTALL)
    assert match is not None
    js_file = tmp_path / "atlas_check.js"
    js_file.write_text(match.group(1), encoding="utf-8")
    proc = subprocess.run(["node", "--check", str(js_file)], capture_output=True, text=True, check=False)
    assert proc.returncode == 0, proc.stderr


def test_atlas_malicious_names_and_live_api_literal_roundtrip(tmp_path: Path) -> None:
    ws = OntologyWorkspace(tmp_path)
    assert ws.init_workspace("xss-roundtrip").is_ok
    tb = BoundedContextTBox(
        context="billing",
        display_name="Billing __LIVE_API__ Context",
        owner="@sec-team",
        entities=(
            EntitySpec(
                entity_id=ScopedEntityId("billing", "Invoice"),
                owner="@sec-team",
                scoped_aliases=("billing');alert(1)//",),
                sole_writer="svc:billing-api",
                summary="Literal __LIVE_API__ and billing');alert(1)// inside summary",
            ),
        ),
    )
    assert ws.save_tbox(tb).is_ok
    assert ws.save_observed_facts([
        ObservedFact(
            fact_id="f-evil",
            kind="table_read",
            context="billing');alert(1)//",
            subject="svc:evil');alert(2)//",
            predicate="reads_table",
            target="billing.invoices",
            provenance=_prov("services/evil.py:1"),
        ),
    ]).is_ok
    out = tmp_path / "malicious.html"
    res = export_static_atlas(ws, out)
    assert res.is_ok
    html = out.read_text(encoding="utf-8")
    assert 'onclick="' not in html
    assert "const LIVE_API = false;" in html

    payload_match = re.search(r"let PAYLOAD = (\{.*?\});\nconst LIVE_API", html, re.DOTALL)
    assert payload_match is not None
    parsed = json.loads(payload_match.group(1))
    assert any("__LIVE_API__" in str(n.get("summary", "")) for n in parsed["nodes"].values())
    assert any("billing');alert(1)//" == z.get("id") for z in parsed["zones"])


def test_atlas_dynamic_vertical_spacing_no_overlap(tmp_path: Path) -> None:
    ws = OntologyWorkspace(tmp_path)
    assert ws.init_workspace("dense").is_ok
    tb = BoundedContextTBox(
        context="dense",
        display_name="Dense Context",
        owner="@dense-team",
        entities=(
            EntitySpec(
                entity_id=ScopedEntityId("dense", "Order"),
                owner="@dense-team",
                sole_writer="svc:order-api",
                sole_reader="svc:order-reader",
                invariants=(
                    InvariantSpec("INV-1", "Rule 1", adr_ref="ADR-001"),
                    InvariantSpec("INV-2", "Rule 2", adr_ref="ADR-002"),
                    InvariantSpec("INV-3", "Rule 3", adr_ref="ADR-003"),
                ),
                actions=(
                    ActionContract(
                        name="create_order",
                        entity_id=ScopedEntityId("dense", "Order"),
                        emits_events=("OrderCreated", "OrderQueued", "OrderAudited"),
                    ),
                ),
            ),
        ),
        edges=(
            RelationEdge(
                subject="Dense::Order",
                predicate="TRIGGERS",
                target="evt:OrderCreated",
                context="dense",
            ),
        ),
    )
    assert ws.save_tbox(tb).is_ok
    facts = [
        ObservedFact(
            fact_id=f"f-{i}",
            kind="table_read",
            context="dense",
            subject=f"svc:worker-{i}",
            predicate="reads_table",
            target="dense.orders",
            provenance=_prov(f"services/dense/w{i}.py:1"),
        )
        for i in range(1, 5)
    ]
    assert ws.save_observed_facts(facts).is_ok

    res = compile_atlas_payload(ws)
    assert res.is_ok
    payload = res.value
    zone = payload["zones"][0]
    vb = payload["viewBox"]
    assert zone["y"] + zone["h"] <= vb["height"]

    nodes = list(payload["nodes"].values())
    coords = [(n["x"], n["y"]) for n in nodes]
    assert len(coords) == len(set(coords))
    assert any(t["to"] == "evt_dense_ordercreated" for t in payload["tracks"])
