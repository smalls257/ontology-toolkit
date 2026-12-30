"""Fast in-memory design-contract linter for SQL boundary, ORM, and alias rules.

Enforces Filter and Shield at edit/review time without touching the filesystem
or running external processes (<50ms in-memory scan).
"""

from __future__ import annotations

import re
from collections import Counter
from collections.abc import Mapping, Sequence

from ontology_toolkit.domain import normalize_store_ref
from ontology_toolkit.domain.models import BoundedContextTBox, EntitySpec
from ontology_toolkit.domain.verification import ContractValidationReport, ContractViolation
from ontology_toolkit.governance._comment_strip import strip_comments_preserving_lines
from ontology_toolkit.governance.orm_linter import OrmRule, build_foreign_orm_rules, check_text_orm

_LEGACY_ALIAS_RE = re.compile(r"\b(customerOrgId|customer_org_id)\b")
_ACCOUNT_ALIAS_RE = re.compile(r"\b(accountId|account_id)\b")


def validate_design_contract(
    tboxes: Sequence[BoundedContextTBox],
    context: str,
    file_contents: Mapping[str, str],
) -> ContractValidationReport:
    """Scan in-memory source files for cross-context SQL, ORM, and non-canonical aliases."""
    norm_ctx = context.strip().lower()
    bare_counts = _count_bare_store_names(tboxes)
    locked_tables = _collect_foreign_locked_tables(tboxes, norm_ctx, bare_counts)
    orm_rules = build_foreign_orm_rules(tboxes, norm_ctx, bare_counts)
    disjoint_patterns = _collect_disjoint_patterns(tboxes, norm_ctx)
    check_account = _should_flag_account_alias(tboxes, norm_ctx)
    violations: list[ContractViolation] = []
    for file_path, source_text in sorted(file_contents.items()):
        violations.extend(
            _scan_file(file_path, source_text, locked_tables, orm_rules, disjoint_patterns, check_account)
        )
    return ContractValidationReport(
        passed=len(violations) == 0,
        checked_files=tuple(sorted(file_contents.keys())),
        violations=tuple(violations),
    )


def _collect_foreign_locked_tables(
    tboxes: Sequence[BoundedContextTBox],
    norm_ctx: str,
    bare_counts: dict[str, int],
) -> list[tuple[re.Pattern[str], EntitySpec]]:
    locked: list[tuple[re.Pattern[str], EntitySpec]] = []
    for tbox in tboxes:
        if tbox.context.strip().lower() == norm_ctx:
            continue
        for entity in tbox.entities:
            if entity.primary_store and (entity.sole_reader or entity.sole_writer):
                locked.append((_build_sql_clause_pattern(entity.primary_store, bare_counts), entity))
    return locked


def _count_bare_store_names(tboxes: Sequence[BoundedContextTBox]) -> dict[str, int]:
    counts: Counter[str] = Counter()
    for tbox in tboxes:
        for entity in tbox.entities:
            if entity.primary_store:
                counts[normalize_store_ref(entity.primary_store).split(".")[-1]] += 1
    return dict(counts)


def _build_store_pattern_str(primary_store: str, bare_counts: dict[str, int]) -> str:
    norm_store = normalize_store_ref(primary_store)
    bare_name = norm_store.split(".")[-1]
    if "." in norm_store and bare_counts.get(bare_name, 0) == 1:
        return rf"\b(?:{re.escape(norm_store)}|{re.escape(bare_name)})\b"
    return rf"\b{re.escape(norm_store)}\b"


def _build_sql_clause_pattern(primary_store: str, bare_counts: dict[str, int]) -> re.Pattern[str]:
    table_pat = _build_store_pattern_str(primary_store, bare_counts)
    prior_tbl = r'[A-Za-z0-9_."`]+(?:(?:\s+AS)?\s+[A-Za-z_][A-Za-z0-9_]*)?\s*,\s*'
    select_from = rf"\bSELECT\b[\s\S]{{1,600}}?\bFROM\s+(?:{prior_tbl})*[\"`]?(?P<t1>{table_pat})"
    dml_target = (
        rf"\b(?:JOIN|INSERT\s+INTO|DELETE\s+FROM|TRUNCATE(?:\s+TABLE)?|MERGE\s+INTO)"
        rf"\s+[\"`]?(?P<t2>{table_pat})"
    )
    update_set = rf"\bUPDATE\s+[\"`]?(?P<t3>{table_pat})[\"`]?\s+SET\b"
    return re.compile(rf"(?:{select_from}|{dml_target}|{update_set})", re.IGNORECASE)


