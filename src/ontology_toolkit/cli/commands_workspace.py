"""Workspace lifecycle CLI handlers: init, scan, bootstrap-tbox, and ingest-doc."""

from __future__ import annotations

from collections.abc import Sequence
from pathlib import Path

import typer

from ontology_toolkit.cli.formatting import (
    emit_json,
    fail_cli,
    format_scan_summary,
    require_initialized_root,
    unwrap_or_exit,
)
from ontology_toolkit.cli._workspace_merge import (
    load_existing_coverage,
    merge_bootstrapped_tboxes,
    merge_scan_coverage,
    merge_scan_facts,
    persist_scan_artifacts,
)
from ontology_toolkit.domain import DriftAlert, ObservedFact, Ok, Proposal
from ontology_toolkit.extractors import (
    build_http_completion_fn,
    extract_unstructured_proposals,
    scan_repositories_incremental,
)
from ontology_toolkit.governance import (
    bootstrap_draft_tboxes,
    detect_polysemy_collisions,
    diff_observed_vs_normative,
    stage_proposal,
)
from ontology_toolkit.store import OntologyWorkspace


def run_init(root: Path, name: str, as_json: bool) -> None:
    """Initialize .ontology/ workspace directory layout."""
    ontology_dir = unwrap_or_exit(OntologyWorkspace(root).init_workspace(name), as_json)
    if as_json:
        emit_json({"initialized": True, "ontology_dir": ontology_dir, "workspace_name": name})
        return
    typer.echo(f"Initialized ontology workspace '{name}' at {ontology_dir}")


def run_scan(
    root: Path,
    repo_paths: list[Path],
    diff_normative: bool,
    as_json: bool,
    declared_repos: list[str] | None = None,
    incremental: bool = False,
) -> None:
    """Scan repositories (full or git-incremental), persist artifacts, and optionally diff drift."""
    require_initialized_root(root, as_json)
    for repo_path in repo_paths:
        if not repo_path.is_dir():
            raise fail_cli(f"repository path does not exist: {repo_path}", as_json, "repo_not_found")
    workspace = OntologyWorkspace(root)
    existing_facts = unwrap_or_exit(workspace.load_observed_facts(), as_json)
    existing_shas = unwrap_or_exit(workspace.load_repo_shas(), as_json)
    existing_cov = load_existing_coverage(workspace, as_json)
    scanned_facts, proposals, scanned_cov, new_shas = unwrap_or_exit(
        scan_repositories_incremental(
            repo_paths,
            existing_facts if incremental else (),
            existing_shas if incremental else {},
            declared_repos,
        ),
        as_json,
    )
    scanned_names = {p.resolve().name for p in repo_paths}
    facts = merge_scan_facts(existing_facts, scanned_facts, scanned_names)
    coverage = merge_scan_coverage(existing_cov, scanned_cov)
    merged_shas = {**existing_shas, **new_shas}
    persist_scan_artifacts(workspace, facts, proposals, coverage, merged_shas, incremental, as_json)
    tboxes = unwrap_or_exit(workspace.load_all_tboxes(), as_json)
    collisions = detect_polysemy_collisions(facts, tboxes)
    alerts = _maybe_diff_normative(workspace, tboxes, facts, diff_normative, as_json)
    if as_json:
        emit_json(
            {
                "facts_count": len(facts),
                "proposals_count": len(proposals),
                "coverage": coverage,
                "drift_alerts": alerts,
                "polysemy_collisions": collisions,
                "incremental": incremental,
                "repo_shas": merged_shas,
            }
        )
        return
    typer.echo(format_scan_summary(len(facts), len(proposals), len(alerts), len(collisions), coverage.state))


def _maybe_diff_normative(
    workspace: OntologyWorkspace,
    tboxes: tuple[object, ...],
    facts: tuple[ObservedFact, ...],
    diff_normative: bool,
    as_json: bool,
) -> tuple[DriftAlert, ...]:
    if not diff_normative:
        return ()
    return unwrap_or_exit(
        workspace.update_drift_alerts(
            lambda existing: Ok(diff_observed_vs_normative(tboxes, facts, existing)),  # type: ignore[arg-type]
        ),
        as_json,
    )


def run_bootstrap_tbox(root: Path, as_json: bool, overwrite: bool = False) -> None:
    """Bootstrap draft BoundedContextTBox files from observed facts."""
    require_initialized_root(root, as_json)
    workspace = OntologyWorkspace(root)
    facts = unwrap_or_exit(workspace.load_observed_facts(), as_json)
    bootstrapped = bootstrap_draft_tboxes(facts)
    if overwrite:
        tboxes = bootstrapped
    else:
        existing_tboxes = unwrap_or_exit(workspace.load_all_tboxes(), as_json)
        tboxes = merge_bootstrapped_tboxes(existing_tboxes, bootstrapped)
    saved_paths = [unwrap_or_exit(workspace.save_tbox(tbox), as_json) for tbox in tboxes]
    collisions = detect_polysemy_collisions(facts, tboxes)
    if as_json:
        emit_json({"tboxes": tboxes, "saved_paths": saved_paths, "polysemy_collisions": collisions})
        return
    typer.echo(f"Bootstrapped {len(tboxes)} draft TBox(es); detected {len(collisions)} polysemy collision(s).")


def run_ingest_doc(
    root: Path,
    doc_path: Path,
    source_kind: str,
    as_json: bool,
) -> None:
    """Extract TBox-constrained proposals from an unstructured/ADR document and stage them."""
    require_initialized_root(root, as_json)
    if source_kind not in ("unstructured", "adr"):
        raise fail_cli(
            f"unsupported source kind {source_kind!r}; expected 'unstructured' or 'adr'",
            as_json,
            "invalid_source_kind",
        )
    text = _read_doc_text(doc_path, as_json)
    workspace = OntologyWorkspace(root)
    tboxes = unwrap_or_exit(workspace.load_all_tboxes(), as_json)
    completion_fn = unwrap_or_exit(build_http_completion_fn(), as_json)
    extracted = unwrap_or_exit(
        extract_unstructured_proposals(
            str(doc_path),
            text,
            tboxes,
            source_kind=source_kind,  # type: ignore[arg-type]
            completion_fn=completion_fn,
        ),
        as_json,
    )
    unwrap_or_exit(workspace.update_proposals(lambda existing: Ok(_stage_many(existing, extracted))), as_json)
    if as_json:
        emit_json(
            {
                "source_uri": str(doc_path),
                "source_kind": source_kind,
                "staged_count": len(extracted),
                "proposal_ids": [p.proposal_id for p in extracted],
            }
        )
        return
    typer.echo(f"Ingested {len(extracted)} proposal(s) from {doc_path} ({source_kind}).")


def _read_doc_text(doc_path: Path, as_json: bool) -> str:
    if not doc_path.is_file():
        raise fail_cli(f"document not found: {doc_path}", as_json, "file_not_found")
    try:
        return doc_path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        raise fail_cli(f"failed to read {doc_path}: {exc}", as_json, "io_error") from exc


def _stage_many(existing: Sequence[Proposal], incoming: Sequence[Proposal]) -> tuple[Proposal, ...]:
    current = tuple(existing)
    for item in incoming:
        current = stage_proposal(current, item)
    return current
