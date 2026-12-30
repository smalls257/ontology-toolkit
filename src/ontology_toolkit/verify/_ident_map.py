"""Collision-free TLA+ identifier sanitization and allocation."""

from __future__ import annotations

import re
from collections.abc import Sequence


def sanitize_ident(raw: str, fallback: str = "id") -> str:
    """Convert an arbitrary identifier into a valid TLA+ identifier."""
    cleaned = re.sub(r"[^A-Za-z0-9_]", "_", raw).strip("_")
    if not cleaned or not cleaned[0].isalpha():
        return f"{fallback}_{cleaned}" if cleaned else fallback
    return cleaned


def build_unique_ident_map(
    keys: Sequence[str],
    prefix: str,
    fallback: str = "id",
) -> dict[str, str]:
    """Map each distinct key to a unique, collision-free TLA+ variable name."""
    mapping: dict[str, str] = {}
    used: set[str] = set()
    for key in sorted(dict.fromkeys(keys)):
        base = f"{prefix}_{sanitize_ident(key, fallback=fallback)}"
        candidate = base
        suffix = 2
        while candidate in used:
            candidate = f"{base}_{suffix}"
            suffix += 1
        used.add(candidate)
        mapping[key] = candidate
    return mapping
