"""Non-destructive TBox bootstrap and additive multi-repo scan merge helpers."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import replace

from ontology_toolkit.cli.formatting import fail_cli, unwrap_or_exit
from ontology_toolkit.domain import BoundedContextTBox, CoverageStatus, EntitySpec, ObservedFact, Ok, Proposal
from ontology_toolkit.store import OntologyWorkspace


def merge_bootstrapped_tboxes(
    existing_tboxes: Sequence[BoundedContextTBox],
    bootstrapped: Sequence[BoundedContextTBox],
) -> tuple[BoundedContextTBox, ...]:
    """Merge bootstrapped draft TBoxes into existing TBoxes without clobbering curated fields."""
    existing_by_ctx = {tb.context.strip().lower(): tb for tb in existing_tboxes}
    merged: list[BoundedContextTBox] = []
    for draft in bootstrapped:
        existing = existing_by_ctx.get(draft.context.strip().lower())
        merged.append(_merge_single_tbox(existing, draft) if existing is not None else draft)
    return tuple(merged)


def _merge_single_tbox(existing: BoundedContextTBox, draft: BoundedContextTBox) -> BoundedContextTBox:
    draft_by_name = {entity.entity_id.name.lower(): entity for entity in draft.entities}
    existing_names = {entity.entity_id.name.lower() for entity in existing.entities}
    merged_entities: list[EntitySpec] = [
        _merge_existing_entity(entity, draft_by_name.get(entity.entity_id.name.lower()))
        for entity in existing.entities
    ]
    for draft_entity in draft.entities:
        if draft_entity.entity_id.name.lower() not in existing_names:
            merged_entities.append(draft_entity)
    return replace(existing, entities=tuple(merged_entities))


def _merge_existing_entity(existing: EntitySpec, draft: EntitySpec | None) -> EntitySpec:
    if draft is None or not draft.implemented_by:
        return existing
    merged_impl = tuple(dict.fromkeys((*existing.implemented_by, *draft.implemented_by)))
    if merged_impl == existing.implemented_by:
        return existing
    return replace(existing, implemented_by=merged_impl)


def merge_scan_facts(
    existing_facts: Sequence[ObservedFact],
    scanned_facts: Sequence[ObservedFact],
    scanned_repo_names: set[str],
) -> tuple[ObservedFact, ...]:
    """Preserve facts from previously scanned repos while replacing facts for newly scanned repos."""
    preserved = tuple(fact for fact in existing_facts if fact.provenance.repo_name not in scanned_repo_names)
    return preserved + tuple(scanned_facts)


def merge_scan_coverage(
    existing_cov: CoverageStatus | None,
    scanned_cov: CoverageStatus,
) -> CoverageStatus:
    """Merge indexed/unindexed repository coverage across sequential `ont scan` invocations."""
    prev_indexed = existing_cov.indexed_repos if existing_cov is not None else ()
    prev_unindexed = existing_cov.unindexed_repos if existing_cov is not None else ()
    merged_indexed = tuple(dict.fromkeys((*prev_indexed, *scanned_cov.indexed_repos)))
    merged_unindexed = tuple(
        dict.fromkeys(repo for repo in (*prev_unindexed, *scanned_cov.unindexed_repos) if repo not in merged_indexed)
    )
    state = "partial" if merged_unindexed else "complete"
    return CoverageStatus(
        state=state,
        indexed_repos=merged_indexed,
        unindexed_repos=merged_unindexed,
        note=scanned_cov.note,
    )


def load_existing_coverage(workspace: OntologyWorkspace, as_json: bool) -> CoverageStatus | None:
    """Load existing coverage status, returning None when coverage.yaml does not yet exist."""
    cov_res = workspace.load_coverage()
    if cov_res.is_ok:
        return cov_res.value
    if cov_res.code == "not_found":
        return None
    raise fail_cli(cov_res.error, as_json=as_json, code=cov_res.code)


def merge_scan_proposals(
    existing: Sequence[Proposal],
    incoming: Sequence[Proposal],
) -> tuple[Proposal, ...]:
    """Merge incoming scan proposals while preserving ratified or superseded proposals."""
    merged: dict[str, Proposal] = {prop.proposal_id: prop for prop in existing}
    for prop in incoming:
        current = merged.get(prop.proposal_id)
        if current is not None and current.status in ("ratified", "superseded"):
            continue
        merged[prop.proposal_id] = prop
    return tuple(merged.values())


def persist_scan_artifacts(
    workspace: OntologyWorkspace,
    facts: tuple[ObservedFact, ...],
    proposals: tuple[Proposal, ...],
    coverage: CoverageStatus,
    new_shas: dict[str, str],
    incremental: bool,
    as_json: bool,
) -> None:
    """Persist merged scan facts, proposals, coverage, and repo SHAs."""
    unwrap_or_exit(workspace.save_observed_facts(facts), as_json)
    unwrap_or_exit(
        workspace.update_proposals(lambda existing: Ok(merge_scan_proposals(existing, proposals))),
        as_json,
    )
    unwrap_or_exit(workspace.save_coverage(coverage), as_json)
    if new_shas or incremental:
        unwrap_or_exit(workspace.save_repo_shas(new_shas), as_json)
