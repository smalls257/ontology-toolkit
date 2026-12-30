"""Boolean and temporal-safety invariant evaluator for explicit-state BFS."""

from __future__ import annotations

from collections.abc import Mapping


def evaluate_invariants(
    invariants: tuple[str, ...],
    entity_states: Mapping[str, str],
) -> str | None:
    """Return the first violated invariant string, or None when all hold."""
    for rule in invariants:
        if not evaluate_invariant(rule, entity_states):
            return rule
    return None


def evaluate_invariant(rule: str, entity_states: Mapping[str, str]) -> bool:
    """Evaluate a single invariant expression against current entity states."""
    cleaned = rule.strip()
    if not cleaned:
        return True
    return _eval_bool_expr(cleaned, entity_states)


def _eval_bool_expr(expr: str, entity_states: Mapping[str, str]) -> bool:
    if expr.count("(") != expr.count(")"):
        raise ValueError(f"unbalanced parentheses in invariant: {expr!r}")
    text = _strip_outer_parens(expr.strip())
    imp_parts = _split_top_level(text, "=>")
    if len(imp_parts) > 1:
        antecedent = _eval_bool_expr(imp_parts[0], entity_states)
        if not antecedent:
            return True
        return _eval_bool_expr("=>".join(imp_parts[1:]), entity_states)
    or_parts = _split_top_level(text, "||")
    if len(or_parts) > 1:
        return any(_eval_bool_expr(part, entity_states) for part in or_parts)
    and_parts = _split_top_level(text, "&&")
    if len(and_parts) > 1:
        return all(_eval_bool_expr(part, entity_states) for part in and_parts)
    if text.startswith("!(") and text.endswith(")") and _parens_match(text[1:]):
        return not _eval_bool_expr(text[2:-1], entity_states)
    if text.startswith("!"):
        return not _eval_bool_expr(text[1:], entity_states)
    return _eval_atom(text, entity_states)


def _eval_atom(atom: str, entity_states: Mapping[str, str]) -> bool:
    if "!=" in atom:
        left, right = atom.split("!=", 1)
        if left.strip() and right.strip():
            return entity_states.get(left.strip()) != _unquote(right.strip())
    if "==" in atom:
        left, right = atom.split("==", 1)
        if left.strip() and right.strip():
            return entity_states.get(left.strip()) == _unquote(right.strip())
    raise ValueError(f"unsupported invariant atom: {atom!r}")


def _strip_outer_parens(text: str) -> str:
    while text.startswith("(") and text.endswith(")") and _parens_match(text):
        text = text[1:-1].strip()
    return text


def _parens_match(text: str) -> bool:
    depth = 0
    for idx, ch in enumerate(text):
        if ch == "(":
            depth += 1
        elif ch == ")":
            depth -= 1
            if depth == 0 and idx < len(text) - 1:
                return False
    return depth == 0


def _split_top_level(text: str, sep: str) -> list[str]:
    parts: list[str] = []
    depth = 0
    start = 0
    idx = 0
    while idx < len(text):
        ch = text[idx]
        if ch == "(":
            depth += 1
        elif ch == ")":
            depth -= 1
        elif depth == 0 and text.startswith(sep, idx):
            parts.append(text[start:idx])
            start = idx + len(sep)
            idx += len(sep)
            continue
        idx += 1
    parts.append(text[start:])
    return parts


def _unquote(value: str) -> str:
    if len(value) >= 2 and value[0] == value[-1] and value[0] in ("'", '"'):
        return value[1:-1]
    return value
