"""Multi-repository deterministic scanner, incremental git-diff scanner, and coverage sensor."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from pathlib import Path

from ontology_toolkit.domain.evidence import ObservedFact, Proposal
from ontology_toolkit.domain.result import Err, Ok, Result
from ontology_toolkit.domain.verification import CoverageStatus
from ontology_toolkit.extractors._shared import read_utf8_text
from ontology_toolkit.extractors._walk import (
    derive_context_slug,
    is_skipped_path,
    iter_repo_files,
    looks_like_adr,
    looks_like_openapi,
)
from ontology_toolkit.extractors.adr_markdown import extract_adr_proposals
from ontology_toolkit.extractors.ast_sql import extract_code_and_sql_facts
from ontology_toolkit.extractors.git_diff_scan import (
    GitDiffResult,
    compute_changed_paths,
    is_ancestor_sha,
    resolve_head_sha,
)
from ontology_toolkit.extractors.openapi_ddl import extract_ddl_and_proto_facts, extract_openapi_facts

_CODE_SUFFIXES = frozenset({".py", ".ts", ".tsx", ".cs"})
_DDL_PROTO_SUFFIXES = frozenset({".sql", ".proto"})
_SPEC_SUFFIXES = frozenset({".yaml", ".yml", ".json"})


def scan_repositories(
    repo_paths: Sequence[Path],
    declared_repos: Sequence[str] | None = None,
) -> Result[tuple[tuple[ObservedFact, ...], tuple[Proposal, ...], CoverageStatus]]:
    """Walk repositories, run deterministic extractors, and report coverage status."""
    facts: list[ObservedFact] = []
    proposals: list[Proposal] = []
    indexed: list[str] = []
    missing: list[str] = []
    warnings: list[str] = []
    for raw_path in repo_paths:
        repo_path = raw_path.resolve()
        if not repo_path.is_dir():
            missing.append(repo_path.name)
            continue
        _scan_single_repo(repo_path, facts, proposals, warnings)
        indexed.append(repo_path.name)
    coverage = _compute_coverage(indexed, missing, declared_repos, warnings)
    return Ok((tuple(facts), tuple(proposals), coverage))


def scan_repositories_incremental(
    repo_paths: Sequence[Path],
    previous_facts: Sequence[ObservedFact] = (),
    previous_shas: Mapping[str, str] | None = None,
    declared_repos: Sequence[str] | None = None,
) -> Result[tuple[tuple[ObservedFact, ...], tuple[Proposal, ...], CoverageStatus, dict[str, str]]]:
    """Scan only added/modified files per git repo when previous_shas is an ancestor."""
    facts: list[ObservedFact] = []
    proposals: list[Proposal] = []
    indexed: list[str] = []
    missing: list[str] = []
    warnings: list[str] = []
    current_shas: dict[str, str] = {}
    for raw_path in repo_paths:
        repo_path = raw_path.resolve()
        if not repo_path.is_dir():
            missing.append(repo_path.name)
            continue
        _scan_repo_with_sha(repo_path, previous_facts, previous_shas or {}, current_shas, facts, proposals, warnings)
        indexed.append(repo_path.name)
    coverage = _compute_coverage(indexed, missing, declared_repos, warnings)
    return Ok((tuple(facts), tuple(proposals), coverage, current_shas))


def _scan_repo_with_sha(
    repo_path: Path,
    previous_facts: Sequence[ObservedFact],
    previous_shas: Mapping[str, str],
    current_shas: dict[str, str],
    facts: list[ObservedFact],
    proposals: list[Proposal],
    warnings: list[str],
) -> None:
    head_sha = resolve_head_sha(repo_path)
    if head_sha is not None:
        current_shas[repo_path.name] = head_sha
    old_sha = previous_shas.get(repo_path.name)
    if old_sha and head_sha and is_ancestor_sha(repo_path, old_sha, head_sha):
        diff_res = compute_changed_paths(repo_path, old_sha, head_sha)
        if isinstance(diff_res, Ok):
            _apply_incremental_diff(repo_path, diff_res.value, head_sha, previous_facts, facts, proposals, warnings)
            return
    _scan_single_repo(repo_path, facts, proposals, warnings, git_sha=head_sha or "")


def _apply_incremental_diff(
    repo_path: Path,
    diff: GitDiffResult,
    head_sha: str,
    previous_facts: Sequence[ObservedFact],
    facts: list[ObservedFact],
    proposals: list[Proposal],
    warnings: list[str],
) -> None:
    repo_name = repo_path.name
    context = derive_context_slug(repo_name)
    stale_uris = {path.resolve() for path in (*diff.changed_files, *diff.deleted_files)}
    for fact in previous_facts:
        if fact.provenance.repo_name == repo_name and Path(fact.provenance.source_uri).resolve() not in stale_uris:
            facts.append(fact)
    for file_path in diff.changed_files:
        if file_path.is_file() and not is_skipped_path(file_path, repo_path):
            _dispatch_file(file_path, context, repo_name, facts, proposals, warnings, git_sha=head_sha)
    _scan_unchanged_adrs(repo_path, context, stale_uris, proposals)


def _scan_unchanged_adrs(repo_path: Path, context: str, stale_uris: set[Path], proposals: list[Proposal]) -> None:
    for file_path in iter_repo_files(repo_path):
        if file_path.suffix.lower() == ".md" and file_path.resolve() not in stale_uris and looks_like_adr(file_path):
            proposals.extend(extract_adr_proposals(file_path, context))


def _scan_single_repo(
    repo_path: Path,
    facts: list[ObservedFact],
    proposals: list[Proposal],
    warnings: list[str],
    git_sha: str = "",
) -> None:
    repo_name = repo_path.name
    context = derive_context_slug(repo_name)
    for file_path in iter_repo_files(repo_path):
        _dispatch_file(file_path, context, repo_name, facts, proposals, warnings, git_sha=git_sha)


def _dispatch_file(
    file_path: Path,
    context: str,
    repo_name: str,
    facts: list[ObservedFact],
    proposals: list[Proposal],
    warnings: list[str],
    git_sha: str = "",
) -> None:
    suffix = file_path.suffix.lower()
    if suffix in _CODE_SUFFIXES or suffix in _DDL_PROTO_SUFFIXES:
        _dispatch_code_or_ddl(file_path, context, repo_name, facts, warnings, git_sha=git_sha)
    elif suffix in _SPEC_SUFFIXES and looks_like_openapi(file_path):
        spec_res = extract_openapi_facts(file_path, context, repo_name=repo_name)
        if isinstance(spec_res, Err):
            warnings.append(f"openapi parse warning ({file_path.name}): {spec_res.error}")
        else:
            facts.extend(spec_res.value)
    elif suffix == ".md" and looks_like_adr(file_path):
        proposals.extend(extract_adr_proposals(file_path, context))


def _dispatch_code_or_ddl(
    file_path: Path,
    context: str,
    repo_name: str,
    facts: list[ObservedFact],
    warnings: list[str],
    git_sha: str = "",
) -> None:
    text_res = read_utf8_text(file_path)
    if isinstance(text_res, Err):
        warnings.append(f"unreadable file skipped ({file_path.name}): {text_res.error}")
        return
    if file_path.suffix.lower() in _CODE_SUFFIXES:
        facts.extend(extract_code_and_sql_facts(file_path, context, repo_name=repo_name, git_sha=git_sha))
    else:
        facts.extend(extract_ddl_and_proto_facts(file_path, context, repo_name=repo_name))


def _compute_coverage(
    indexed: list[str], missing: list[str], declared_repos: Sequence[str] | None, warnings: Sequence[str] = ()
) -> CoverageStatus:
    indexed_set = set(indexed)
    unindexed = list(dict.fromkeys(missing))
    for repo in declared_repos or ():
        if repo not in indexed_set and repo not in unindexed:
            unindexed.append(repo)
    state = "partial" if unindexed else "complete"
    notes = [f"unindexed repositories: {', '.join(unindexed)}"] if unindexed else []
    if warnings:
        notes.append("; ".join(warnings))
    return CoverageStatus(state=state, indexed_repos=tuple(indexed), unindexed_repos=tuple(unindexed), note="; ".join(notes))
