# Vela Integration Guide (`elicitation` Profile)

This guide wires **ontology-toolkit** into Vela's discovery and grilling skills using the `elicitation` MCP profile (all 11 tools: read, verify, and governance/mutation).

## 1. Drop-In MCP Configuration

Copy `integrations/vela/mcp.json` into your Vela workspace MCP config and replace `<workspace>` with the repository root containing `.ontology/`:

```json
{
  "mcpServers": {
    "ontology": {
      "command": "ontology-mcp",
      "args": ["--mode", "elicitation", "--root", "<workspace>"]
    }
  }
}
```

Verify the exposed tool surface before launching a session:

```bash
ontology-mcp --mode elicitation --root <workspace> --print-tools
```

## 2. Skill Wiring

### `/discover` — Pull Current State & Stage Assumptions

1. Query normative context around the feature's domain terms before proposing new concepts:
   - Call `get_domain_slice(terms=[...], bounded_contexts=[...], token_budget=1200)`.
   - Inspect `active_drift_warnings` and `coverage` so discovery never treats stale or unindexed code as truth.
2. Check for cross-context naming collisions before introducing a new entity or alias:
   - Call `detect_polysemy()`.
3. Stage newly discovered or inferred entities, relations, or invariants as `status="assumption"`:
   - Call `stage_proposal(proposal_id=..., context=..., proposal_kind=..., target_name=..., payload=..., status="assumption", source_uri=...)`.

### `/grill` — Ratify Proposals & Verify Flows

1. For each staged assumption resolved with the user during grilling, record explicit authority:
   - Call `ratify_proposal(proposal_id=..., policy=..., actor=..., evidence_uri=...)`.
2. Check downstream impact of any schema or state-machine change:
   - Call `check_blast_radius(entity_id="Context::Entity", proposed_change="...")`.
3. Model-check proposed or modified flows before exiting `/grill`:
   - Call `verify_flow(flow_id=..., engine="bfs")` (or `"tlc"` when `.tools/tla2tools.jar` is pinned via `scripts/fetch_tlc_jar.py`).
   - Any counterexample returned by `verify_flow` blocks ratification until the flow specification is fixed.

### Epic Handoff — Pin `.ontology/` Git SHA

Before handing an epic off to implementation sandboxes:

1. Commit all ratified `.ontology/` updates (TBoxes, flows, and proposal queue) to the repository.
2. Record the exact `.ontology/` tree or commit SHA in the epic handoff manifest:
   ```bash
   git rev-parse HEAD:.ontology
   ```
3. Downstream implementation workers mount that pinned `.ontology/` state under `--mode implementation` (read/verify only).
