---
name: grounding-domain-changes
description: Grounds coding agents in normative domain models before planning or editing entities, SQL/ORM queries, or APIs. Use when modifying domain logic, touching cross-context boundaries, or preparing a pull request in a repository with an active .ontology/ workspace.
---

# Grounding Domain Changes

## Workflow

1. **Pull a normative domain slice first**
   Before planning or editing domain entities, SQL/ORM queries, or API handlers, call `get_domain_slice`:
   - `terms`: key domain nouns and verbs involved in the task
   - `bounded_contexts`: target bounded contexts (optional, omit to search all contexts)
   - `token_budget`: `1200` (default)

2. **Check coverage and drift sensors**
   Inspect the slice response before trusting completeness:
   - `coverage_status.unindexed_repos`: if non-empty, note which estate repositories are not yet indexed instead of assuming full visibility.
   - `active_drift_warnings`: read every warning carefully. **Never copy or perpetuate quarantined or active drift** into new code; align with the normative TBox definition instead.

3. **Analyze blast radius and action contracts**
   Before changing an entity's schema, invariants, or state transitions:
   - Call `check_blast_radius(entity_id="Context::Entity", proposed_change="<summary>", include_observed_drift=True, token_budget=1200)` to see 1-hop, 2-hop, and observed hidden-coupling impacts.
   - Call `get_action_contract(entity_id="Context::Entity", action_name="<action>")` to verify preconditions, postconditions, callers, and invariants.

4. **Validate design contracts before opening a PR**
   Run `validate_design_contract(bounded_context="<Context>", changed_files=["path/to/file.py", ...])` on every modified file to catch cross-context SQL locks and canonical alias violations before commit.
