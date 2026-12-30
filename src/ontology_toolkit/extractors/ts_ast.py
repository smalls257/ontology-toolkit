"""Tree-sitter multi-language AST symbol, span, and string-literal extractor."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import tree_sitter

from ontology_toolkit.extractors._ast_langs import (
    FUNC_NODE_TYPES,
    STRING_NODE_TYPES,
    is_arrow_declarator,
    language_for_suffix,
    symbol_kind,
)


@dataclass(frozen=True)
class AstSymbol:
    name: str
    kind: str
    start_line: int
    end_line: int
    quote: str


@dataclass(frozen=True)
class AstStringLiteral:
    text: str
    start_line: int
    end_line: int


@dataclass(frozen=True)
class AstParseResult:
    symbols: tuple[AstSymbol, ...]
    function_spans: tuple[tuple[str, int, int], ...]
    string_literals: tuple[AstStringLiteral, ...]
    comment_stripped_text: str
    has_error: bool


def parse_code_ast(file_path: Path, text: str) -> AstParseResult:
    """Parse Python, TypeScript/TSX, or C# source into AST symbols, spans, and strings."""
    suffix = file_path.suffix.lower()
    language = language_for_suffix(suffix)
    if language is None:
        return AstParseResult((), (), (), text, False)
    source_bytes = text.encode("utf-8")
    tree = tree_sitter.Parser(language).parse(source_bytes)
    lines = text.splitlines()
    symbols: list[AstSymbol] = []
    func_spans: list[tuple[str, int, int]] = []
    strings: list[AstStringLiteral] = []
    comment_ranges: list[tuple[int, int]] = []
    _walk_node(tree.root_node, suffix, lines, symbols, func_spans, strings, comment_ranges)
    stripped = _strip_comment_bytes(source_bytes, comment_ranges)
    return AstParseResult(tuple(symbols), tuple(func_spans), tuple(strings), stripped, tree.root_node.has_error)


def build_function_map(function_spans: tuple[tuple[str, int, int], ...]) -> dict[int, str]:
    """Map 1-based line numbers to their innermost enclosing function name."""
    ordered = sorted(function_spans, key=lambda span: (span[1], -(span[2] - span[1])))
    func_map: dict[int, str] = {}
    for name, start_line, end_line in ordered:
        for line_no in range(start_line, end_line + 1):
            func_map[line_no] = name
    return func_map


def _walk_node(
    node: tree_sitter.Node,
    suffix: str,
    lines: list[str],
    symbols: list[AstSymbol],
    func_spans: list[tuple[str, int, int]],
    strings: list[AstStringLiteral],
    comment_ranges: list[tuple[int, int]],
    parent: tree_sitter.Node | None = None,
) -> None:
    if node.type == "comment":
        comment_ranges.append((node.start_byte, node.end_byte))
        return
    if suffix == ".py" and _is_python_docstring(node, parent):
        return
    _collect_symbol_and_span(node, suffix, lines, symbols, func_spans)
    if node.type in STRING_NODE_TYPES:
        strings.append(AstStringLiteral(
            text=node.text.decode("utf-8", errors="replace"),
            start_line=node.start_point.row + 1,
            end_line=node.end_point.row + 1,
        ))
    for child in node.children:
        _walk_node(child, suffix, lines, symbols, func_spans, strings, comment_ranges, node)


def _is_python_docstring(node: tree_sitter.Node, parent: tree_sitter.Node | None) -> bool:
    if node.type != "expression_statement" or parent is None:
        return False
    if parent.type not in {"module", "block"}:
        return False
    if parent.type == "block" and (
        parent.parent is None or parent.parent.type not in {"class_definition", "function_definition"}
    ):
        return False
    first_stmt = next((c for c in parent.children if c.type != "comment"), None)
    return (
        first_stmt is not None
        and first_stmt.id == node.id
        and len(node.named_children) == 1
        and node.named_children[0].type == "string"
    )


def _collect_symbol_and_span(
    node: tree_sitter.Node,
    suffix: str,
    lines: list[str],
    symbols: list[AstSymbol],
    func_spans: list[tuple[str, int, int]],
) -> None:
    sym = _extract_symbol(node, suffix, lines)
    if sym is None:
        return
    symbols.append(sym)
    if node.type in FUNC_NODE_TYPES or is_arrow_declarator(node):
        func_spans.append((sym.name, sym.start_line, sym.end_line))


def _extract_symbol(node: tree_sitter.Node, suffix: str, lines: list[str]) -> AstSymbol | None:
    kind = symbol_kind(node, suffix)
    if kind is None:
        return None
    name_node = node.child_by_field_name("name")
    if name_node is None or name_node.text is None:
        return None
    start_line = node.start_point.row + 1
    end_line = node.end_point.row + 1
    quote = lines[start_line - 1].strip() if start_line <= len(lines) else ""
    return AstSymbol(name_node.text.decode("utf-8", errors="replace"), kind, start_line, end_line, quote)


def _strip_comment_bytes(source_bytes: bytes, comment_ranges: list[tuple[int, int]]) -> str:
    if not comment_ranges:
        return source_bytes.decode("utf-8", errors="replace")
    buf = bytearray(source_bytes)
    for start, end in comment_ranges:
        for idx in range(start, min(end, len(buf))):
            if buf[idx] != 10:
                buf[idx] = 32
    return buf.decode("utf-8", errors="replace")
