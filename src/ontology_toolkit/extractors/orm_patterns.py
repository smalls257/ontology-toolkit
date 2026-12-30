"""ORM and query-builder table read/write extractors for TS, C#, and Python."""

from __future__ import annotations

import re
from dataclasses import dataclass

from ontology_toolkit.domain.evidence import ObservedFact, ObservedFactKind
from ontology_toolkit.extractors._shared import SourceCtx, build_fact, normalize_table_name


@dataclass(frozen=True)
class _OrmRule:
    orm: str
    kind: ObservedFactKind
    predicate: str
    pattern: re.Pattern[str]
    pluralize: bool = True
    snake_case: bool = True


_ORM_RULES: tuple[_OrmRule, ...] = (
    _OrmRule(
        "prisma", "table_read", "READS_ORM_ENTITY",
        re.compile(
            r"\b(?:this\.)?(?:prisma|tx|db|dbClient)\s*\.\s*([a-zA-Z_][a-zA-Z0-9_]*)\s*\.\s*"
            r"(?:findMany|findUnique|findFirst|findUniqueOrThrow|count|aggregate)\b"
        ),
    ),
    _OrmRule(
        "prisma", "table_write", "WRITES_ORM_ENTITY",
        re.compile(
            r"\b(?:this\.)?(?:prisma|tx|db|dbClient)\s*\.\s*([a-zA-Z_][a-zA-Z0-9_]*)\s*\.\s*"
            r"(?:create|createMany|update|updateMany|upsert|delete|deleteMany)\b"
        ),
    ),
    _OrmRule(
        "drizzle", "table_read", "READS_ORM_ENTITY",
        re.compile(r"\b(?:db|tx)\s*\.\s*select\s*\([\s\S]*?\)\s*\.\s*from\s*\(\s*([a-zA-Z_][a-zA-Z0-9_]*)\s*\)"),
        pluralize=False,
    ),
    _OrmRule(
        "drizzle", "table_write", "WRITES_ORM_ENTITY",
        re.compile(r"\b(?:db|tx)\s*\.\s*(?:insert|update|delete)\s*\(\s*([a-zA-Z_][a-zA-Z0-9_]*)\s*\)"),
        pluralize=False,
    ),
    _OrmRule(
        "typeorm", "table_read", "READS_ORM_ENTITY",
        re.compile(r"\bgetRepository\s*\(\s*([A-Z][A-Za-z0-9_]*)\s*\)\s*\.\s*(?:find|findOne|findOneBy|count)\b"),
    ),
    _OrmRule(
        "typeorm", "table_write", "WRITES_ORM_ENTITY",
        re.compile(r"\bgetRepository\s*\(\s*([A-Z][A-Za-z0-9_]*)\s*\)\s*\.\s*(?:save|insert|update|delete)\b"),
    ),
    _OrmRule(
        "typeorm", "table_read", "READS_ORM_ENTITY",
        re.compile(r"\b([a-zA-Z_][a-zA-Z0-9_]*)Repo(?:sitory)?\s*\.\s*(?:find|findOne|findOneBy|count)\b"),
    ),
    _OrmRule(
        "typeorm", "table_write", "WRITES_ORM_ENTITY",
        re.compile(r"\b([a-zA-Z_][a-zA-Z0-9_]*)Repo(?:sitory)?\s*\.\s*(?:save|insert|update|delete)\b"),
    ),
    _OrmRule(
        "knex", "table_read", "READS_ORM_ENTITY",
        re.compile(r"""\bknex\s*\(\s*['"]([A-Za-z_][A-Za-z0-9_.]*)['"]\s*\)\s*\.\s*(?:select|first|where)\b"""),
        pluralize=False, snake_case=False,
    ),
    _OrmRule(
        "knex", "table_write", "WRITES_ORM_ENTITY",
        re.compile(r"""\bknex\s*\(\s*['"]([A-Za-z_][A-Za-z0-9_.]*)['"]\s*\)\s*\.\s*(?:insert|update|del|delete)\b"""),
        pluralize=False, snake_case=False,
    ),
    _OrmRule(
        "ef_core", "table_read", "READS_ORM_ENTITY",
        re.compile(
            r"\b[A-Za-z_][A-Za-z0-9_]*\s*\.\s*([A-Z][A-Za-z0-9_]*)\s*\.\s*"
            r"(?:Where|FirstOrDefault|FirstOrDefaultAsync|SingleAsync|AnyAsync|ToListAsync|AsNoTracking|FindAsync)\b"
        ),
    ),
    _OrmRule(
        "ef_core", "table_write", "WRITES_ORM_ENTITY",
        re.compile(
            r"\b[A-Za-z_][A-Za-z0-9_]*\s*\.\s*([A-Z][A-Za-z0-9_]*)\s*\.\s*"
            r"(?:Add|AddAsync|AddRange|Update|Remove|ExecuteUpdateAsync|ExecuteDeleteAsync)\b"
        ),
    ),
    _OrmRule(
        "ef_core", "table_write", "WRITES_ORM_ENTITY",
        re.compile(
            r"\.Set<\s*([A-Z][A-Za-z0-9_]*)\s*>\s*\(\s*\)\s*\.\s*"
            r"(?:Add|AddAsync|Update|Remove|ExecuteUpdateAsync|ExecuteDeleteAsync)\b"
        ),
    ),
    _OrmRule(
        "ef_core", "table_read", "READS_ORM_ENTITY",
        re.compile(
            r"\.Set<\s*([A-Z][A-Za-z0-9_]*)\s*>\s*\(\s*\)"
            r"(?!\s*\.\s*(?:Add|AddAsync|Update|Remove|ExecuteUpdateAsync|ExecuteDeleteAsync)\b)"
        ),
    ),
    _OrmRule(
        "ef_core", "table_write", "WRITES_ORM_ENTITY",
        re.compile(r"\.(?:Add|AddAsync|Update|Remove)\s*\(\s*new\s+([A-Z][A-Za-z0-9_]*)\b"),
    ),
    _OrmRule("sqlalchemy", "table_read", "READS_ORM_ENTITY", re.compile(r"\bselect\s*\(\s*([A-Z][A-Za-z0-9_]*)\s*(?:,|\))")),
    _OrmRule("sqlalchemy", "table_read", "READS_ORM_ENTITY", re.compile(r"\.query\s*\(\s*([A-Z][A-Za-z0-9_]*)\s*\)")),
    _OrmRule(
        "sqlalchemy", "table_write", "WRITES_ORM_ENTITY",
        re.compile(r"\b(?:insert|update|delete)\s*\(\s*([A-Z][A-Za-z0-9_]*)\s*(?:,|\))"),
    ),
    _OrmRule("sqlalchemy", "table_write", "WRITES_ORM_ENTITY", re.compile(r"\bsession\s*\.\s*add\s*\(\s*([A-Z][A-Za-z0-9_]*)\s*\(")),
    _OrmRule("django", "table_read", "READS_ORM_ENTITY", re.compile(r"\b([A-Z][A-Za-z0-9_]*)\s*\.\s*objects\s*\.\s*(?:filter|get|all)\b")),
    _OrmRule("django", "table_write", "WRITES_ORM_ENTITY", re.compile(r"\b([A-Z][A-Za-z0-9_]*)\s*\.\s*objects\s*\.\s*(?:create|update|delete)\b")),
)


