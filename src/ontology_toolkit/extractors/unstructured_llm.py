"""TBox-constrained LLM proposal extractor for unstructured text and docs."""

from __future__ import annotations

import json
import os
from collections.abc import Callable, Sequence
from typing import Any, Literal

import httpx

from ontology_toolkit.domain.evidence import Proposal, ProposalKind, Provenance
from ontology_toolkit.domain.identifiers import ScopedEntityId
from ontology_toolkit.domain.models import BoundedContextTBox
from ontology_toolkit.domain.result import Err, Ok, Result
from ontology_toolkit.extractors._shared import deterministic_id

CompletionFn = Callable[[str, str], Result[str]]

_VALID_PROPOSAL_KINDS: frozenset[str] = frozenset({"entity", "invariant", "flow", "alias", "relation"})


def build_http_completion_fn(
    base_url: str | None = None,
    api_key: str | None = None,
    model: str | None = None,
) -> Result[CompletionFn]:
    """Build an OpenAI-compatible HTTP completion function from args or env vars."""
    resolved_url = (base_url or os.environ.get("ONTOLOGY_LLM_BASE_URL", "")).strip()
    resolved_key = (api_key or os.environ.get("ONTOLOGY_LLM_API_KEY", "")).strip()
    resolved_model = (model or os.environ.get("ONTOLOGY_LLM_MODEL", "")).strip()
    if not resolved_url or not resolved_model:
        return Err(
            error="ONTOLOGY_LLM_BASE_URL and ONTOLOGY_LLM_MODEL must be configured",
            code="llm_not_configured",
        )
    endpoint = f"{resolved_url.rstrip('/')}/chat/completions"

    def _complete(system_prompt: str, user_prompt: str) -> Result[str]:
        return _post_chat_completion(endpoint, resolved_key, resolved_model, system_prompt, user_prompt)

    return Ok(_complete)


def extract_unstructured_proposals(
    source_uri: str,
    text: str,
    tboxes: Sequence[BoundedContextTBox],
    source_kind: Literal["adr", "unstructured"] = "unstructured",
    completion_fn: CompletionFn | None = None,
) -> Result[tuple[Proposal, ...]]:
    """Extract TBox-constrained, quote-verified proposals from unstructured text."""
    fn_res = Ok(completion_fn) if completion_fn is not None else build_http_completion_fn()
    if isinstance(fn_res, Err):
        return fn_res
    system_prompt = _build_system_prompt(tboxes)
    raw_res = fn_res.value(system_prompt, text)
    if isinstance(raw_res, Err):
        return raw_res
    items_res = _parse_json_items(raw_res.value)
    if isinstance(items_res, Err):
        return items_res
    return Ok(_verify_and_build_proposals(source_uri, text, source_kind, tboxes, items_res.value))


def _post_chat_completion(
    endpoint: str, api_key: str, model: str, system_prompt: str, user_prompt: str
) -> Result[str]:
    headers = {"Content-Type": "application/json", **({"Authorization": f"Bearer {api_key}"} if api_key else {})}
    payload = {
        "model": model,
        "temperature": 0,
        "messages": [{"role": "system", "content": system_prompt}, {"role": "user", "content": user_prompt}],
    }
    try:
        response = httpx.post(endpoint, headers=headers, json=payload, timeout=30.0)
        response.raise_for_status()
        return Ok(str(response.json()["choices"][0]["message"]["content"]))
    except (httpx.HTTPError, KeyError, IndexError, TypeError, ValueError) as exc:
        return Err(error=f"LLM completion request failed: {exc}", code="llm_request_failed")


def _build_system_prompt(tboxes: Sequence[BoundedContextTBox]) -> str:
    contexts = sorted({tb.context for tb in tboxes})
    entities = sorted({e.entity_id.canonical for tb in tboxes for e in tb.entities})
    return (
        "Extract ontology proposals as a JSON array of objects with keys: "
        "proposal_kind, target_context, target_entity, verbatim_quote, payload.\n"
        f"Allowed contexts ONLY: {', '.join(contexts) or 'none'}.\n"
        f"Allowed canonical entities ONLY: {', '.join(entities) or 'none'}.\n"
        "Every verbatim_quote MUST be an exact substring from the user text."
    )


