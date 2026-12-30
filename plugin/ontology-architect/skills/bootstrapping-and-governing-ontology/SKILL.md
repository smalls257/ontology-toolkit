---
name: bootstrapping-and-governing-ontology
description: Bootstraps brownfield repositories into a normative .ontology/ workspace and governs ongoing drift and polysemy. Use when onboarding repositories, triaging drift alerts, or splitting homonymous concepts across bounded contexts.
---

# Bootstrapping and Governing Ontology

## Day-1 Brownfield Onboarding

1. **Initialize the workspace**
   Run `ont init` in the workspace root to create `.ontology/`.

2. **Scan repositories incrementally**
   Run `ont scan <repos...> --incremental --diff-normative` to extract AST/SQL/ORM observed facts, compute repo coverage, and diff against any existing TBoxes.

3. **Detect and split polysemy**
   Call `detect_polysemy()` to find identical concept names appearing across multiple bounded contexts (for example, `Account` in `Billing` vs `Auth`). Split homonyms into distinct bounded contexts so they never merge into a God Class.

4. **Bootstrap draft TBoxes**
   Run `ont bootstrap-tbox` to materialize initial bounded-context TBoxes in `.ontology/tbox/`.

5. **Triage drift and inspect the Atlas**
   - Call `quarantine_drift(alert_id="<alert_id>", ticket_ref="<ticket>")` for intentional or tracked drift that must not be silently copied by coding agents.
   - Run `ont ui --open` to review bounded contexts, flows, and drift in the 1D Atlas UI.
