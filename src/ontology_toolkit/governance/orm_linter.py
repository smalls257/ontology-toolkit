"""ORM-aware cross-context leak detection across Prisma, Drizzle, TypeORM, Knex, EF Core, SQLAlchemy, and Django.

Extends validate_design_contract without bloating contract_linter.py, keeping
all pattern compilation ahead of the per-file scan for <50ms execution.
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import PurePosixPath

from ontology_toolkit.domain import normalize_store_ref
from ontology_toolkit.domain.models import BoundedContextTBox, EntitySpec
from ontology_toolkit.domain.verification import ContractViolation

_EF_METHODS = (
    "Where|FirstOrDefault|FirstOrDefaultAsync|SingleAsync|ToListAsync|"
    "Add|AddAsync|AddRange|Update|Remove|ExecuteUpdateAsync|ExecuteDeleteAsync|"
    "AnyAsync|AsNoTracking|FindAsync"
)
_PRISMA_METHODS = r"(?:find\w*|create\w*|update\w*|upsert|delete\w*|count|aggregate|groupBy)"
_TS_JS_EXTS: frozenset[str] = frozenset({".ts", ".tsx", ".js", ".jsx", ".mjs", ".cjs", ""})
_CS_EXTS: frozenset[str] = frozenset({".cs"})
_PY_EXTS: frozenset[str] = frozenset({".py"})


@dataclass(frozen=True)
class OrmRule:
    pattern: re.Pattern[str]
    orm_kind: str
    entity: EntitySpec
    extensions: frozenset[str] | None = None


def build_foreign_orm_rules(
    tboxes: Sequence[BoundedContextTBox],
    norm_ctx: str,
    bare_counts: dict[str, int],
) -> tuple[OrmRule, ...]:
    """Compile ORM patterns for locked entities in foreign contexts."""
    rules: list[OrmRule] = []
    for tbox in tboxes:
        if tbox.context.strip().lower() == norm_ctx:
            continue
        for entity in tbox.entities:
            if entity.sole_reader or entity.sole_writer:
                rules.extend(_rules_for_entity(entity, bare_counts))
    return tuple(rules)


def check_text_orm(
    file_path: str,
    stripped_text: str,
    orm_rules: Sequence[OrmRule],
) -> list[ContractViolation]:
    """Scan comment-stripped source text for cross-context ORM boundary leaks."""
    ext = PurePosixPath(file_path).suffix.lower()
    found: list[ContractViolation] = []
    seen: set[tuple[str, int, str]] = set()
    for rule in orm_rules:
        if rule.extensions is not None and ext not in rule.extensions:
            continue
        for match in rule.pattern.finditer(stripped_text):
            line_no = stripped_text.count("\n", 0, match.start()) + 1
            dedup_key = (rule.orm_kind, line_no, rule.entity.entity_id.canonical)
            if dedup_key in seen:
                continue
            seen.add(dedup_key)
            found.append(_orm_violation(file_path, line_no, match.group(0), rule))
    return found


def _orm_violation(file_path: str, line_no: int, snippet: str, rule: OrmRule) -> ContractViolation:
    owner_svc = rule.entity.sole_writer or rule.entity.sole_reader or rule.entity.owner
    compact = " ".join(snippet.split())
    return ContractViolation(
        rule_id="ONT-CONTRACT-ORM-001",
        file_path=file_path,
        line_number=line_no,
        finding=(
            f"Cross-context {rule.orm_kind} access '{compact}' "
            f"to locked entity {rule.entity.entity_id.canonical}."
        ),
        remediation=f"Remove direct {rule.orm_kind} call and use {owner_svc} contract API instead.",
    )


def _rules_for_entity(entity: EntitySpec, bare_counts: dict[str, int]) -> list[OrmRule]:
    rules = [
        OrmRule(_build_prisma_pattern(entity), "Prisma", entity, _TS_JS_EXTS),
        OrmRule(_build_drizzle_pattern(entity), "Drizzle", entity, _TS_JS_EXTS),
        OrmRule(_build_typeorm_pattern(entity), "TypeORM", entity, _TS_JS_EXTS),
        OrmRule(_build_ef_core_pattern(entity), "EF Core", entity, _CS_EXTS),
        OrmRule(_build_sqlalchemy_pattern(entity), "SQLAlchemy", entity, _PY_EXTS),
        OrmRule(_build_django_pattern(entity), "Django ORM", entity, _PY_EXTS),
    ]
    if entity.primary_store:
        rules.append(OrmRule(_build_knex_pattern(entity.primary_store, bare_counts), "Knex", entity, _TS_JS_EXTS))
    return rules


def _entity_plural_pascal(name: str) -> str:
    if name.endswith("y") and not name.endswith(("ay", "ey", "iy", "oy", "uy")):
        return f"{name[:-1]}ies"
    return f"{name}s"


def _to_camel(snake_or_dotted: str) -> str:
    parts = [p for p in re.split(r"[._]+", snake_or_dotted) if p]
    if not parts:
        return ""
    return parts[0].lower() + "".join(p.capitalize() for p in parts[1:])


def _camel_and_bare_variants(entity: EntitySpec) -> list[str]:
    name = entity.entity_id.name.strip()
    lower = name.lower()
    candidates = {lower, f"{lower}s", _entity_plural_pascal(name).lower()}
    if entity.primary_store:
        norm_store = normalize_store_ref(entity.primary_store)
        bare = norm_store.split(".")[-1]
        if bare:
            candidates.add(bare.lower())
            candidates.add(_to_camel(bare))
        if "." in norm_store:
            candidates.add(_to_camel(norm_store))
    return sorted(c for c in candidates if c)


def _build_prisma_pattern(entity: EntitySpec) -> re.Pattern[str]:
    alts = "|".join(re.escape(item) for item in _camel_and_bare_variants(entity))
    return re.compile(rf"\b(?:prisma|tx|db|dbClient)\s*\.\s*(?:{alts})\s*\.\s*{_PRISMA_METHODS}\s*\(", re.IGNORECASE)


def _build_drizzle_pattern(entity: EntitySpec) -> re.Pattern[str]:
    alts = "|".join(re.escape(item) for item in _camel_and_bare_variants(entity))
    return re.compile(rf"(?:\b(?:db|tx)\s*\.\s*(?:from|insert|update|delete)|\.from)\s*\(\s*(?:{alts})\s*\)")


def _build_typeorm_pattern(entity: EntitySpec) -> re.Pattern[str]:
    name = re.escape(entity.entity_id.name.strip())
    lower = re.escape(entity.entity_id.name.strip().lower())
    return re.compile(
        rf"(?:\bgetRepository\s*\(\s*{name}\s*\)|\b{lower}Repo(?:sitory)?\s*\.\s*(?:find|findOne|findOneBy|findBy|save|insert|update|delete|createQueryBuilder)\b)"
    )


def _build_ef_core_pattern(entity: EntitySpec) -> re.Pattern[str]:
    name = entity.entity_id.name.strip()
    candidates = {name, f"{name}s", _entity_plural_pascal(name)}
    if entity.primary_store:
        bare = normalize_store_ref(entity.primary_store).split(".")[-1]
        if bare:
            candidates.add(bare)
            candidates.add(bare.capitalize())
            candidates.add("".join(part.capitalize() for part in bare.split("_")))
    alts = "|".join(re.escape(item) for item in sorted(candidates))
    esc_name = re.escape(name)
    return re.compile(
        rf"(?:\.\s*(?:{alts})\s*\.\s*(?:{_EF_METHODS})\b|\.\s*Set<\s*{esc_name}\s*>\s*\(|\.\s*(?:Add|AddAsync|Update|Remove)\s*\(\s*new\s+{esc_name}\b)"
    )


def _build_sqlalchemy_pattern(entity: EntitySpec) -> re.Pattern[str]:
    name = re.escape(entity.entity_id.name.strip())
    return re.compile(rf"(?:\b(?:select|insert|update|delete)\s*\(\s*{name}\s*\)|\.\s*query\s*\(\s*{name}\s*\)|\.\s*add\s*\(\s*{name}\s*\()")


def _build_django_pattern(entity: EntitySpec) -> re.Pattern[str]:
    name = re.escape(entity.entity_id.name.strip())
    return re.compile(rf"\b{name}\s*\.\s*objects\s*\.\s*(?:filter|get|all|create|update|delete)\b")


def _build_knex_pattern(primary_store: str, bare_counts: dict[str, int]) -> re.Pattern[str]:
    norm_store = normalize_store_ref(primary_store)
    bare_name = norm_store.split(".")[-1]
    targets = [norm_store]
    if "." in norm_store and bare_counts.get(bare_name, 0) == 1:
        targets.append(bare_name)
    alts = "|".join(re.escape(target) for target in targets)
    return re.compile(rf"\bknex\s*\(\s*['\"](?:{alts})['\"]\s*\)", re.IGNORECASE)
