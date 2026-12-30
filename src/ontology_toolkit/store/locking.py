"""POSIX advisory file locking for cross-process .ontology/ coordination."""

from __future__ import annotations

import fcntl
import os
import threading
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

_THREAD_LOCKS = threading.local()


def _held_locks() -> dict[Path, list[int]]:
    held: dict[Path, list[int]] | None = getattr(_THREAD_LOCKS, "held", None)
    if held is None:
        held = {}
        _THREAD_LOCKS.held = held
    return held


@contextmanager
def workspace_lock(ontology_dir: Path, *, create: bool = False) -> Iterator[None]:
    """Acquire a thread-reentrant exclusive POSIX flock on .ontology/.lock."""
    if not create and not ontology_dir.is_dir():
        yield
        return
    ontology_dir.mkdir(parents=True, exist_ok=True)
    lock_path = (ontology_dir / ".lock").resolve()
    held = _held_locks()
    if lock_path in held:
        held[lock_path][1] += 1
        try:
            yield
        finally:
            held[lock_path][1] -= 1
        return
    fd = os.open(str(lock_path), os.O_CREAT | os.O_RDWR, 0o644)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
        held[lock_path] = [fd, 1]
        try:
            yield
        finally:
            held[lock_path][1] -= 1
            if held[lock_path][1] == 0:
                del held[lock_path]
                fcntl.flock(fd, fcntl.LOCK_UN)
    finally:
        os.close(fd)
