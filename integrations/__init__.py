"""Drop-in integration helpers and gate runners for autonomous worker loops and CI."""

from __future__ import annotations

from integrations.gate_runner import (
    GateOutcome,
    run_formal_flow_gate,
    run_static_contract_gate,
    run_trace_conformance_gate,
)

__all__ = [
    "GateOutcome",
    "run_formal_flow_gate",
    "run_static_contract_gate",
    "run_trace_conformance_gate",
]
