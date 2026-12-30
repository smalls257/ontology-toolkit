"""Constrained ADR Markdown extractor emitting unratified Proposal records."""

from __future__ import annotations

import re
from pathlib import Path

from ontology_toolkit.domain.evidence import Proposal, Provenance
from ontology_toolkit.domain.result import Err
from ontology_toolkit.extractors._shared import deterministic_id, read_utf8_text

_HEADING_RE = re.compile(r"^\s*#\s+(.+?)\s*$")
_STATUS_RE = re.compile(r"^\s*(?:\*\*)?Status(?:\*\*)?:\s*(.+?)\s*$", re.IGNORECASE)
_SCOPED_ENTITY_RE = re.compile(r"\b([A-Z][A-Za-z0-9_]*::[A-Z][A-Za-z0-9_]*)\b")
_MUST_RE = re.compile(r"\bMUST(?:\s+NOT)?\b")


def extract_adr_proposals(file_path: Path, context: str) -> tuple[Proposal, ...]:
    """Extract Context::Entity and MUST/MUST NOT proposals from an ADR Markdown file."""
    text_res = read_utf8_text(file_path)
    if isinstance(text_res, Err):
        return ()
    lines = text_res.value.splitlines()
    title = _parse_title(lines, file_path)
    adr_status = _parse_status(lines)
    tier = 0.90 if "accepted" in adr_status.lower() else 0.65
    entity_proposals = _extract_entity_proposals(file_path, context, lines, title, adr_status, tier)
    invariant_proposals = _extract_invariant_proposals(file_path, context, lines, title, adr_status, tier)
    return (*entity_proposals, *invariant_proposals)


def _parse_title(lines: list[str], file_path: Path) -> str:
    for line in lines:
        match = _HEADING_RE.match(line)
        if match:
            return match.group(1).strip()
    return file_path.stem


def _parse_status(lines: list[str]) -> str:
    for line in lines:
        match = _STATUS_RE.match(line)
        if match:
            return match.group(1).strip("* ").strip()
    return "Proposed"


def _extract_entity_proposals(
    file_path: Path,
    context: str,
    lines: list[str],
    title: str,
    adr_status: str,
    tier: float,
) -> list[Proposal]:
    seen: set[str] = set()
    proposals: list[Proposal] = []
    for line_no, line in enumerate(lines, start=1):
        for ref in _SCOPED_ENTITY_RE.findall(line):
            if ref in seen:
                continue
            seen.add(ref)
            proposals.append(_make_proposal(
                file_path, context, "entity", ref, line_no, line.strip(),
                {"adr_title": title, "adr_status": adr_status, "entity_ref": ref}, tier,
            ))
    return proposals


def _extract_invariant_proposals(
    file_path: Path,
    context: str,
    lines: list[str],
    title: str,
    adr_status: str,
    tier: float,
) -> list[Proposal]:
    proposals: list[Proposal] = []
    for line_no, line in enumerate(lines, start=1):
        cleaned = line.strip().lstrip("-* ").strip()
        if not cleaned or not _MUST_RE.search(cleaned):
            continue
        entities = tuple(dict.fromkeys(_SCOPED_ENTITY_RE.findall(cleaned)))
        target = f"{title.split(':')[0].strip()}:L{line_no}"
        proposals.append(_make_proposal(
            file_path, context, "invariant", target, line_no, cleaned,
            {"adr_title": title, "adr_status": adr_status, "rule": cleaned, "entities": list(entities)}, tier,
        ))
    return proposals


def _make_proposal(
    file_path: Path,
    context: str,
    proposal_kind: str,
    target_name: str,
    line_no: int,
    quote: str,
    payload: dict[str, object],
    tier: float,
) -> Proposal:
    proposal_id = deterministic_id("prop", context, proposal_kind, str(file_path), str(line_no), target_name)
    return Proposal(
        proposal_id=proposal_id,
        status="proposed",
        context=context,
        proposal_kind=proposal_kind,  # type: ignore[arg-type]
        target_name=target_name,
        payload=payload,
        provenance=Provenance(
            source_kind="adr",
            source_uri=str(file_path),
            line_number=line_no,
            authority_tier=tier,
            verbatim_quote=quote,
        ),
    )
