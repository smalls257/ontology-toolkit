"""Tests for tree-sitter multi-language AST extraction and ORM read/write patterns."""

from __future__ import annotations

from pathlib import Path

from ontology_toolkit.extractors import extract_code_and_sql_facts


def test_tree_sitter_ignores_commented_symbols_and_sql_across_languages(tmp_path: Path) -> None:
    ts_file = tmp_path / "billing.ts"
    ts_file.write_text(
        "\n".join([
            "// class FakeAccount {}",
            "/* SELECT * FROM billing.fake_invoices */",
            "export const voidOrder = async (id: string) => {",
            "  // await prisma.fakeModel.findMany();",
            "  return prisma.invoice.findMany({ where: { id } });",
            "};",
        ]),
        encoding="utf-8",
    )
    ts_facts = extract_code_and_sql_facts(ts_file, context="billing", repo_name="billing-svc")
    ts_syms = [(f.target, f.metadata["symbol_kind"], f.provenance.line_number) for f in ts_facts if f.kind == "symbol"]
    assert ts_syms == [("voidOrder", "function", 3)]
    assert not any("fake" in f.target.lower() for f in ts_facts)
    orm_reads = [f for f in ts_facts if f.kind == "table_read"]
    assert [(r.target, r.predicate, r.metadata["function"], r.metadata["orm"]) for r in orm_reads] == [
        ("postgres://invoices", "READS_ORM_ENTITY", "voidOrder", "prisma"),
    ]

    py_file = tmp_path / "orders.py"
    py_file.write_text(
        "\n".join([
            "# class GhostOrder:",
            "#     pass",
            "# SELECT * FROM ghost_table",
            "def real_fn():",
            "    return 'SELECT id FROM real_orders'",
        ]),
        encoding="utf-8",
    )
    py_facts = extract_code_and_sql_facts(py_file, context="orders", repo_name="orders-svc")
    assert [f.target for f in py_facts if f.kind == "symbol"] == ["real_fn"]
    assert [f.target for f in py_facts if f.kind == "table_read"] == ["postgres://real_orders"]


def test_csharp_records_structs_enums_and_ef_core_orm(tmp_path: Path) -> None:
    cs_file = tmp_path / "InvoiceRepo.cs"
    cs_file.write_text(
        "\n".join([
            "/* public class CommentedOut {} */",
            "public record InvoiceRecord(string Id);",
            "public struct MoneyAmount {}",
            "public enum InvoiceStatus { Open, Paid }",
            "public interface IInvoiceRepo {}",
            "public class InvoiceRepo {",
            "  public async Task LoadAndSave() {",
            "    var inv = await _db.Invoices.FirstOrDefaultAsync();",
            "    _db.Invoices.Add(inv);",
            "  }",
            "}",
        ]),
        encoding="utf-8",
    )
    facts = extract_code_and_sql_facts(cs_file, context="billing", repo_name="billing-svc")
    syms = [(f.target, f.metadata["symbol_kind"], f.provenance.line_number) for f in facts if f.kind == "symbol"]
    assert syms == [
        ("InvoiceRecord", "record", 2),
        ("MoneyAmount", "struct", 3),
        ("InvoiceStatus", "enum", 4),
        ("IInvoiceRepo", "interface", 5),
        ("InvoiceRepo", "class", 6),
        ("LoadAndSave", "method", 7),
    ]
    reads = [f for f in facts if f.kind == "table_read"]
    writes = [f for f in facts if f.kind == "table_write"]
    assert [(r.target, r.predicate, r.provenance.line_number, r.metadata) for r in reads] == [
        ("postgres://invoices", "READS_ORM_ENTITY", 8, {"function": "LoadAndSave", "orm": "ef_core"}),
    ]
    assert [(w.target, w.predicate, w.provenance.line_number, w.metadata) for w in writes] == [
        ("postgres://invoices", "WRITES_ORM_ENTITY", 9, {"function": "LoadAndSave", "orm": "ef_core"}),
    ]


def test_knex_sqlalchemy_django_and_prisma_write_patterns(tmp_path: Path) -> None:
    ts_knex = tmp_path / "knex_repo.ts"
    ts_knex.write_text(
        "\n".join([
            "export async function syncLedger() {",
            "  const rows = await knex('billing.invoices').select('*');",
            "  await knex('audit_logs').insert({ ok: true });",
            "  await prisma.orderItem.create({ data: {} });",
            "}",
        ]),
        encoding="utf-8",
    )
    knex_facts = extract_code_and_sql_facts(ts_knex, context="billing", repo_name="billing-svc")
    assert [(f.kind, f.target, f.metadata["orm"], f.metadata["function"]) for f in knex_facts if f.kind != "symbol"] == [
        ("table_read", "postgres://billing.invoices", "knex", "syncLedger"),
        ("table_write", "postgres://audit_logs", "knex", "syncLedger"),
        ("table_write", "postgres://order_items", "prisma", "syncLedger"),
    ]

    py_orm = tmp_path / "py_orm.py"
    py_orm.write_text(
        "\n".join([
            "def run_queries(session):",
            "    stmt = select(Invoice)",
            "    session.add(LedgerEntry(id=1))",
            "    items = OrderItem.objects.filter(active=True)",
            "    OrderItem.objects.create(name='x')",
        ]),
        encoding="utf-8",
    )
    py_facts = extract_code_and_sql_facts(py_orm, context="billing", repo_name="billing-svc")
    assert [(f.kind, f.target, f.metadata["orm"], f.metadata["function"]) for f in py_facts if f.kind != "symbol"] == [
        ("table_read", "postgres://invoices", "sqlalchemy", "run_queries"),
        ("table_write", "postgres://ledger_entries", "sqlalchemy", "run_queries"),
        ("table_read", "postgres://order_items", "django", "run_queries"),
        ("table_write", "postgres://order_items", "django", "run_queries"),
    ]