def extract_orm_facts(
    src: SourceCtx,
    clean_text: str,
    func_map: dict[int, str],
) -> tuple[ObservedFact, ...]:
    """Extract ORM and query-builder table reads/writes from comment-stripped source."""
    facts: list[ObservedFact] = []
    seen: set[tuple[str, str, int]] = set()
    lines = clean_text.splitlines()
    for rule in _ORM_RULES:
        _apply_rule(src, rule, clean_text, lines, func_map, seen, facts)
    facts.sort(key=lambda fact: fact.provenance.line_number or 0)
    return tuple(facts)


def _apply_rule(
    src: SourceCtx,
    rule: _OrmRule,
    clean_text: str,
    lines: list[str],
    func_map: dict[int, str],
    seen: set[tuple[str, str, int]],
    facts: list[ObservedFact],
) -> None:
    for match in rule.pattern.finditer(clean_text):
        line_no = 1 + clean_text[: match.start()].count("\n")
        table_ref = _normalize_orm_table(match.group(1), pluralize=rule.pluralize, snake_case=rule.snake_case)
        target = f"postgres://{table_ref}"
        key = (rule.kind, target, line_no)
        if key in seen:
            continue
        seen.add(key)
        quote = lines[line_no - 1].strip() if 1 <= line_no <= len(lines) else match.group(0).splitlines()[0].strip()
        enclosing = func_map.get(line_no, "<module>")
        facts.append(build_fact(
            src, rule.kind, "code_ast", src.subject_svc, rule.predicate,
            target, line_no, quote, {"function": enclosing, "orm": rule.orm},
        ))


def _normalize_orm_table(raw_name: str, pluralize: bool, snake_case: bool = True) -> str:
    if not snake_case:
        return normalize_table_name(raw_name)
    snake = re.sub(r"(?<!^)(?=[A-Z])", "_", raw_name.strip()).lower()
    if not pluralize:
        return snake
    if snake.endswith(("ss", "us", "sh", "ch", "x", "z")):
        return f"{snake}es"
    if len(snake) > 1 and snake.endswith("y") and snake[-2] not in "aeiou":
        return f"{snake[:-1]}ies"
    if snake.endswith("s"):
        return snake
    return f"{snake}s"
