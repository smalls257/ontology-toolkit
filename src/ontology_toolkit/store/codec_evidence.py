"""Lossless YAML/JSONL codecs for provenance, observed facts, and coverage status."""

from __future__ import annotations

from typing import Any

from ontology_toolkit.domain.evidence import ObservedFact, Provenance
from ontology_toolkit.domain.result import Err, Ok, Result
from ontology_toolkit.domain.verification import CoverageStatus
from ontology_toolkit.store.codec_flow import decode_str_map, decode_str_seq, require_mapping


def encode_provenance(prov: Provenance) -> dict[str, Any]:
    """Serialize a Provenance record."""
    return {
        "source_kind": prov.source_kind,
        "source_uri": prov.source_uri,
        "repo_name": prov.repo_name,
        "git_sha": prov.git_sha,
        "line_number": prov.line_number,
        "authority_tier": prov.authority_tier,
        "verbatim_quote": prov.verbatim_quote,
        "captured_at": prov.captured_at,
    }


def decode_provenance(raw: object) -> Result[Provenance]:
    """Reconstruct a Provenance record from a plain dictionary."""
    map_res = require_mapping(raw, ("source_kind", "source_uri"), "invalid_provenance", "Provenance")
    if not map_res.is_ok:
        return map_res  # type: ignore[return-value]
    data = map_res.value
    line_num = data.get("line_number")
    if line_num is not None and (isinstance(line_num, bool) or not isinstance(line_num, int)):
        return Err(error="Field 'line_number' must be an integer or null", code="invalid_yaml_schema")
    tier_raw = data.get("authority_tier", 1.0)
    if tier_raw is None:
        tier_raw = 1.0
    if isinstance(tier_raw, bool) or not isinstance(tier_raw, (int, float)):
        return Err(error="Field 'authority_tier' must be numeric", code="invalid_yaml_schema")
    return Ok(
        Provenance(
            source_kind=data["source_kind"],
            source_uri=str(data["source_uri"]),
            repo_name="" if data.get("repo_name") is None else str(data["repo_name"]),
            git_sha="" if data.get("git_sha") is None else str(data["git_sha"]),
            line_number=line_num,
            authority_tier=float(tier_raw),
            verbatim_quote="" if data.get("verbatim_quote") is None else str(data["verbatim_quote"]),
            captured_at="" if data.get("captured_at") is None else str(data["captured_at"]),
        )
    )


def encode_observed_fact(fact: ObservedFact) -> dict[str, Any]:
    """Serialize an ObservedFact into a JSONL-safe dictionary."""
    return {
        "fact_id": fact.fact_id,
        "kind": fact.kind,
        "context": fact.context,
        "subject": fact.subject,
        "predicate": fact.predicate,
        "target": fact.target,
        "provenance": encode_provenance(fact.provenance),
        "metadata": dict(fact.metadata),
    }


def decode_observed_fact(raw: object) -> Result[ObservedFact]:
    """Reconstruct an ObservedFact from a plain dictionary."""
    required = ("fact_id", "kind", "context", "subject", "predicate", "target", "provenance")
    map_res = require_mapping(raw, required, "invalid_observed_fact", "ObservedFact")
    if not map_res.is_ok:
        return map_res  # type: ignore[return-value]
    data = map_res.value
    prov_res = decode_provenance(data["provenance"])
    if not prov_res.is_ok:
        return prov_res  # type: ignore[return-value]
    meta_res = decode_str_map(data.get("metadata"), "metadata")
    if not meta_res.is_ok:
        return meta_res  # type: ignore[return-value]
    return Ok(
        ObservedFact(
            fact_id=str(data["fact_id"]),
            kind=data["kind"],
            context=str(data["context"]),
            subject=str(data["subject"]),
            predicate=str(data["predicate"]),
            target=str(data["target"]),
            provenance=prov_res.value,
            metadata=meta_res.value,
        )
    )


def encode_coverage(coverage: CoverageStatus) -> dict[str, Any]:
    """Serialize a CoverageStatus into a YAML-safe dictionary."""
    return {
        "state": coverage.state,
        "indexed_repos": list(coverage.indexed_repos),
        "unindexed_repos": list(coverage.unindexed_repos),
        "note": coverage.note,
    }


def decode_coverage(raw: object) -> Result[CoverageStatus]:
    """Reconstruct a CoverageStatus from a plain dictionary."""
    map_res = require_mapping(raw, ("state",), "invalid_coverage", "CoverageStatus")
    if not map_res.is_ok:
        return map_res  # type: ignore[return-value]
    data = map_res.value
    idx_res = decode_str_seq(data.get("indexed_repos"), "indexed_repos")
    if not idx_res.is_ok:
        return idx_res  # type: ignore[return-value]
    unidx_res = decode_str_seq(data.get("unindexed_repos"), "unindexed_repos")
    if not unidx_res.is_ok:
        return unidx_res  # type: ignore[return-value]
    return Ok(
        CoverageStatus(
            state=data["state"],
            indexed_repos=idx_res.value,
            unindexed_repos=unidx_res.value,
            note="" if data.get("note") is None else str(data["note"]),
        )
    )