def test_prisma_irregular_and_sibilant_pluralization(tmp_path: Path) -> None:
    ts_file = tmp_path / "plural_repo.ts"
    ts_file.write_text(
        "\n".join([
            "export async function updateContacts() {",
            "  await prisma.address.update({ where: { id: '1' }, data: {} });",
            "  await prisma.company.findMany({ where: { active: true } });",
            "  await prisma.status.findMany({ where: {} });",
            "}",
        ]),
        encoding="utf-8",
    )
    facts = extract_code_and_sql_facts(ts_file, context="billing", repo_name="billing-svc")
    orm_facts = [(f.kind, f.target, f.metadata["orm"]) for f in facts if f.kind != "symbol"]
    assert orm_facts == [
        ("table_write", "postgres://addresses", "prisma"),
        ("table_read", "postgres://companies", "prisma"),
        ("table_read", "postgres://statuses", "prisma"),
    ]


def test_enterprise_orm_multiline_prisma_drizzle_typeorm_ef_core_and_sqlalchemy(tmp_path: Path) -> None:
    ts_file = tmp_path / "enterprise_orm.ts"
    ts_file.write_text(
        "\n".join([
            "export class BillingRepo {",
            "  async run(tx: any, db: any, invoiceRepo: any) {",
            "    await tx.invoice.update({ where: { id: '1' }, data: {} });",
            "    await this.prisma.invoice",
            "      .findMany({ where: { open: true } });",
            "    await db.insert(invoices).values({ id: '2' });",
            "    await db.select({ id: invoices.id }).from(invoices);",
            "    await db.update(billingInvoices).set({ paid: true });",
            "    await getRepository(Invoice).save({ id: '3' });",
            "    await invoiceRepo.save({ id: '4' });",
            "  }",
            "}",
        ]),
        encoding="utf-8",
    )
    ts_facts = extract_code_and_sql_facts(ts_file, context="billing", repo_name="billing-svc")
    ts_orm = [(f.kind, f.target, f.metadata["orm"], f.provenance.line_number) for f in ts_facts if f.kind != "symbol"]
    assert ts_orm == [
        ("table_write", "postgres://invoices", "prisma", 3),
        ("table_read", "postgres://invoices", "prisma", 4),
        ("table_write", "postgres://invoices", "drizzle", 6),
        ("table_read", "postgres://invoices", "drizzle", 7),
        ("table_write", "postgres://billing_invoices", "drizzle", 8),
        ("table_write", "postgres://invoices", "typeorm", 9),
        ("table_write", "postgres://invoices", "typeorm", 10),
    ]

    cs_file = tmp_path / "EfEnterprise.cs"
    cs_file.write_text(
        "\n".join([
            "public class EfEnterprise {",
            "  public async Task Run() {",
            "    var rows = await _dbContext.Set<Invoice>().ToListAsync();",
            "    _db.Add(new Invoice());",
            "    var open = await _db.Invoices",
            "      .Where(x => x.Open).ToListAsync();",
            "  }",
            "}",
        ]),
        encoding="utf-8",
    )
    cs_facts = extract_code_and_sql_facts(cs_file, context="billing", repo_name="billing-svc")
    cs_orm = [(f.kind, f.target, f.metadata["orm"], f.provenance.line_number) for f in cs_facts if f.kind != "symbol"]
    assert cs_orm == [
        ("table_read", "postgres://invoices", "ef_core", 3),
        ("table_write", "postgres://invoices", "ef_core", 4),
        ("table_read", "postgres://invoices", "ef_core", 5),
    ]

    py_file = tmp_path / "sa_query.py"
    py_file.write_text(
        "def fetch_all(session):\n    return session.query(Invoice).all()\n",
        encoding="utf-8",
    )
    py_facts = extract_code_and_sql_facts(py_file, context="billing", repo_name="billing-svc")
    py_orm = [(f.kind, f.target, f.metadata["orm"], f.provenance.line_number) for f in py_facts if f.kind != "symbol"]
    assert py_orm == [("table_read", "postgres://invoices", "sqlalchemy", 2)]
