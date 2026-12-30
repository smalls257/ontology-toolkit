"""Deterministic token estimation and budget-preserving slice trimming."""

from __future__ import annotations

import json


def estimate_tokens(payload: object) -> int:
    """Estimate token count deterministically (~4 chars per JSON token)."""
    serialized = json.dumps(payload, sort_keys=True, default=str)
    return max(1, len(serialized) // 4)


def fit_slice_to_budget(payload: dict[str, object], token_budget: int) -> dict[str, object]:
    """Trim optional slice sections to fit token_budget while preserving mandatory sensors."""
    bounded_budget = max(1, token_budget)
    _trim_list_field(payload, "relations", bounded_budget)
    _trim_list_field(payload, "entities", bounded_budget)
    _trim_list_field(payload, "canonical_glossary", bounded_budget)
    payload["estimated_tokens"] = estimate_tokens(payload)
    return payload


def fit_blast_to_budget(payload: dict[str, object], token_budget: int) -> dict[str, object]:
    """Trim lower-priority blast-radius impacts to fit token_budget."""
    bounded_budget = max(1, token_budget)
    _trim_list_field(payload, "transitive_2hop_impacts", bounded_budget)
    _trim_non_critical_impacts(payload, bounded_budget)
    payload["estimated_tokens"] = estimate_tokens(payload)
    return payload


def _trim_list_field(payload: dict[str, object], key: str, token_budget: int) -> None:
    items = payload.get(key)
    if not isinstance(items, list):
        return
    while items and estimate_tokens(payload) > token_budget:
        items.pop()


def _trim_non_critical_impacts(payload: dict[str, object], token_budget: int) -> None:
    impacts = payload.get("direct_1hop_impacts")
    if not isinstance(impacts, list):
        return
    idx = len(impacts) - 1
    while idx >= 0 and estimate_tokens(payload) > token_budget:
        entry = impacts[idx]
        if isinstance(entry, dict) and entry.get("severity") != "critical_hidden_coupling":
            impacts.pop(idx)
        idx -= 1
