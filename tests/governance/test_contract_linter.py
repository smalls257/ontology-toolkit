"""Tests for fast in-memory design-contract linting."""

import time

from ontology_toolkit.domain import BoundedContextTBox, EntitySpec, ScopedEntityId
from ontology_toolkit.governance import validate_design_contract


def _sample_tboxes() -> tuple[BoundedContextTBox, ...]:
    identity = BoundedContextTBox(
        context="identity",
        display_name="Identity",
        owner="identity-team",
        entities=(
            EntitySpec(
                entity_id=ScopedEntityId("identity", "Tenant"),
                owner="identity-team",
                disjoint_from=(ScopedEntityId("billing", "Account"),),
                primary_store="identity_tenants",
                sole_writer="identity-service",
                sole_reader="identity-service",
            ),
        ),
    )
    billing = BoundedContextTBox(
        context="billing",
        display_name="Billing",
        owner="billing-team",
        entities=(
            EntitySpec(
                entity_id=ScopedEntityId("billing", "Account"),
                owner="billing-team",
                primary_store="billing_accounts",
                sole_writer="billing-service",
                sole_reader="billing-service",
            ),
        ),
    )
    return (identity, billing)


def test_validate_design_contract_flags_sql_and_aliases_with_line_numbers() -> None:
    tboxes = _sample_tboxes()
    files = {
        "orders/repo.py": "def fetch():\n    return db.execute('SELECT id FROM identity_tenants')\n",
        "orders/dto.py": "class OrderInput:\n    customerOrgId: str\n    account_id: str\n",
    }
    start = time.perf_counter()
    report = validate_design_contract(tboxes, "orders", files)
    elapsed_ms = (time.perf_counter() - start) * 1000.0

    assert elapsed_ms < 50.0
    assert report.passed is False
    assert report.checked_files == ("orders/dto.py", "orders/repo.py")
    assert len(report.violations) == 3

    sql_v = [v for v in report.violations if v.rule_id == "ONT-CONTRACT-SQL-001"]
    alias_v = [v for v in report.violations if v.rule_id == "ONT-CONTRACT-ALIAS-001"]
    assert len(sql_v) == 1
    assert sql_v[0].line_number == 2
    assert sql_v[0].file_path == "orders/repo.py"
    assert [v.line_number for v in alias_v] == [2, 3]


def test_validate_design_contract_passes_clean_context() -> None:
    tboxes = _sample_tboxes()
    files = {
        "billing/repo.py": "def fetch():\n    return db.execute('SELECT id FROM billing_accounts')\n",
        "billing/dto.py": "class InvoiceDTO:\n    account_id: str\n    tenant_id: str\n",
    }
    report = validate_design_contract(tboxes, "billing", files)
    assert report.passed is True
    assert report.violations == ()


def test_validate_design_contract_multiline_sql_normalized_store_and_comment_skip() -> None:
    billing = BoundedContextTBox(
        context="billing",
        display_name="Billing",
        owner="billing-team",
        entities=(
            EntitySpec(
                entity_id=ScopedEntityId("billing", "Invoice"),
                owner="billing-team",
                primary_store="postgres://billing.invoices",
                sole_writer="billing-api",
                sole_reader="billing-api",
            ),
        ),
    )
    identity = _sample_tboxes()[0]
    files = {
        "orders/repo.py": (
            "// check user account status\n"
            "# customerOrgId legacy note\n"
            "db.execute('SELECT id FROM billing.invoices')\n"
            "query = '''\n"
            "SELECT id\n"
            "FROM\n"
            "  billing.invoices\n"
            "'''\n"
        ),
    }
    report = validate_design_contract((identity, billing), "orders", files)
    assert report.passed is False
    assert [v.rule_id for v in report.violations] == ["ONT-CONTRACT-SQL-001", "ONT-CONTRACT-SQL-001"]
    assert [v.line_number for v in report.violations] == [3, 7]


def test_validate_design_contract_catches_orm_leaks_under_50ms() -> None:
    billing = BoundedContextTBox(
        context="billing",
        display_name="Billing",
        owner="billing-team",
        entities=(
            EntitySpec(
                entity_id=ScopedEntityId("billing", "Invoice"),
                owner="billing-team",
                primary_store="postgres://billing.invoices",
                sole_writer="billing-api",
                sole_reader="billing-api",
            ),
        ),
    )
    files = {
        "checkout/prisma_repo.ts": (
            "// prisma.invoice.update({ where: { id } })\n"
            "await prisma.invoice.update({ where: { id }, data: { status: 'paid' } });\n"
            "const rows = await prisma.invoices.findMany({ take: 10 });\n"
        ),
        "checkout/EfRepo.cs": (
            "var unpaid = await dbContext.Invoices.Where(i => !i.Paid).ToListAsync();\n"
        ),
        "checkout/knex_repo.ts": (
            "const row = await knex('billing.invoices').first();\n"
        ),
    }
    start = time.perf_counter()
    report = validate_design_contract((billing,), "checkout", files)
    elapsed_ms = (time.perf_counter() - start) * 1000.0

    assert elapsed_ms < 50.0
    assert report.passed is False
    orm_v = [v for v in report.violations if v.rule_id == "ONT-CONTRACT-ORM-001"]
    assert len(orm_v) == 4
    assert [(v.file_path, v.line_number) for v in orm_v] == [
        ("checkout/EfRepo.cs", 1),
        ("checkout/knex_repo.ts", 1),
        ("checkout/prisma_repo.ts", 2),
        ("checkout/prisma_repo.ts", 3),
    ]

    clean = validate_design_contract((billing,), "billing", files)
    assert clean.passed is True


