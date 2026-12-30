"""Deterministic tree-sitter AST symbol, embedded SQL, and ORM extractors."""

from __future__ import annotations

from pathlib import Path

from ontology_toolkit.domain.evidence import ObservedFact
from ontology_toolkit.domain.result import Err
from ontology_toolkit.extractors._shared import SourceCtx, build_fact, read_utf8_text
from ontology_toolkit.extractors._sql_patterns import scan_sql_block
from ontology_toolkit.extractors.orm_patterns import extract_orm_facts
from ontology_toolkit.extractors.ts_ast import AstParseResult, AstSymbol, build_function_map, parse_code_ast


def extract_code_and_sql_facts(
    file_path: Path, context: str, repo_name: str = "", git_sha: str = ""
) -> tuple[ObservedFact, ...]:
    """Extract AST symbols, embedded SQL, and ORM table read/write facts."""
    text_res = read_utf8_text(file_path)
    if isinstance(text_res, Err):
        return ()
    src = SourceCtx(file_path=file_path, context=context, repo_name=repo_name, git_sha=git_sha)
    parsed = parse_code_ast(file_path, text_res.value)
    func_map = build_function_map(parsed.function_spans)
    symbols = _symbols_to_facts(src, parsed.symbols)
    sql_facts = _extract_sql_facts(src, parsed, text_res.value.splitlines(), func_map)
    orm_facts = extract_orm_facts(src, parsed.comment_stripped_text, func_map)
    return (*symbols, *sql_facts, *orm_facts)


def _symbols_to_facts(src: SourceCtx, symbols: tuple[AstSymbol, ...]) -> tuple[ObservedFact, ...]:
    return tuple(
        build_fact(
            src,
            "symbol",
            "code_ast",
            src.subject_svc,
            f"DEFINES_{sym.kind.upper()}",
            sym.name,
            sym.start_line,
            sym.quote,
            {"symbol_kind": sym.kind, "file": src.file_path.name},
        )
        for sym in symbols
    )


def _extract_sql_facts(
    src: SourceCtx,
    parsed: AstParseResult,
    source_lines: list[str],
    func_map: dict[int, str],
) -> tuple[ObservedFact, ...]:
    facts: list[ObservedFact] = []
    if parsed.has_error:
        scan_sql_block(src, parsed.comment_stripped_text, 1, source_lines, func_map, facts)
    else:
        for literal in parsed.string_literals:
            scan_sql_block(src, literal.text, literal.start_line, source_lines, func_map, facts)
    facts.sort(key=lambda fact: fact.provenance.line_number or 0)
    return tuple(facts)
