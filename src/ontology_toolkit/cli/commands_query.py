"""Query and contract-validation CLI handlers: slice, blast, and validate-contract."""

from __future__ import annotations

from pathlib import Path

import typer

from ontology_toolkit.cli.formatting import emit_json, fail_cli, format_contract_summary, unwrap_or_exit
from ontology_toolkit.context import compile_blast_radius_report, compile_domain_slice
from ontology_toolkit.domain import CoverageStatus, ScopedEntityId
from ontology_toolkit.governance import validate_design_contract
from ontology_toolkit.store import OntologyWorkspace


def run_slice(
    root: Path,
    terms: list[str],
    contexts: list[str] | None,
    max_depth: int,
    token_budget: int,
    as_json: bool,
) -> None:
    """Compile a token-budgeted normative domain slice."""
    workspace = OntologyWorkspace(root)
    tboxes = unwrap_or_exit(workspace.load_all_tboxes(), as_json)
    coverage = _load_coverage_or_default(workspace, as_json)
    alerts = unwrap_or_exit(workspace.load_drift_alerts(), as_json)
    proposals = unwrap_or_exit(workspace.load_proposals(), as_json)
    payload = compile_domain_slice(
        tboxes=tboxes,
        terms=terms,
        coverage=coverage,
        drift_alerts=alerts,
        proposals=proposals,
        bounded_contexts=contexts,
        max_depth=max_depth,
        token_budget=token_budget,
    )
    if as_json:
        emit_json(payload)
        return
    typer.echo(
        f"Domain slice: {len(payload.get('entities', []))} entities, "
        f"{len(payload.get('relations', []))} relations, "
        f"{len(payload.get('active_drift_warnings', []))} drift warnings."
    )


def _load_coverage_or_default(workspace: OntologyWorkspace, as_json: bool) -> CoverageStatus:
    res = workspace.load_coverage()
    if res.is_ok:
        return res.value
    if res.code == "not_found":
        return CoverageStatus(state="partial", indexed_repos=(), note="coverage not yet scanned")
    raise fail_cli(res.error, as_json=as_json, code=res.code)


def run_blast(
    root: Path,
    entity_id_raw: str,
    change: str,
    include_observed_drift: bool,
    as_json: bool,
) -> None:
    """Compile blast-radius report for a scoped entity change."""
    entity_id = unwrap_or_exit(ScopedEntityId.parse(entity_id_raw), as_json)
    workspace = OntologyWorkspace(root)
    tboxes = unwrap_or_exit(workspace.load_all_tboxes(), as_json)
    observed = unwrap_or_exit(workspace.load_observed_facts(), as_json)
    alerts = unwrap_or_exit(workspace.load_drift_alerts(), as_json)
    report = unwrap_or_exit(
        compile_blast_radius_report(
            tboxes=tboxes,
            entity_id=entity_id,
            proposed_change=change,
            observed=observed,
            drift_alerts=alerts,
            include_observed_drift=include_observed_drift,
        ),
        as_json,
    )
    if as_json:
        emit_json(report)
        return
    typer.echo(
        f"Blast radius for {report['entity_id']}: "
        f"{len(report['direct_1hop_impacts'])} direct, "
        f"{len(report['transitive_2hop_impacts'])} transitive, "
        f"reviewers={', '.join(report['required_reviewers']) or 'none'}."
    )


def run_validate_contract(
    root: Path,
    context: str,
    files: list[Path],
    as_json: bool,
) -> None:
    """Validate source files against normative TBox design contracts."""
    workspace = OntologyWorkspace(root)
    tboxes = unwrap_or_exit(workspace.load_all_tboxes(), as_json)
    contents = _read_source_files(files, as_json)
    report = validate_design_contract(tboxes, context, contents)
    if as_json:
        emit_json(report)
    else:
        typer.echo(format_contract_summary(report))
    if not report.passed:
        raise typer.Exit(code=1)


def _read_source_files(files: list[Path], as_json: bool) -> dict[str, str]:
    contents: dict[str, str] = {}
    for file_path in files:
        if not file_path.is_file():
            raise fail_cli(f"contract file not found: {file_path}", as_json, "file_not_found")
        try:
            contents[str(file_path)] = file_path.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError) as exc:
            raise fail_cli(f"failed to read {file_path}: {exc}", as_json, "io_error") from exc
    return contents