def _parse_json_items(raw_json: str) -> Result[list[dict[str, Any]]]:
    cleaned = _strip_code_fence(raw_json.strip())
    try:
        parsed = json.loads(cleaned)
    except json.JSONDecodeError as exc:
        return Err(error=f"invalid LLM JSON output: {exc}", code="invalid_llm_output")
    if isinstance(parsed, dict) and isinstance(parsed.get("proposals"), list):
        parsed = parsed["proposals"]
    if not isinstance(parsed, list):
        return Err(error="LLM JSON output must be a list of proposals", code="invalid_llm_output")
    return Ok([item for item in parsed if isinstance(item, dict)])


def _strip_code_fence(raw: str) -> str:
    if not raw.startswith("```"):
        return raw
    lines = raw.splitlines()
    if len(lines) >= 2 and lines[-1].strip().startswith("```"):
        return "\n".join(lines[1:-1]).strip()
    return raw


def _verify_and_build_proposals(
    source_uri: str,
    text: str,
    source_kind: Literal["adr", "unstructured"],
    tboxes: Sequence[BoundedContextTBox],
    items: list[dict[str, Any]],
) -> tuple[Proposal, ...]:
    valid_contexts = {tb.context.lower() for tb in tboxes}
    valid_entities = {(e.entity_id.context.lower(), e.entity_id.name) for tb in tboxes for e in tb.entities}
    normalized_text = " ".join(text.split())
    proposals: list[Proposal] = []
    for idx, item in enumerate(items):
        prop = _verify_single_item(source_uri, normalized_text, source_kind, valid_contexts, valid_entities, item, idx)
        if prop is not None:
            proposals.append(prop)
    return tuple(proposals)


def _verify_single_item(
    source_uri: str,
    normalized_text: str,
    source_kind: Literal["adr", "unstructured"],
    valid_contexts: set[str],
    valid_entities: set[tuple[str, str]],
    item: dict[str, Any],
    idx: int,
) -> Proposal | None:
    kind = str(item.get("proposal_kind", "")).strip()
    quote = str(item.get("verbatim_quote", "")).strip()
    if kind not in _VALID_PROPOSAL_KINDS or not quote:
        return None
    if " ".join(quote.split()) not in normalized_text:
        return None
    target_id = _resolve_target_id(item, kind, valid_contexts, valid_entities)
    if target_id is None:
        return None
    return _build_proposal(source_uri, source_kind, kind, target_id, quote, item.get("payload"), idx)


def _resolve_target_id(
    item: dict[str, Any],
    kind: str,
    valid_contexts: set[str],
    valid_entities: set[tuple[str, str]],
) -> ScopedEntityId | None:
    ctx = str(item.get("target_context", "")).strip().lower()
    ent = str(item.get("target_entity", "")).strip()
    if "::" in ent and not ctx:
        parsed = ScopedEntityId.parse(ent)
        if isinstance(parsed, Err):
            return None
        ctx, ent = parsed.value.context, parsed.value.name
    if not ctx or not ent or ctx not in valid_contexts:
        return None
    if kind != "entity" and (ctx, ent) not in valid_entities:
        return None
    return ScopedEntityId(context=ctx, name=ent)


def _build_proposal(
    source_uri: str,
    source_kind: Literal["adr", "unstructured"],
    kind: str,
    target_id: ScopedEntityId,
    quote: str,
    raw_payload: Any,
    idx: int,
) -> Proposal:
    status = "assumption" if source_kind == "unstructured" else "proposed"
    tier = 0.60 if source_kind == "unstructured" else 0.75
    payload = dict(raw_payload) if isinstance(raw_payload, dict) else {}
    proposal_kind: ProposalKind = kind  # type: ignore[assignment]
    prop_id = deterministic_id("prop", target_id.context, kind, source_uri, str(idx), target_id.canonical)
    return Proposal(
        proposal_id=prop_id,
        status=status,
        context=target_id.context,
        proposal_kind=proposal_kind,
        target_name=target_id.canonical,
        payload=payload,
        provenance=Provenance(source_kind=source_kind, source_uri=source_uri, authority_tier=tier, verbatim_quote=quote),
    )
