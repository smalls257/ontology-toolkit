"""Git-backed .ontology/ workspace persistence with locked atomic YAML and JSONL writes."""

from __future__ import annotations

import json
from collections.abc import Callable, Mapping, Sequence
from pathlib import Path
from typing import TypeVar

import yaml

from ontology_toolkit.domain.evidence import DriftAlert, ObservedFact, Proposal
from ontology_toolkit.domain.models import BoundedContextTBox
from ontology_toolkit.domain.result import Err, Ok, Result
from ontology_toolkit.domain.verification import CoverageStatus, TraceEvent
from ontology_toolkit.store.atomic_io import (
    atomic_write_text,
    load_jsonl_items,
    load_yaml_item,
    load_yaml_list,
    load_yaml_str_map,
)
from ontology_toolkit.store.codec_evidence import (
    decode_coverage,
    decode_observed_fact,
    encode_coverage,
    encode_observed_fact,
)
from ontology_toolkit.store.codec_governance import (
    decode_drift_alert,
    decode_proposal,
    encode_drift_alert,
    encode_proposal,
)
from ontology_toolkit.store.codec_tbox import decode_tbox, encode_tbox
from ontology_toolkit.store.locking import workspace_lock
from ontology_toolkit.store.trace_store import load_regression_traces_dir, write_regression_trace_unlocked

T = TypeVar("T")
_WORKSPACE_SUBDIRS = ("tbox", "observed", "proposals", "drift", "traces")


