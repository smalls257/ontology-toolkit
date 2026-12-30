---
description: Query normative domain slices, blast radius, design contracts, flow verification, runtime traces, and the 1D Atlas UI.
argument-hint: "<status|slice|blast|contract|verify|traces|atlas> [args...]"
allowed-tools: Bash(ont:*), mcp__ontology, mcp__plugin_ontology_ontology
---

# /ontology Command

Dispatch the requested ontology subcommand using the `ontology` MCP tools first, falling back to the `ont` CLI if MCP tools are unavailable.

## Subcommands

- `status`: Check `.ontology/config.yaml` and run `get_domain_slice(terms=[], token_budget=1200)` (or `ont slice --term "" --json`) to report indexed repos, `coverage_status.unindexed_repos`, and `active_drift_warnings`.
- `slice <terms...>`: Call `get_domain_slice(terms=[...], token_budget=1200)` (CLI fallback: `ont slice --term <term> --json`).
- `blast <Context::Entity>`: Call `check_blast_radius(entity_id="<Context::Entity>", proposed_change="impact check")` (CLI fallback: `ont blast <Context::Entity>`).
- `contract <context> <files...>`: Call `validate_design_contract(bounded_context="<context>", changed_files=[...])` (CLI fallback: `ont validate-contract --context <context> <files...>`).
- `verify <flow_id> [bfs|tlc]`: Call `verify_flow(flow_id="<flow_id>", engine="<bfs|tlc>")` (default `bfs`; CLI fallback: `ont verify --flow <flow_id> --engine <bfs|tlc>`).
- `traces <flow_id>`: Call `validate_traces(flow_id="<flow_id>", include_saved_regressions=True)` (CLI fallback: `ont validate-traces --flow <flow_id> --all`).
- `atlas`: Launch the 1D Hybrid Blueprint Atlas UI via `ont ui --open` (or export a standalone offline snapshot via `ont ui --export atlas.html`).
