"""Shared deterministic ID, table normalization, and fact-building helpers."""

from __future__ import annotations

import hashlib
from dataclasses import dataclass
from pathlib import Path

from ontology_toolkit.domain.evidence import ObservedFact, ObservedFactKind, Provenance, SourceKind
from ontology_toolkit.domain.result import Err, Ok, Result


@dataclass(frozen=True)
class SourceCtx:
    file_path: Path
    context: str
    repo_name: str = ""
    git_sha: str = ""

    @property
    def subject_svc(self) -> str:
        return f"svc:{self.repo_name or self.context}"


def deterministic_id(prefix: str, *parts: str) -> str:
    joined = "|".join(parts)
    digest = hashlib.sha256(joined.encode("utf-8")).hexdigest()[:16]
    return f"{prefix}-{digest}"


def normalize_table_name(raw_name: str) -> str:
    return raw_name.strip().strip('"`[];,()').lower()


def read_utf8_text(file_path: Path) -> Result[str]:
    try:
        return Ok(file_path.read_text(encoding="utf-8"))
    except OSError as exc:
        return Err(error=f"failed to read {file_path}: {exc}", code="io_error")
    except UnicodeDecodeError as exc:
        return Err(error=f"non-utf8 file {file_path}: {exc}", code="decode_error")


def build_fact(
    src: SourceCtx,
    kind: ObservedFactKind,
    source_kind: SourceKind,
    subject: str,
    predicate: str,
    target: str,
    line_number: int | None,
    verbatim_quote: str,
    metadata: dict[str, str] | None = None,
) -> ObservedFact:
    fact_id = deterministic_id(kind, src.context, subject, str(src.file_path), str(line_number or 0), target)
    return ObservedFact(
        fact_id=fact_id,
        kind=kind,
        context=src.context,
        subject=subject,
        predicate=predicate,
        target=target,
        provenance=Provenance(
            source_kind=source_kind,
            source_uri=str(src.file_path),
            repo_name=src.repo_name,
            git_sha=src.git_sha,
            line_number=line_number,
            authority_tier=1.0,
            verbatim_quote=verbatim_quote,
        ),
        metadata=metadata or {},
    )