class OntologyWorkspace:
    """Manages locked atomic persistence of normative and observed artifacts under .ontology/."""

    def __init__(self, root: Path) -> None:
        self._root = Path(root)

    @property
    def ontology_dir(self) -> Path:
        return self._root / ".ontology"

    def is_initialized(self) -> bool:
        """Return True when .ontology/config.yaml exists on disk."""
        return (self.ontology_dir / "config.yaml").is_file()

    def init_workspace(self, workspace_name: str = "default") -> Result[Path]:
        """Initialize .ontology/ directory layout and atomic config.yaml."""
        with workspace_lock(self.ontology_dir, create=True):
            try:
                for subdir in _WORKSPACE_SUBDIRS:
                    (self.ontology_dir / subdir).mkdir(parents=True, exist_ok=True)
            except OSError as exc:
                return Err(error=f"failed to initialize workspace directories: {exc}", code="io_error")
            config_payload = yaml.safe_dump({"version": 1, "workspace_name": workspace_name}, sort_keys=False)
            write_res = atomic_write_text(self.ontology_dir / "config.yaml", config_payload)
            return Ok(self.ontology_dir) if write_res.is_ok else write_res

    def save_tbox(self, tbox: BoundedContextTBox) -> Result[Path]:
        """Persist a bounded-context TBox atomically to .ontology/tbox/<context>.yaml."""
        if not tbox.context or "/" in tbox.context or "\\" in tbox.context or ".." in tbox.context:
            return Err(error=f"invalid TBox context name: {tbox.context!r}", code="invalid_context")
        payload = yaml.safe_dump(encode_tbox(tbox), sort_keys=False)
        with workspace_lock(self.ontology_dir, create=True):
            return atomic_write_text(self.ontology_dir / "tbox" / f"{tbox.context}.yaml", payload)

    def load_all_tboxes(self) -> Result[tuple[BoundedContextTBox, ...]]:
        """Load all TBox YAML files from .ontology/tbox/ in deterministic order."""
        tbox_dir = self.ontology_dir / "tbox"
        if not tbox_dir.exists():
            return Ok(())
        loaded: list[BoundedContextTBox] = []
        for yaml_path in sorted(tbox_dir.glob("*.yaml")):
            res = load_yaml_item(yaml_path, decode_tbox)
            if not res.is_ok:
                return res  # type: ignore[return-value]
            loaded.append(res.value)
        return Ok(tuple(loaded))

    def save_observed_facts(self, facts: Sequence[ObservedFact]) -> Result[Path]:
        """Atomically persist observed facts as JSONL at .ontology/observed/facts.jsonl."""
        lines = [json.dumps(encode_observed_fact(fact), sort_keys=True) for fact in facts]
        content = ("\n".join(lines) + "\n") if lines else ""
        with workspace_lock(self.ontology_dir, create=True):
            return atomic_write_text(self.ontology_dir / "observed" / "facts.jsonl", content)

    def load_observed_facts(self) -> Result[tuple[ObservedFact, ...]]:
        """Load observed facts from .ontology/observed/facts.jsonl."""
        facts_path = self.ontology_dir / "observed" / "facts.jsonl"
        if not facts_path.exists():
            return Ok(())
        return load_jsonl_items(facts_path, decode_observed_fact)

    def save_proposals(self, proposals: Sequence[Proposal]) -> Result[Path]:
        """Atomically persist proposals to .ontology/proposals/queue.yaml."""
        payload = yaml.safe_dump([encode_proposal(p) for p in proposals], sort_keys=False)
        with workspace_lock(self.ontology_dir, create=True):
            return atomic_write_text(self.ontology_dir / "proposals" / "queue.yaml", payload)

    def load_proposals(self) -> Result[tuple[Proposal, ...]]:
        """Load proposals from .ontology/proposals/queue.yaml."""
        return load_yaml_list(self.ontology_dir / "proposals" / "queue.yaml", decode_proposal)

    def update_proposals(
        self,
        mutator: Callable[[tuple[Proposal, ...]], Result[tuple[Proposal, ...]]],
    ) -> Result[tuple[Proposal, ...]]:
        """Atomically load, mutate, and save proposals under an exclusive workspace lock."""
        return self._update_locked(self.load_proposals, self.save_proposals, mutator)

    def save_drift_alerts(self, alerts: Sequence[DriftAlert]) -> Result[Path]:
        """Atomically persist drift alerts to .ontology/drift/alerts.yaml."""
        payload = yaml.safe_dump([encode_drift_alert(a) for a in alerts], sort_keys=False)
        with workspace_lock(self.ontology_dir, create=True):
            return atomic_write_text(self.ontology_dir / "drift" / "alerts.yaml", payload)

    def load_drift_alerts(self) -> Result[tuple[DriftAlert, ...]]:
        """Load drift alerts from .ontology/drift/alerts.yaml."""
        return load_yaml_list(self.ontology_dir / "drift" / "alerts.yaml", decode_drift_alert)

    def update_drift_alerts(
        self,
        mutator: Callable[[tuple[DriftAlert, ...]], Result[tuple[DriftAlert, ...]]],
    ) -> Result[tuple[DriftAlert, ...]]:
        """Atomically load, mutate, and save drift alerts under an exclusive workspace lock."""
        return self._update_locked(self.load_drift_alerts, self.save_drift_alerts, mutator)

    def save_coverage(self, coverage: CoverageStatus) -> Result[Path]:
        """Atomically persist coverage status to .ontology/observed/coverage.yaml."""
        payload = yaml.safe_dump(encode_coverage(coverage), sort_keys=False)
        with workspace_lock(self.ontology_dir, create=True):
            return atomic_write_text(self.ontology_dir / "observed" / "coverage.yaml", payload)

    def load_coverage(self) -> Result[CoverageStatus]:
        """Load coverage status from .ontology/observed/coverage.yaml."""
        cov_path = self.ontology_dir / "observed" / "coverage.yaml"
        if not cov_path.exists():
            return Err(error=f"coverage file not found: {cov_path}", code="not_found")
        return load_yaml_item(cov_path, decode_coverage)

    def save_repo_shas(self, shas: Mapping[str, str]) -> Result[Path]:
        """Atomically persist incremental scan repo SHAs to .ontology/observed/repo_shas.yaml."""
        normalized = {str(repo): str(sha) for repo, sha in shas.items()}
        payload = yaml.safe_dump(normalized, sort_keys=True)
        with workspace_lock(self.ontology_dir, create=True):
            return atomic_write_text(self.ontology_dir / "observed" / "repo_shas.yaml", payload)

    def load_repo_shas(self) -> Result[dict[str, str]]:
        """Load incremental scan repo SHAs from .ontology/observed/repo_shas.yaml."""
        return load_yaml_str_map(self.ontology_dir / "observed" / "repo_shas.yaml")

    def save_regression_trace(self, trace_name: str, events: Sequence[TraceEvent]) -> Result[Path]:
        """Atomically persist a committed regression trace to .ontology/traces/<trace_name>.jsonl."""
        with workspace_lock(self.ontology_dir, create=True):
            return write_regression_trace_unlocked(self.ontology_dir / "traces", trace_name, events)

    def load_regression_traces(self) -> Result[dict[str, tuple[TraceEvent, ...]]]:
        """Load all committed regression traces from .ontology/traces/*.jsonl."""
        return load_regression_traces_dir(self.ontology_dir / "traces")

    def _update_locked(
        self,
        loader: Callable[[], Result[tuple[T, ...]]],
        saver: Callable[[Sequence[T]], Result[Path]],
        mutator: Callable[[tuple[T, ...]], Result[tuple[T, ...]]],
    ) -> Result[tuple[T, ...]]:
        with workspace_lock(self.ontology_dir, create=True):
            loaded = loader()
            if not loaded.is_ok:
                return loaded
            mutated = mutator(loaded.value)
            if not mutated.is_ok:
                return mutated
            saved = saver(mutated.value)
            if not saved.is_ok:
                return saved  # type: ignore[return-value]
            return Ok(mutated.value)
