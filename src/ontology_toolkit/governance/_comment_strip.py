"""Line-preserving comment and docstring stripping for in-memory contract linting."""

from __future__ import annotations

import ast
import io
import tokenize

_Span = tuple[int, int, int, int]


def strip_comments_preserving_lines(file_path: str, source_text: str) -> str:
    """Blank comments (and Python docstrings) with spaces while keeping 1-based line numbers exact."""
    if not source_text:
        return source_text
    if file_path.lower().endswith(".py"):
        return _strip_python_comments(source_text)
    return _strip_c_and_sql_comments(source_text)


def _strip_python_comments(source_text: str) -> str:
    spans = _collect_python_docstring_spans(source_text)
    try:
        tokens = tokenize.generate_tokens(io.StringIO(source_text).readline)
        for tok in tokens:
            if tok.type == tokenize.COMMENT:
                spans.append((tok.start[0], tok.start[1], tok.end[0], tok.end[1]))
    except (tokenize.TokenError, IndentationError):
        return _blank_spans(source_text, spans)
    return _blank_spans(source_text, spans)


def _collect_python_docstring_spans(source_text: str) -> list[_Span]:
    try:
        tree = ast.parse(source_text)
    except SyntaxError:
        return []
    spans: list[_Span] = []
    for node in ast.walk(tree):
        if not isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        if not node.body:
            continue
        first = node.body[0]
        if (
            isinstance(first, ast.Expr)
            and isinstance(first.value, ast.Constant)
            and isinstance(first.value.value, str)
            and first.value.end_lineno is not None
            and first.value.end_col_offset is not None
        ):
            spans.append((first.value.lineno, first.value.col_offset, first.value.end_lineno, first.value.end_col_offset))
    return spans


def _blank_spans(source_text: str, spans: list[_Span]) -> str:
    if not spans:
        return source_text
    lines = [list(line) for line in source_text.splitlines(keepends=True)]
    for start_row, start_col, end_row, end_col in spans:
        for row_idx in range(start_row - 1, min(end_row, len(lines))):
            chars = lines[row_idx]
            col_start = start_col if row_idx == start_row - 1 else 0
            col_end = end_col if row_idx == end_row - 1 else len(chars)
            for col_idx in range(col_start, min(col_end, len(chars))):
                if chars[col_idx] not in ("\r", "\n"):
                    chars[col_idx] = " "
    return "".join("".join(chars) for chars in lines)


def _strip_c_and_sql_comments(source_text: str) -> str:
    out: list[str] = []
    idx = 0
    length = len(source_text)
    quote: str | None = None
    while idx < length:
        ch = source_text[idx]
        if quote is not None:
            idx, quote = _consume_string_char(source_text, idx, quote, out)
            continue
        nxt = source_text[idx + 1] if idx + 1 < length else ""
        if ch == "/" and nxt == "*":
            idx = _consume_block_comment(source_text, idx, out)
        elif (ch == "/" and nxt == "/") or (ch == "-" and nxt == "-"):
            idx = _consume_line_comment(source_text, idx, out)
        else:
            if ch in ("'", '"', "`"):
                quote = ch
            out.append(ch)
            idx += 1
    return "".join(out)


def _consume_string_char(source_text: str, idx: int, quote: str, out: list[str]) -> tuple[int, str | None]:
    ch = source_text[idx]
    out.append(ch)
    if ch == "\\" and idx + 1 < len(source_text):
        out.append(source_text[idx + 1])
        return idx + 2, quote
    if ch == quote:
        return idx + 1, None
    return idx + 1, quote


def _consume_block_comment(source_text: str, idx: int, out: list[str]) -> int:
    out.extend((" ", " "))
    idx += 2
    length = len(source_text)
    while idx < length:
        ch = source_text[idx]
        if ch == "*" and idx + 1 < length and source_text[idx + 1] == "/":
            out.extend((" ", " "))
            return idx + 2
        out.append(ch if ch in ("\r", "\n") else " ")
        idx += 1
    return idx


def _consume_line_comment(source_text: str, idx: int, out: list[str]) -> int:
    length = len(source_text)
    while idx < length and source_text[idx] not in ("\r", "\n"):
        out.append(" ")
        idx += 1
    return idx
