"""Functional result types (`Ok[T] | Err`) for explicit failure handling.

Prevents Silent Fallback by making expected domain failures visible in function
signatures rather than overloading `None` or throwing control-flow exceptions.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Generic, TypeVar

T = TypeVar("T")


@dataclass(frozen=True)
class Ok(Generic[T]):
    value: T

    @property
    def is_ok(self) -> bool:
        return True


@dataclass(frozen=True)
class Err:
    error: str
    code: str = "domain_error"

    @property
    def is_ok(self) -> bool:
        return False


type Result[T] = Ok[T] | Err
