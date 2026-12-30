"""Bounded-context polysemy resolution, ratification lifecycle, and drift sensors."""

from ontology_toolkit.governance.contract_linter import validate_design_contract
from ontology_toolkit.governance.drift import diff_observed_vs_normative, quarantine_drift_alert
from ontology_toolkit.governance.lifecycle import (
    ratify_proposal,
    stage_proposal,
    supersede_proposal,
    sweep_expired_proposals,
)
from ontology_toolkit.governance.materialize import materialize_ratified_proposal
from ontology_toolkit.governance.polysemy import (
    bootstrap_draft_tboxes,
    detect_polysemy_collisions,
)

__all__ = [
    "bootstrap_draft_tboxes",
    "detect_polysemy_collisions",
    "diff_observed_vs_normative",
    "materialize_ratified_proposal",
    "quarantine_drift_alert",
    "ratify_proposal",
    "stage_proposal",
    "supersede_proposal",
    "sweep_expired_proposals",
    "validate_design_contract",
]
