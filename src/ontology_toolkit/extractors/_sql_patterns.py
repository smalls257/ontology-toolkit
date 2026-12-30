"""Multiline SQL read/write pattern scanners for AST-extracted string literals."""

from __future__ import annotations

import re

from ontology_toolkit.domain.evidence import ObservedFact
from ontology_toolkit.extractors._shared import SourceCtx, build_fact, normalize_table_name

_TBL = r'([A-Za-z_"`\[\]][A-Za-z0-9_."`\[\]]*)'
_TBL_START_RE = re.compile(rf"^\s*{_TBL}")
_SQL_SELECT_FROM_RE = re.compile(r"\bSELECT\b([^;]*?)\bFROM\s+", re.IGNORECASE)
_SQL_STMT_BREAK_RE = re.compile(r"\b(?:INSERT\s+INTO|DELETE\s+FROM|TRUNCATE|MERGE\s+INTO)\b", re.IGNORECASE)
_FROM_END_RE = re.compile(
    r"\b(?:WHERE|JOIN|INNER|LEFT|RIGHT|FULL|CROSS|ON|GROUP|ORDER|HAVING|LIMIT|OFFSET"
    r"|UNION|EXCEPT|INTERSECT|FOR|INTO|SET|VALUES|RETURNING)\b|[;()]",
    re.IGNORECASE,
)
_SQL_JOIN_RE = re.compile(rf"\b(?:(?:INNER|LEFT|RIGHT|FULL|CROSS)\s+)?JOIN\s+{_TBL}", re.IGNORECASE)
_SQL_WRITE_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(rf"\bINSERT\s+INTO\s+{_TBL}", re.IGNORECASE),
    re.compile(rf"\bDELETE\s+FROM\s+{_TBL}", re.IGNORECASE),
    re.compile(rf"\bUPDATE\s+{_TBL}\s+SET\b", re.IGNORECASE),
    re.compile(rf"\bTRUNCATE(?:\s+TABLE)?\s+{_TBL}", re.IGNORECASE),
    re.compile(rf"\bMERGE\s+INTO\s+{_TBL}", re.IGNORECASE),
)


def scan_sql_block(
    src: SourceCtx,
    block_text: str,
    start_line: int,
    source_lines: list[str],
    func_map: dict[int, str],
    facts: list[ObservedFact],
) -> None:
    """Scan a string/template literal or fallback text block for SQL reads and writes."""
    seen: set[tuple[str, str, int]] = set()
    _scan_select_from_reads(src, block_text, start_line, source_lines, seen, facts)
    _scan_join_reads(src, block_text, start_line, source_lines, seen, facts)
    _scan_sql_writes(src, block_text, start_line, source_lines, func_map, seen, facts)


def _scan_select_from_reads(
    src: SourceCtx,
    block_text: str,
    start_line: int,
    source_lines: list[str],
    seen: set[tuple[str, str, int]],
    facts: list[ObservedFact],
) -> None:
    for match in _SQL_SELECT_FROM_RE.finditer(block_text):
        if _SQL_STMT_BREAK_RE.search(match.group(1)):
            continue
        _collect_from_list(src, block_text, match.end(), start_line, source_lines, seen, facts)


def _collect_from_list(
    src: SourceCtx,
    block_text: str,
    from_end: int,
    start_line: int,
    source_lines: list[str],
    seen: set[tuple[str, str, int]],
    facts: list[ObservedFact],
) -> None:
    tail = block_text[from_end:]
    end_match = _FROM_END_RE.search(tail)
    table_list = tail[: end_match.start()] if end_match else tail
    for part in re.finditer(r"[^,]+", table_list):
        tbl_match = _TBL_START_RE.match(part.group(0))
        if tbl_match is None:
            continue
        abs_offset = from_end + part.start() + tbl_match.start(1)
        line_no = start_line + block_text[:abs_offset].count("\n")
        _append_read_fact(src, tbl_match.group(1), line_no, source_lines, seen, facts)


def _scan_join_reads(
    src: SourceCtx,
    block_text: str,
    start_line: int,
    source_lines: list[str],
    seen: set[tuple[str, str, int]],
    facts: list[ObservedFact],
) -> None:
    for match in _SQL_JOIN_RE.finditer(block_text):
        line_no = start_line + block_text[: match.start(1)].count("\n")
        _append_read_fact(src, match.group(1), line_no, source_lines, seen, facts)


def _append_read_fact(
    src: SourceCtx,
    raw_table: str,
    line_no: int,
    source_lines: list[str],
    seen: set[tuple[str, str, int]],
    facts: list[ObservedFact],
) -> None:
    target = f"postgres://{normalize_table_name(raw_table)}"
    key = ("table_read", target, line_no)
    if key in seen:
        return
    seen.add(key)
    quote = source_lines[line_no - 1].strip() if 1 <= line_no <= len(source_lines) else raw_table
    facts.append(build_fact(
        src, "table_read", "sql_query", src.subject_svc, "READS_TABLE_DIRECTLY", target, line_no, quote,
    ))


def _scan_sql_writes(
    src: SourceCtx,
    block_text: str,
    start_line: int,
    source_lines: list[str],
    func_map: dict[int, str],
    seen: set[tuple[str, str, int]],
    facts: list[ObservedFact],
) -> None:
    for pattern in _SQL_WRITE_PATTERNS:
        for match in pattern.finditer(block_text):
            line_no = start_line + block_text[: match.start(1)].count("\n")
            target = f"postgres://{normalize_table_name(match.group(1))}"
            key = ("table_write", target, line_no)
            if key in seen:
                continue
            seen.add(key)
            quote = source_lines[line_no - 1].strip() if 1 <= line_no <= len(source_lines) else match.group(0)
            facts.append(build_fact(
                src, "table_write", "sql_query", src.subject_svc, "WRITES_TABLE_DIRECTLY",
                target, line_no, quote, {"function": func_map.get(line_no, "<module>")},
            ))
