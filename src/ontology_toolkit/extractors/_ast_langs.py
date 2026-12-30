"""Tree-sitter language bindings and symbol-kind mappings for Python, TS/TSX, and C#."""

from __future__ import annotations

import tree_sitter
import tree_sitter_c_sharp
import tree_sitter_python
import tree_sitter_typescript

_TS_SYMBOL_KINDS: dict[str, str] = {
    "class_declaration": "class",
    "interface_declaration": "interface",
    "enum_declaration": "enum",
    "function_declaration": "function",
    "method_definition": "method",
}
_CS_SYMBOL_KINDS: dict[str, str] = {
    "class_declaration": "class",
    "interface_declaration": "interface",
    "record_declaration": "record",
    "struct_declaration": "struct",
    "enum_declaration": "enum",
    "method_declaration": "method",
    "local_function_statement": "function",
}
FUNC_NODE_TYPES = frozenset({
    "function_definition", "function_declaration", "method_definition", "method_declaration", "local_function_statement",
})
STRING_NODE_TYPES = frozenset({
    "string", "template_string", "string_literal", "verbatim_string_literal",
    "interpolated_string_expression", "raw_string_literal",
})


def language_for_suffix(suffix: str) -> tree_sitter.Language | None:
    if suffix == ".py":
        return tree_sitter.Language(tree_sitter_python.language())
    if suffix == ".ts":
        return tree_sitter.Language(tree_sitter_typescript.language_typescript())
    if suffix == ".tsx":
        return tree_sitter.Language(tree_sitter_typescript.language_tsx())
    if suffix == ".cs":
        return tree_sitter.Language(tree_sitter_c_sharp.language())
    return None


def symbol_kind(node: tree_sitter.Node, suffix: str) -> str | None:
    if suffix == ".py":
        if node.type == "class_definition":
            return "class"
        return "function" if node.type == "function_definition" else None
    if suffix in {".ts", ".tsx"}:
        return "function" if is_arrow_declarator(node) else _TS_SYMBOL_KINDS.get(node.type)
    if suffix == ".cs":
        return _CS_SYMBOL_KINDS.get(node.type)
    return None


def is_arrow_declarator(node: tree_sitter.Node) -> bool:
    if node.type != "variable_declarator":
        return False
    value_node = node.child_by_field_name("value")
    return value_node is not None and value_node.type == "arrow_function"