def test_validate_design_contract_catches_ef_core_irregular_plural_dbset() -> None:
    crm = BoundedContextTBox(
        context="crm",
        display_name="Crm",
        owner="crm-team",
        entities=(
            EntitySpec(
                entity_id=ScopedEntityId("crm", "Company"),
                owner="crm-team",
                primary_store="postgres://crm.companies",
                sole_writer="crm-api",
                sole_reader="crm-api",
            ),
        ),
    )
    files = {
        "billing/CompanyCheck.cs": (
            "var exists = await dbContext.Companies.AnyAsync(c => c.Id == companyId);\n"
        ),
    }
    start = time.perf_counter()
    report = validate_design_contract((crm,), "billing", files)
    elapsed_ms = (time.perf_counter() - start) * 1000.0

    assert elapsed_ms < 50.0
    assert report.passed is False
    orm_v = [v for v in report.violations if v.rule_id == "ONT-CONTRACT-ORM-001"]
    assert len(orm_v) == 1
    assert orm_v[0].file_path == "billing/CompanyCheck.cs"
    assert orm_v[0].line_number == 1


def _billing_invoice_tbox() -> BoundedContextTBox:
    return BoundedContextTBox(
        context="billing",
        display_name="Billing",
        owner="billing-team",
        entities=(
            EntitySpec(
                entity_id=ScopedEntityId("billing", "Invoice"),
                owner="billing-team",
                primary_store="postgres://billing.invoices",
                sole_writer="billing-api",
                sole_reader="billing-api",
            ),
        ),
    )


def test_validate_design_contract_zero_false_positives_on_comments_docstrings_logs_and_status() -> None:
    billing = _billing_invoice_tbox()
    orders = BoundedContextTBox(
        context="orders",
        display_name="Orders",
        owner="orders-team",
        entities=(
            EntitySpec(
                entity_id=ScopedEntityId("orders", "Order"),
                owner="orders-team",
                disjoint_from=(ScopedEntityId("identity", "Status"),),
            ),
        ),
    )
    files = {
        "orders/api.ts": (
            'console.error("Failed to fetch billing.invoices from API");\n'
            "// Please select a plan\n"
            'const label = "invoices";\n'
            "order.invoices.Update();\n"
        ),
        "orders/service.py": (
            '"""\n'
            "SELECT * FROM billing.invoices\n"
            '"""\n'
            "def health():\n"
            '    """SELECT id FROM billing.invoices"""\n'
            "    x = 1  # account_id\n"
            '    return {"status": "ok"}\n'
        ),
    }
    report = validate_design_contract((billing, orders, _sample_tboxes()[0]), "orders", files)
    assert report.passed is True
    assert report.violations == ()


def test_validate_design_contract_catches_enterprise_orms_and_multiline_sql() -> None:
    billing = _billing_invoice_tbox()
    ten_line_select = (
        "SELECT\n"
        "  o.id,\n  o.total,\n  o.currency,\n  o.created_at,\n"
        "  o.status,\n  o.customer_id,\n  o.notes,\n  o.updated_at\n"
        "FROM orders o, billing.invoices i\n"
    )
    files = {
        "orders/tx_prisma.ts": "await tx.invoice.update({ where: { id }, data: {} });\n",
        "orders/drizzle.ts": "await db.insert(billingInvoices).values({});\n",
        "orders/typeorm.ts": "await getRepository(Invoice).save(x);\n",
        "orders/EfSet.cs": (
            "var s = _dbContext.Set<Invoice>();\n"
            "var q = _db.Invoices\n"
            "  .Where(i => i.Total > 0);\n"
        ),
        "orders/sqla.py": (
            "rows = session.scalars(select(Invoice))\n"
            "session.execute(update(Invoice))\n"
        ),
        "orders/cleanup.sql": f"TRUNCATE TABLE billing.invoices;\n{ten_line_select}",
    }
    report = validate_design_contract((billing,), "orders", files)
    assert report.passed is False
    by_file = {(v.file_path, v.rule_id, v.line_number) for v in report.violations}
    assert ("orders/tx_prisma.ts", "ONT-CONTRACT-ORM-001", 1) in by_file
    assert ("orders/drizzle.ts", "ONT-CONTRACT-ORM-001", 1) in by_file
    assert ("orders/typeorm.ts", "ONT-CONTRACT-ORM-001", 1) in by_file
    assert ("orders/EfSet.cs", "ONT-CONTRACT-ORM-001", 1) in by_file
    assert ("orders/EfSet.cs", "ONT-CONTRACT-ORM-001", 2) in by_file
    assert ("orders/sqla.py", "ONT-CONTRACT-ORM-001", 1) in by_file
    assert ("orders/sqla.py", "ONT-CONTRACT-ORM-001", 2) in by_file
    assert ("orders/cleanup.sql", "ONT-CONTRACT-SQL-001", 1) in by_file
    assert ("orders/cleanup.sql", "ONT-CONTRACT-SQL-001", 11) in by_file
