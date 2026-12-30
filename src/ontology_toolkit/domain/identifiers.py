"""Bounded-context scoped identifiers preventing cross-service God Class merges."""

from __future__ import annotations

from collections import Counter
from collections.abc import Iterable
from dataclasses import dataclass

from ontology_toolkit.domain.result import Err, Ok, Result


@dataclass(frozen=True, order=True)
class ScopedEntityId:
    context: str
    name: str
    display_context: str = ""

    def __post_init__(self) -> None:
        if not self.display_context:
            object.__setattr__(self, "display_context", self.context.capitalize())

    @property
    def canonical(self) -> str:
        return f"{self.display_context}::{self.name}"

    def __str__(self) -> str:
        return self.canonical

    @classmethod
    def parse(cls, raw: str) -> Result[ScopedEntityId]:
        cleaned = raw.strip()
        if "::" not in cleaned:
            return Err(
                error=f"entity identifier {raw!r} must be context-scoped as 'Context::Entity'",
                code="unscoped_entity_id",
            )
        left, right = cleaned.split("::", 1)
        ctx = left.strip().lower()
        ent = right.strip()
        if not ctx or not ent or "::" in ent:
            return Err(error=f"malformed scoped entity identifier: {raw!r}", code="invalid_entity_id")
        return Ok(cls(context=ctx, name=ent, display_context=left.strip()))


def normalize_store_ref(raw: str) -> str:
    """Canonicalize store URIs (`postgres://billing/invoices`, `billing.invoices`) to `billing.invoices`."""
    cleaned = raw.strip().strip("\"'`").lower()
    if "://" in cleaned:
        cleaned = cleaned.split("://", 1)[1]
    cleaned = cleaned.strip("/").replace("/", ".")
    return cleaned.replace('"', "").replace("`", "")


def normalize_actor_ref(raw: str) -> str:
    """Canonicalize service/actor identifiers (`svc:billing-api`, `billing-api`) to `billing-api`."""
    cleaned = raw.strip().lower()
    for prefix in ("svc:", "service:", "app:"):
        if cleaned.startswith(prefix):
            return cleaned[len(prefix) :].strip()
    return cleaned


def compute_unambiguous_bare_tables(stores: Iterable[str]) -> frozenset[str]:
    """Return bare table names (`invoices`) that map uniquely across declared primary stores."""
    counts: Counter[str] = Counter()
    for store in stores:
        norm = normalize_store_ref(store)
        if norm:
            counts[norm.split(".")[-1]] += 1
    return frozenset(bare for bare, count in counts.items() if count == 1)


def stores_match(
    store_a: str,
    store_b: str,
    unambiguous_bare_tables: Iterable[str] = (),
) -> bool:
    """Match normalized stores exactly, or by bare table name when one side is unqualified and unambiguous."""
    na = normalize_store_ref(store_a)
    nb = normalize_store_ref(store_b)
    if not na or not nb:
        return False
    if na == nb:
        return True
    if ("." in na) == ("." in nb):
        return False
    bare_a = na.split(".")[-1]
    bare_b = nb.split(".")[-1]
    return bare_a == bare_b and bare_a in set(unambiguous_bare_tables)
