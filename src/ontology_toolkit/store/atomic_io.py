"""Atomic YAML and JSONL file I/O helpers for .ontology/ workspace storage."""

from __future__ import annotations

import json
import os
import tempfile
from collections.abc import Callable, Mapping
from pathlib import Path
from typing import TypeVar

import yaml

from ontology_toolkit.domain.result import Err, Ok, Result
from ontology_toolkit.store.codec_flow import decode_seq

T = TypeVar("T")


def atomic_write_text(target: Path, content: str) -> Result[Path]:
    """Write text to a sibling temp file and atomically replace target."""
    tmp_path: Path | None = None
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        fd, raw_tmp = tempfile.mkstemp(dir=target.parent, prefix=f".{target.name}.", suffix=".tmp")
        tmp_path = Path(raw_tmp)
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(content)
        os.replace(tmp_path, target)
        return Ok(target)
    except OSError as exc:
        if tmp_path is not None:
            tmp_path.unlink(missing_ok=True)
        return Err(error=f"atomic write failed for {target}: {exc}", code="io_error")


def load_yaml_item(path: Path, decoder: Callable[[object], Result[T]]) -> Result[T]:
    """Read and decode a single YAML object from path."""
    try:
        raw = yaml.safe_load(path.read_text(encoding="utf-8"))
    except (OSError, yaml.YAMLError) as exc:
        return Err(error=f"failed to read YAML {path}: {exc}", code="yaml_read_error")
    return decoder(raw)


def load_yaml_list(path: Path, decoder: Callable[[object], Result[T]]) -> Result[tuple[T, ...]]:
    """Read and decode a YAML list from path, returning () if missing or empty."""
    if not path.exists():
        return Ok(())
    try:
        raw = yaml.safe_load(path.read_text(encoding="utf-8"))
    except (OSError, yaml.YAMLError) as exc:
        return Err(error=f"failed to read YAML {path}: {exc}", code="yaml_read_error")
    if raw is None:
        return Ok(())
    return decode_seq(raw, decoder)


def load_yaml_str_map(path: Path) -> Result[dict[str, str]]:
    """Read a flat string-to-string YAML mapping, returning {} if missing or empty."""
    if not path.exists():
        return Ok({})
    try:
        raw = yaml.safe_load(path.read_text(encoding="utf-8"))
    except (OSError, yaml.YAMLError) as exc:
        return Err(error=f"failed to read YAML {path}: {exc}", code="yaml_read_error")
    if raw is None:
        return Ok({})
    if not isinstance(raw, Mapping):
        return Err(error=f"expected YAML mapping in {path}", code="invalid_yaml_mapping")
    return Ok({str(k): str(v) for k, v in raw.items()})


def load_jsonl_items(path: Path, decoder: Callable[[object], Result[T]]) -> Result[tuple[T, ...]]:
    """Read and decode a JSONL file line by line."""
    try:
        raw_lines = path.read_text(encoding="utf-8").splitlines()
    except OSError as exc:
        return Err(error=f"failed to read JSONL {path}: {exc}", code="io_error")
    return decode_jsonl_lines(raw_lines, decoder, path)


def decode_jsonl_lines(lines: list[str], decoder: Callable[[object], Result[T]], path: Path) -> Result[tuple[T, ...]]:
    """Decode non-empty JSONL lines, failing loudly on any malformed line."""
    items: list[T] = []
    for idx, line in enumerate(lines, start=1):
        stripped = line.strip()
        if not stripped:
            continue
        try:
            parsed = json.loads(stripped)
        except json.JSONDecodeError as exc:
            return Err(error=f"invalid JSON on line {idx} of {path}: {exc}", code="json_decode_error")
        res = decoder(parsed)
        if not res.is_ok:
            return res  # type: ignore[return-value]
        items.append(res.value)
    return Ok(tuple(items))
