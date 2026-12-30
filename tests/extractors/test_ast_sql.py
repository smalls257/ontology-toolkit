"""Tests for AST symbol and embedded SQL read/write extractors."""

from __future__ import annotations

from pathlib import Path

from ontology_toolkit.extractors import extract_code_and_sql_facts


def test_python_symbols_and_sql_read_write_with_exact_lines(tmp_path: Path) -> None:
    py_file = tmp_path / "repo.py"
    py_file.write_text(
        "\n".join([
            "class OrderRepository:",
            "    def fetch_order(self, order_id: str) -> None:",
            "        query = 'SELECT id FROM public.orders JOIN customers ON orders.cid = customers.id'",
            "",
            "    async def cancel_order(self, order_id: str) -> None:",
            "        sql = 'UPDATE public.orders SET status = $1 WHERE id = $2'",
            "        audit = 'INSERT INTO audit_log (event) VALUES ($1)'",
            "        cleanup = 'DELETE FROM pending_holds WHERE order_id = $1'",
        ]),
        encoding="utf-8",
    )

    facts = extract_code_and_sql_facts(py_file, context="orders", repo_name="orders-svc", git_sha="abc123")

    symbols = [f for f in facts if f.kind == "symbol"]
    assert [(s.target, s.provenance.line_number, s.metadata["symbol_kind"]) for s in symbols] == [
        ("OrderRepository", 1, "class"),
        ("fetch_order", 2, "function"),
        ("cancel_order", 5, "function"),
    ]

    reads = [f for f in facts if f.kind == "table_read"]
    assert [(r.target, r.provenance.line_number, r.predicate) for r in reads] == [
        ("postgres://public.orders", 3, "READS_TABLE_DIRECTLY"),
        ("postgres://customers", 3, "READS_TABLE_DIRECTLY"),
    ]
    assert "SELECT id FROM public.orders" in reads[0].provenance.verbatim_quote

    writes = [f for f in facts if f.kind == "table_write"]
    assert [(w.target, w.provenance.line_number, w.metadata["function"]) for w in writes] == [
        ("postgres://public.orders", 6, "cancel_order"),
        ("postgres://audit_log", 7, "cancel_order"),
        ("postgres://pending_holds", 8, "cancel_order"),
    ]
    assert all(w.subject == "svc:orders-svc" for w in writes)


def test_typescript_and_csharp_symbols_and_sql(tmp_path: Path) -> None:
    ts_file = tmp_path / "service.ts"
    ts_file.write_text(
        "\n".join([
            "export interface OrderDto {",
            "  id: string;",
            "}",
            "export class OrderService {}",
            "export async function syncLedger() {",
            '  return db.query("INSERT INTO ledger_entries VALUES (1)");',
            "}",
            "export function readSummary() {",
            '  return db.query("SELECT * FROM invoices");',
            "}",
        ]),
        encoding="utf-8",
    )

    facts = extract_code_and_sql_facts(ts_file, context="billing", repo_name="billing-svc")
    symbols = [f for f in facts if f.kind == "symbol"]
    assert [(s.target, s.provenance.line_number, s.metadata["symbol_kind"]) for s in symbols] == [
        ("OrderDto", 1, "interface"),
        ("OrderService", 4, "class"),
        ("syncLedger", 5, "function"),
        ("readSummary", 8, "function"),
    ]

    writes = [f for f in facts if f.kind == "table_write"]
    assert len(writes) == 1
    assert writes[0].target == "postgres://ledger_entries"
    assert writes[0].provenance.line_number == 6
    assert writes[0].metadata["function"] == "syncLedger"

    reads = [f for f in facts if f.kind == "table_read"]
    assert len(reads) == 1
    assert reads[0].target == "postgres://invoices"
    assert reads[0].provenance.line_number == 9


def test_multiline_select_and_invalid_python_graceful(tmp_path: Path) -> None:
    bad_py = tmp_path / "broken.py"
    bad_py.write_text(
        "def broken(:\n    SELECT id\n    FROM shipments\n",
        encoding="utf-8",
    )
    facts = extract_code_and_sql_facts(bad_py, context="shipping")
    reads = [f for f in facts if f.kind == "table_read"]
    assert len(reads) == 1
    assert reads[0].target == "postgres://shipments"
    assert reads[0].provenance.line_number == 3


def test_multiline_update_set_extraction(tmp_path: Path) -> None:
    sql_py = tmp_path / "void_invoice.py"
    sql_py.write_text(
        "def void_invoice(db):\n"
        "    db.execute(\"\"\"\n"
        "        UPDATE billing.invoices\n"
        "          SET status = 'void'\n"
        "        WHERE id = 1\n"
        "    \"\"\")\n",
        encoding="utf-8",
    )
    facts = extract_code_and_sql_facts(sql_py, context="billing", repo_name="billing-svc")
    writes = [f for f in facts if f.kind == "table_write"]
    assert len(writes) == 1
    assert writes[0].target == "postgres://billing.invoices"
    assert writes[0].provenance.line_number == 3
    assert writes[0].metadata["function"] == "void_invoice"


def test_python_docstrings_excluded_from_sql_extraction(tmp_path: Path) -> None:
    py_file = tmp_path / "documented.py"
    py_file.write_text(
        "\n".join([
            '"""Module doc: SELECT * FROM billing.invoices"""',
            "",
            "class InvoiceService:",
            '    """Class doc: SELECT * FROM billing.invoices"""',
            "",
            "    def list_open(self) -> str:",
            '        """Function doc: SELECT * FROM billing.invoices"""',
            '        query = """SELECT id FROM billing.real_invoices"""',
            "        return query",
        ]),
        encoding="utf-8",
    )
    facts = extract_code_and_sql_facts(py_file, context="billing", repo_name="billing-svc")
    reads = [f for f in facts if f.kind == "table_read"]
    assert [(r.target, r.provenance.line_number) for r in reads] == [
        ("postgres://billing.real_invoices", 8),
    ]


def test_multiline_10_line_select_comma_from_truncate_and_merge(tmp_path: Path) -> None:
    ts_file = tmp_path / "batch.ts"
    ts_file.write_text(
        "\n".join([
            "export async function runBatch(extraCol: string) {",
            "  const sql = `",
            "    SELECT",
            "      o.id,",
            "      o.created_at,",
            "      ${extraCol},",
            "      i.amount,",
            "      i.currency,",
            "      i.status,",
            "      i.due_date,",
            "      o.customer_id",
            "    FROM checkout.orders o, billing.invoices i",
            "    WHERE o.id = i.order_id",
            "  `;",
            "  await db.query('TRUNCATE TABLE billing.invoices');",
            "  await db.query('MERGE INTO billing.invoices USING staging ON 1=1 WHEN MATCHED THEN DELETE');",
            "  return sql;",
            "}",
        ]),
        encoding="utf-8",
    )
    facts = extract_code_and_sql_facts(ts_file, context="billing", repo_name="billing-svc")
    reads = [(r.target, r.provenance.line_number) for r in facts if r.kind == "table_read"]
    assert reads == [
        ("postgres://checkout.orders", 12),
        ("postgres://billing.invoices", 12),
    ]
    writes = [(w.target, w.provenance.line_number, w.metadata["function"]) for w in facts if w.kind == "table_write"]
    assert writes == [
        ("postgres://billing.invoices", 15, "runBatch"),
        ("postgres://billing.invoices", 16, "runBatch"),
    ]
