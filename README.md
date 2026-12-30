# Software Factory Ontology Toolkit — Self-Contained CLI, MCP, 1D Atlas & Claude Marketplace

## 1-Command Install & Marketplace Wiring (Claude Code, Muse Code & OpenCode)

```bash
# Install `ont` + `ontology-mcp` globally via uv and install pinned TLC 2.19 into ~/.ontology-toolkit/tools/
./install.sh          # macOS / Linux / WSL / Git Bash
# .\install.ps1       # Windows PowerShell
```

### Register the Marketplace & Choose Your Profile (`Shield` Separation)

In **Claude Code** (or `muse plugins ...` in Muse Code):
```text
/plugin marketplace add https://github.com/your-org/ontology-toolkit
/plugin install ontology@ontology-toolkit                         # Dev & Coder profile (6 frozen read/verify tools + /ontology)
/plugin install ontology-architect@ontology-toolkit               # Architect & Vela profile (11 elicitation tools + /ontology-govern)
```

Or launch directly for a session / write a project-scoped `.mcp.json`:
```bash
claude --plugin-dir ./plugin/ontology
claude --plugin-dir ./plugin/ontology-architect
ont setup --root /path/to/project --profile implementation --write-mcp-json --fetch-tlc
```

## Quick Start (`ont` CLI & `ontology-mcp`)

```bash
# Install into .venv, verify/fetch pinned TLC 2.19 jar, and wire git pre-commit guardrails
uv venv --python 3.14 .venv
uv pip install --python .venv/bin/python -e ".[dev]"
.venv/bin/python scripts/fetch_tlc_jar.py
./scripts/install-hooks.sh

# Run full mechanical guardrails (14 tests) + 141-test unit/CLI/MCP/polyglot-ORM/live-TLC suite
./scripts/suites/guardrails.sh
./scripts/suites/unit.sh

# Production CLI & Dual-Profile MCP Entrypoints
.venv/bin/ont init --name my-estate
.venv/bin/ont scan ./svc-a ./svc-b --incremental --diff-normative
.venv/bin/ont validate-contract ./svc-a/src/handler.ts --context checkout
.venv/bin/ont verify --flow tidepay_checkout --engine tlc
.venv/bin/ont validate-traces --flow tidepay_checkout --all
.venv/bin/ont ui --root . --open                                      # Live 127.0.0.1 1D Hybrid Atlas
.venv/bin/ont ui --root . --export ./atlas.html                       # Zero-network single-file HTML snapshot
.venv/bin/ontology-mcp --root . --mode implementation --print-tools   # 6 frozen read/verify tools
.venv/bin/ontology-mcp --root . --mode elicitation --print-tools      # 11 full elicitation tools

# Drop-in Work-Fork Configs & Gate Wrappers
# - Vela (--mode elicitation):          integrations/vela/INTEGRATION.md & integrations/vela/mcp.json
# - Software Factory (--mode impl):     integrations/software_factory/INTEGRATION.md & integrations/gate_runner.py
```

## Interactive Mockups (UI Exploration — Deferred from v1 Build)

Open `index.html` (or `http://127.0.0.1:8765/index.html` via `python3 server.py`):

- **Launchpad Hub:** `index.html`
- **Mockup 0 — Developer User Journeys (All 6 Workflows):** `mocks/user-journeys.html`
- **Explorer Alt 1B — Constellation Canvas (Vertex / Dark-Cockpit):** `mocks/ontology-explorer-constellation.html`
- **Explorer Alt 1C — Metro Schematic & 3-Level Semantic Zoom:** `mocks/ontology-explorer-blueprint.html`
- **Explorer Alt 1A — Structured Inspector & Audit Lenses:** `mocks/ontology-visualizer.html`
- **Mockup 2 — MCP Harness & Governance Workbench:** `mocks/mcp-workbench.html`
- **Reference Copy of Initial Research Doc:** `docs/architecture-explorer.html`

---

## Review of the Initial Blueprint (`Ontology MCP Tool Architecture Explorer.html`)

### What the Initial Doc Nails
1. **Pragmatic Formalism (LPG + LinkML/Pydantic over OWL/RDF):** Keeps the TBox Git-diffable and PR-reviewable without SPARQL friction.
2. **Two-Component Split (Extractor vs. Governor):** Separating candidate extraction (Component A) from canonical mutation (Component B) prevents noisy Slack threads from corrupting production agent prompts.
3. **Capability-Oriented MCP Surface + Action Semantics:** Exposing domain-level tools (`get_domain_slice`, `check_blast_radius`, `get_action_contract`, `validate_design_contract`) instead of raw Cypher generation keeps coding agents decoupled from graph storage internals.

### Four Failure Modes Resolved in the New Mocks
1. **Bounded-Context Alias Scoping (Preventing `God Class` False Merges under `Shield`):**
   - *Finding:* The initial blueprint defines `aliases[]` globally per entity. In multi-service estates, the same word (`"Account"`) means `Identity::Tenant` in Auth and `Billing::LedgerAccount` in Billing. Global embedding similarity merges them into a **God Class**, corrupting traversal.
   - *Resolution in Mocks:* Every entity and alias is scoped to an explicit **Bounded Context**, paired with explicit cross-context edges and polysemy disambiguation cards.
2. **Normative Intent vs. Observed Reality Split (Preventing `Silent Fallback` & `Fossil Comments` under `Sensor` and `Anchor`):**
   - *Finding:* Auto-syncing deterministic AST facts on merge to `main` is dangerous if it writes directly into the normative graph: an unauthorized cross-service SQL read (`checkout-worker` querying `billing.invoices`) gets absorbed as "truth," turning `ADR-011` into a **Fossil Comment**.
   - *Resolution in Mocks:* Deterministic AST extractors write to the **Observed Layer** and diff continuously against the **Normative Layer** (TBox + Accepted ADRs), surfacing mismatches in the **Truth & Drift Radar** and blast-radius reports.
3. **Task-Oriented Visual Lenses Instead of Force-Directed Hairballs (Preventing `Paper Tiger` & `Black Box` under `Sensor` and `Filter`):**
   - *Finding:* Force-directed graph visualizations pass a literal "render the graph" requirement (**Paper Tiger**) while becoming unreadable past ~50 nodes (**Black Box**).
   - *Resolution in Mocks:* `mocks/ontology-visualizer.html` uses four human-decipherable views: **1-Hop Causal Neighborhood Flow**, **Bounded-Context Swimlanes with Blast-Radius Simulation**, **Normative-vs-Observed Drift Radar**, and **Bi-Temporal Domain Story**.
4. **Explicit Coverage Sensors on MCP Responses (Preventing `Silent Fallback` under `Sensor`):**
   - *Finding:* On partially indexed estates, returning zero edges looks identical to "greenfield / no downstream consumers."
   - *Resolution in Mocks:* Every MCP read payload includes `coverage_status` (`indexed_repos` vs. `unindexed_repos`) so coding agents flag blind spots instead of assuming safety.
