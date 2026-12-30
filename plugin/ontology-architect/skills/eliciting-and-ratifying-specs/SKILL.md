---
name: eliciting-and-ratifying-specs
description: Elicits domain specifications, stages proposals as assumptions, ingests unstructured documents, and ratifies TBox changes with explicit human authority. Use when grilling specifications, ingesting ADRs, or promoting proposals into normative TBoxes.
---

# Eliciting and Ratifying Specifications

## Elicitation Hygiene

1. **Ground in current state first**
   Call `get_domain_slice(terms=[...], token_budget=1200)` before proposing new entities, relations, or flows so you do not duplicate existing concepts.

2. **Stage discoveries as assumptions**
   During brainstorming or spec grilling, stage every candidate change as an assumption using `stage_proposal`:
   - `proposal_id`, `context`, `proposal_kind`, `target_name`, `payload`
   - `status="assumption"`
   - `source_uri="mcp://elicitation"` (or the relevant doc/ticket URI)

3. **Ingest unstructured documents and ADRs**
   Use `extract_unstructured(source_uri="<uri>", text="<content>", source_kind="unstructured")` (or `source_kind="adr"`) to extract TBox-constrained proposals from messy docs and stage them.

4. **Require explicit human confirmation before ratifying**
   Never auto-ratify into normative TBoxes. Only after explicit human approval, call `ratify_proposal`:
   - `proposal_id`: staged proposal ID
   - `policy`: governance policy name
   - `actor`: approving human or role
   - `evidence_uri`: link to approval/ADR/PR
   - `apply_to_tbox=True`

5. **Prove new or updated flows race-free**
   Immediately run `verify_flow(flow_id="<flow_id>", engine="bfs")` (and `"tlc"` for concurrent flows) after ratifying a flow change.