def _collect_disjoint_patterns(
    tboxes: Sequence[BoundedContextTBox],
    norm_ctx: str,
) -> list[tuple[re.Pattern[str], str, str]]:
    patterns: list[tuple[re.Pattern[str], str, str]] = []
    for tbox in tboxes:
        if tbox.context.strip().lower() != norm_ctx:
            continue
        for entity in tbox.entities:
            alias_set = {alias.lower() for alias in entity.scoped_aliases}
            for disjoint in entity.disjoint_from:
                snake_id = f"{disjoint.name.lower()}_id"
                camel_id = f"{disjoint.name[0].lower()}{disjoint.name[1:]}Id"
                if snake_id in alias_set or camel_id.lower() in alias_set:
                    regex = re.compile(rf"\b({re.escape(snake_id)}|{re.escape(camel_id)})\b")
                    patterns.append((regex, entity.entity_id.canonical, disjoint.canonical))
    return patterns


def _should_flag_account_alias(tboxes: Sequence[BoundedContextTBox], norm_ctx: str) -> bool:
    has_tenant = any(entity.entity_id.name.lower() == "tenant" for tbox in tboxes for entity in tbox.entities)
    owns_account = any(
        entity.entity_id.context.lower() == norm_ctx and entity.entity_id.name.lower() == "account"
        for tbox in tboxes
        for entity in tbox.entities
    )
    return has_tenant and not owns_account


def _scan_file(
    file_path: str,
    source_text: str,
    locked_tables: list[tuple[re.Pattern[str], EntitySpec]],
    orm_rules: tuple[OrmRule, ...],
    disjoint_patterns: list[tuple[re.Pattern[str], str, str]],
    check_account: bool,
) -> list[ContractViolation]:
    stripped = strip_comments_preserving_lines(file_path, source_text)
    violations: list[ContractViolation] = []
    violations.extend(_check_text_sql(file_path, stripped, locked_tables))
    violations.extend(check_text_orm(file_path, stripped, orm_rules))
    for idx, line in enumerate(stripped.splitlines(), start=1):
        violations.extend(_check_line_aliases(file_path, idx, line, disjoint_patterns, check_account))
    return violations


def _check_text_sql(
    file_path: str,
    stripped_text: str,
    locked_tables: list[tuple[re.Pattern[str], EntitySpec]],
) -> list[ContractViolation]:
    found: list[ContractViolation] = []
    seen: set[tuple[int, str]] = set()
    for pattern, entity in locked_tables:
        for match in pattern.finditer(stripped_text):
            pos = next(match.start(g) for g in ("t1", "t2", "t3") if match.group(g) is not None)
            line_no = stripped_text.count("\n", 0, pos) + 1
            key = (line_no, entity.entity_id.canonical)
            if key in seen:
                continue
            seen.add(key)
            owner_svc = entity.sole_writer or entity.sole_reader or entity.owner
            found.append(
                ContractViolation(
                    rule_id="ONT-CONTRACT-SQL-001",
                    file_path=file_path,
                    line_number=line_no,
                    finding=f"Cross-context SQL access to locked table '{entity.primary_store}' ({entity.entity_id.canonical}).",
                    remediation=f"Remove direct SQL and call {owner_svc} contract API instead.",
                )
            )
    return found


def _check_line_aliases(
    file_path: str,
    line_no: int,
    line: str,
    disjoint_patterns: list[tuple[re.Pattern[str], str, str]],
    check_account: bool,
) -> list[ContractViolation]:
    found: list[ContractViolation] = []
    if match := _LEGACY_ALIAS_RE.search(line):
        found.append(_alias_violation(file_path, line_no, match.group(1), "legacy org alias"))
    if check_account and (match := _ACCOUNT_ALIAS_RE.search(line)):
        found.append(_alias_violation(file_path, line_no, match.group(1), "non-canonical account alias"))
    for pattern, entity_name, disjoint_name in disjoint_patterns:
        if match := pattern.search(line):
            reason = f"disjoint entity alias ({entity_name} is disjoint_from {disjoint_name})"
            found.append(_alias_violation(file_path, line_no, match.group(1), reason))
    return found


def _alias_violation(file_path: str, line_no: int, token: str, reason: str) -> ContractViolation:
    return ContractViolation(
        rule_id="ONT-CONTRACT-ALIAS-001",
        file_path=file_path,
        line_number=line_no,
        finding=f"Non-canonical identifier '{token}' ({reason}).",
        remediation="Use the canonical bounded-context identifier (e.g. tenant_id / Tenant).",
    )
