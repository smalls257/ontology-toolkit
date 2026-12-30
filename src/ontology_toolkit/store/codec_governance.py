"""Lossless YAML codecs for governance proposals, ratification proofs, and drift alerts."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from ontology_toolkit.domain.evidence import DriftAlert, Proposal, Provenance, RatificationProof
from ontology_toolkit.domain.result import Err, Ok, Result
from ontology_toolkit.store.codec_evidence import decode_provenance, encode_provenance
from ontology_toolkit.store.codec_flow import decode_int, require_mapping


def encode_proposal(proposal: Proposal) -> dict[str, Any]:
    """Serialize a Proposal into a YAML-safe dictionary."""
    return {
        "proposal_id": proposal.proposal_id,
        "status": proposal.status,
        "context": proposal.context,
        "proposal_kind": proposal.proposal_kind,
        "target_name": proposal.target_name,
        "payload": dict(proposal.payload),
        "provenance": encode_provenance(proposal.provenance),
        "ttl_days": proposal.ttl_days,
        "ratification": _encode_ratification(proposal.ratification) if proposal.ratification else None,
        "superseded_by": proposal.superseded_by,
    }


def decode_proposal(raw: object) -> Result[Proposal]:
    """Reconstruct a Proposal from a plain dictionary."""
    required = ("proposal_id", "status", "context", "proposal_kind", "target_name", "provenance")
    map_res = require_mapping(raw, required, "invalid_proposal", "Proposal")
    if not map_res.is_ok:
        return map_res  # type: ignore[return-value]
    data = map_res.value
    prov_res = decode_provenance(data["provenance"])
    if not prov_res.is_ok:
        return prov_res  # type: ignore[return-value]
    rat_res = _decode_optional_ratification(data.get("ratification"))
    if not rat_res.is_ok:
        return rat_res  # type: ignore[return-value]
    payload_raw = data.get("payload")
    if payload_raw is not None and not isinstance(payload_raw, Mapping):
        return Err(error=f"Field 'payload' must be a mapping, got {type(payload_raw).__name__}", code="invalid_yaml_schema")
    ttl_res = decode_int(data.get("ttl_days"), 21, "ttl_days")
    if not ttl_res.is_ok:
        return ttl_res  # type: ignore[return-value]
    return Ok(_build_proposal(data, dict(payload_raw or {}), prov_res.value, ttl_res.value, rat_res.value))


def _build_proposal(
    raw: Mapping[str, Any],
    payload: dict[str, object],
    prov: Provenance,
    ttl_days: int,
    rat: RatificationProof | None,
) -> Proposal:
    return Proposal(
        proposal_id=str(raw["proposal_id"]),
        status=raw["status"],
        context=str(raw["context"]),
        proposal_kind=raw["proposal_kind"],
        target_name=str(raw["target_name"]),
        payload=payload,
        provenance=prov,
        ttl_days=ttl_days,
        ratification=rat,
        superseded_by=raw.get("superseded_by"),
    )


def _encode_ratification(rat: RatificationProof) -> dict[str, Any]:
    return {"policy": rat.policy, "actor": rat.actor, "evidence_uri": rat.evidence_uri, "ratified_at": rat.ratified_at}


def _decode_optional_ratification(raw: object) -> Result[RatificationProof | None]:
    if raw is None:
        return Ok(None)
    map_res = require_mapping(raw, ("policy", "actor"), "invalid_ratification", "RatificationProof")
    if not map_res.is_ok:
        return map_res  # type: ignore[return-value]
    data = map_res.value
    return Ok(
        RatificationProof(
            policy=str(data["policy"]),
            actor=str(data["actor"]),
            evidence_uri="" if data.get("evidence_uri") is None else str(data["evidence_uri"]),
            ratified_at="" if data.get("ratified_at") is None else str(data["ratified_at"]),
        )
    )


def encode_drift_alert(alert: DriftAlert) -> dict[str, Any]:
    """Serialize a DriftAlert into a YAML-safe dictionary."""
    return {
        "alert_id": alert.alert_id,
        "kind": alert.kind,
        "severity": alert.severity,
        "rule_id": alert.rule_id,
        "context": alert.context,
        "normative_rule": alert.normative_rule,
        "observed_detail": alert.observed_detail,
        "remediation": alert.remediation,
        "provenance": encode_provenance(alert.provenance),
        "quarantined": alert.quarantined,
        "ticket_ref": alert.ticket_ref,
    }


def decode_drift_alert(raw: object) -> Result[DriftAlert]:
    """Reconstruct a DriftAlert from a plain dictionary."""
    required = (
        "alert_id",
        "kind",
        "severity",
        "rule_id",
        "context",
        "normative_rule",
        "observed_detail",
        "remediation",
        "provenance",
    )
    map_res = require_mapping(raw, required, "invalid_drift_alert", "DriftAlert")
    if not map_res.is_ok:
        return map_res  # type: ignore[return-value]
    data = map_res.value
    prov_res = decode_provenance(data["provenance"])
    if not prov_res.is_ok:
        return prov_res  # type: ignore[return-value]
    return Ok(_build_drift_alert(data, prov_res.value))


def _build_drift_alert(raw: Mapping[str, Any], prov: Provenance) -> DriftAlert:
    return DriftAlert(
        alert_id=str(raw["alert_id"]),
        kind=raw["kind"],
        severity=raw["severity"],
        rule_id=str(raw["rule_id"]),
        context=str(raw["context"]),
        normative_rule=str(raw["normative_rule"]),
        observed_detail=str(raw["observed_detail"]),
        remediation=str(raw["remediation"]),
        provenance=prov,
        quarantined=bool(raw.get("quarantined", False)),
        ticket_ref=raw.get("ticket_ref"),
    )
