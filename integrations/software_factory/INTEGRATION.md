# Software Factory Integration Guide (`implementation` Profile)

This guide wires **ontology-toolkit** into Software Factory coder sandboxes using the frozen `implementation` MCP profile (6 read/verify tools; zero mutation tools) and the 3-tier `integrations/gate_runner.py` verification pipeline.

## 1. Drop-In Frozen MCP Configuration

Copy `integrations/software_factory/mcp.json` into the coder sandbox MCP config and replace `<workspace>` with the checked-out workspace containing the pinned `.ontology/` directory:

```json
{
  "mcpServers": {
    "ontology": {
      "command": "ontology-mcp",
      "args": ["--mode", "implementation", "--root", "<workspace>"]
    }
  }
}
```

In `implementation` mode, `stage_proposal`, `ratify_proposal`, `quarantine_drift`, `detect_polysemy`, and `extract_unstructured` are not registered. Coder agents can only query normative contracts (`get_domain_slice`, `check_blast_radius`, `get_action_contract`) and run verification (`validate_design_contract`, `verify_flow`, `validate_traces`).

## 2. Optional TLC v1.7.4 Pinning

To enable Tier 2 TLC model checking in CI or sandboxes, verify or install the SHA256-pinned `tla2tools.jar`:

```bash
python scripts/fetch_tlc_jar.py --verify-only
```

## 3. Three-Tier Gate Wiring (`integrations/gate_runner.py`)

Autonomous worker loops and CI pipelines invoke the three `ont` CLI wrappers in ascending cost order. Each returns a frozen `GateOutcome(passed, exit_code, payload, raw_stderr)`:

```python
from pathlib import Path
from integrations.gate_runner import (
    run_formal_flow_gate,
    run_static_contract_gate,
    run_trace_conformance_gate,
)

# Tier 1 (<50ms): Static contract check on every edited file
t1 = run_static_contract_gate(workspace_root, "orders", [Path("orders/api.py")])
if not t1.passed:
    raise RuntimeError(f"Tier 1 contract violation: {t1.payload}")

# Tier 2: Formal flow model check (BFS by default, or engine="tlc" with tlc_jar)
t2 = run_formal_flow_gate(workspace_root, "invoice-pay-safe", engine="bfs")
if not t2.passed:
    raise RuntimeError(f"Tier 2 flow counterexample: {t2.payload}")

# Tier 3: Runtime JSONL trace conformance against TBox contracts & AST writes
t3 = run_trace_conformance_gate(workspace_root, "invoice-pay-safe", [Path("artifacts/trace.jsonl")])
if not t3.passed:
    raise RuntimeError(f"Tier 3 trace violation: {t3.payload}")
```
