---
description: Onboard brownfield repositories, scan for drift, detect polysemy, stage or ratify proposals, quarantine drift, ingest docs, and open the Atlas.
argument-hint: "<onboard|scan|polysemy|stage|ratify|quarantine|ingest|atlas> [args...]"
allowed-tools: Bash(ont:*), mcp__ontology-architect, mcp__plugin_ontology-architect_ontology-architect, mcp__ontology
---

# /ontology-govern Command

Dispatch ontology governance and elicitation workflows using `ontology-architect` MCP tools and the `ont` CLI.

## Subcommands

- `onboard <repos...>`: Run `ont init`, `ont scan <repos...> --incremental --diff-normative`, call `detect_polysemy()`, and run `ont bootstrap-tbox`.
- `scan [repos...]`: Run `ont scan <repos...> --incremental --diff-normative` (defaulting to `ont scan . --incremental --diff-normative` when no repo paths are passed).
- `polysemy`: Call `detect_polysemy()` to surface homonymous concept names across bounded contexts.
- `stage`: Call `stage_proposal(proposal_id=..., context=..., proposal_kind=..., target_name=..., payload=..., status="assumption")`.
- `ratify`: After explicit human confirmation, call `ratify_proposal(proposal_id=..., policy=..., actor=..., evidence_uri=..., apply_to_tbox=True)` (CLI fallback: `ont triage --ratify <id> --policy <policy> --actor <actor> --evidence <uri> --apply`).
- `quarantine`: Call `quarantine_drift(alert_id=..., ticket_ref=...)` (CLI fallback: `ont triage --quarantine <id> --ticket <ref>`).
- `ingest <doc>`: Read `<doc>` and call `extract_unstructured(source_uri=..., text=..., source_kind="unstructured")` (CLI fallback: `ont ingest-doc <doc>`).
- `atlas`: Run `ont ui --open` (or `ont ui --export atlas.html`).
