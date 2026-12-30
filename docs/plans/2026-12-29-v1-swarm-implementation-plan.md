# `ontology-toolkit` v1 — Swarm Implementation Plan (Core, CLI, Formal Verifier & MCP)

**Date:** 2026-12-29  
**Scope:** Self-contained Current-State Ontology Engine, Extractors, Governance/Drift Engine, BFS + TLA+/TLC Formal Verifier, `ont` CLI, and Dual-Mode `ontology-mcp` Server (all 6 Developer Journeys + Workbench capabilities).  
**Explicitly Deferred:** Web Visual Explorer UI (`ont ui`) — deferred pending mockup review (`mocks/` preserved as-is).

---

## 1. Constitutional Grounding (Principles & Failure Modes Driving the Architecture)

Every boundary and API in this plan is constrained by the Violation it exists to prevent:

1. **Preventing `Infected Core` (`Buffer` — Passes the Airplane Test):**
   - Core logic (`domain/`, `governance/`, `verify/`, `context/`) has **zero network, Docker, database daemon, or JVM dependencies**.
   - Source of truth is Git-tracked YAML/JSONL in `.ontology/`. Local graph/search indexing compiles on demand into a disposable single-file `.ontology/cache.sqlite` (SQLite + FTS5). Pure-Python explicit-state BFS runs in-process (`<500 ms`); TLC (`tla2tools.jar`) is an optional peripheral adapter behind a `ModelCheckerPort`.
2. **Preventing Cross-Context `God Class` Merges (`Shield`):**
   - Entities and aliases are strictly scoped to a `BoundedContext` (`Billing::Invoice`, `Identity::Tenant`, `Billing::LedgerAccount`). Global flat alias deduplication is forbidden by type: `ScopedEntityId(context, name)` is the primary key everywhere.
3. **Preventing `Silent Fallback` & `Fossil Comments` (`Sensor` & `Anchor`):**
   - **Normative vs. Observed Split:** Code/SQL/OpenAPI extractors (`authority = 1.0`) write exclusively to `.ontology/observed/`—never overwriting `.ontology/tbox/`. Violations (such as `checkout-svc` executing `SELECT ... FROM billing.invoices` against `ADR-011`) surface as `DriftAlert` records.
   - **Explicit Map-Edge `CoverageStatus`:** Every `get_domain_slice` and `check_blast_radius` response includes `{ state: "complete" | "partial", indexed_repos: [...], unindexed_repos: [...] }` so agents never mistake an unindexed repo for "zero downstream consumers."
   - **Explicit `Result[T] = Ok[T] | Err`:** Expected operational outcomes (missing entity, parse failure, absent `tla2tools.jar`, vacuous spec) return typed `Ok`/`Err` values—never `None` and never `try/except: pass`.
4. **Preventing `Leaky Narrative` Across Vela & Software Factory (`Filter` & `Shield`):**
   - Zero Vela (`Grill`, `EPC-*`) or Software Factory (`CycleLease`, `Loop`) types exist in `ontology-toolkit`.
   - Ratification uses a generic `RatificationProof(policy, actor, evidence_uri, timestamp)` envelope (`policy="vela:grill"`, `policy="github:pr"`, or `policy="cli:manual"`).
   - **Frozen-Spec Mode Split:** `ontology-mcp --mode=implementation` physically omits all mutation/ratification tools from the MCP server registry so autonomous coding agents cannot weaken invariants or `.tla` specs to self-pass gates (**Paper Tiger** defense).
5. **Preventing Formal-Verification `Paper Tiger` & Unlogged-Write `Silent Fallback` (`Sensor` & `Engine`):**
   - **3-Tier Verification Ladder:** Tier 1 static AST/glossary/boundary check (`<50 ms`) $\rightarrow$ Tier 2 pure-Python explicit-state BFS (`<500 ms`, modeling caller `timeout` over provider nondeterminism, `at-least-once` duplicates, and timers) $\rightarrow$ Tier 3 deterministic TLA+ compiler + TLC runner.
   - **Anti-Vacuity & Trace Completeness:** Tier 3 requires (a) non-zero per-action coverage, (b) a generated planted-bug mutant that *must fail*, and (c) an AST table-write check verifying every observed SQL/ORM write to an entity's backing store maps to an instrumented action before `validate-traces` reports green.

---

## 2. Tech Stack & Repository Layout

- **Runtime & Packaging:** Python `>=3.12` (verified `3.14.4` locally), managed with `uv` (`pyproject.toml`, `src/` layout).
- **Core Dependencies (lean, wheel-only, offline-friendly):**
  - `pydantic>=2.10` + `pyyaml>=6.0` (strict TBox/Proposal/Flow schemas & YAML serialization)
  - `typer>=0.15` or `click>=8.1` (clean `ont` CLI)
  - `mcp>=1.2` (official Model Context Protocol Python SDK for `ontology-mcp` stdio/SSE)
  - `tree-sitter` + `tree-sitter-language-pack` (or `tree-sitter-typescript`, `tree-sitter-python`, `tree-sitter-c-sharp`, `tree-sitter-sql`) for fast deterministic multi-language symbol & SQL extraction
- **Dev Dependencies:** `pytest`, `ruff`

```text
ontology-toolkit/
├── AGENTS.md                        # Local coding & constitutional rules for all swarm agents
├── pyproject.toml                   # uv build, entrypoints: `ont` and `ontology-mcp`
├── mocks/                           # Preserved interactive HTML mocks + feedback server
├── docs/
│   ├── architecture-explorer.html
│   └── plans/2026-12-29-v1-swarm-implementation-plan.md
├── src/ontology_toolkit/
│   ├── domain/                      # WAVE 0: Pure frozen types, Result[T], port protocols
│   │   ├── result.py
│   │   ├── identifiers.py           # BoundedContextId, ScopedEntityId
│   │   ├── models.py                # Entity, ActionContract, Invariant, FlowSpec, ADR
│   │   ├── evidence.py              # Provenance, ObservedFact, Proposal, RatificationProof, DriftAlert
│   │   └── verification.py          # VerificationVerdict, CounterexampleTrace, CoverageStatus
│   ├── store/                       # WAVE 1A: Git .ontology/ YAML/JSONL codec + disposable SQLite index
│   │   ├── workspace.py             # Atomic file IO for .ontology/{tbox,observed,proposals,drift,traces}
│   │   └── sqlite_index.py          # Ephemeral cache.sqlite (FTS5 search, 1/2-hop traversal, blast radius)
│   ├── extractors/                  # WAVE 1B: Component A deterministic & ADR extractors
│   │   ├── ast_sql.py               # Code symbols, imports, and embedded SQL table read/write detector
│   │   ├── openapi_ddl.py           # OpenAPI 3.x routes/DTOs, SQL DDL tables, Protobuf events
│   │   ├── adr_markdown.py          # TBox-constrained ADR / doc proposal extractor
│   │   └── scanner.py               # Multi-repo scan orchestrator + coverage manifest builder
│   ├── governance/                  # WAVE 1C: Component B alias disambiguation, ratification & drift
│   │   ├── polysemy.py              # Context-scoped alias resolver & cross-context collision detector
│   │   ├── lifecycle.py             # stage_proposal, ratify_proposal, TTL expiry sweep
│   │   └── drift.py                 # Observed-vs-Normative diff + staged-file contract validator
│   ├── verify/                      # WAVE 1D: Formal verification (Python BFS + TLA+/TLC + Trace Replay)
│   │   ├── bfs_checker.py           # Explicit-state BFS (quiescence, timeout nondeterminism, duplicates, timers)
│   │   ├── tla_compiler.py          # Deterministic .tla + .cfg + planted-mutant generator
│   │   ├── tlc_runner.py            # Optional pinned tla2tools.jar adapter + action-coverage parser
│   │   └── trace_validator.py       # JSONL log trace replay + AST unlogged-mutation sensor
│   ├── context/                     # WAVE 1E: Token-budgeted agent context & slice compiler
│   │   └── slice_compiler.py        # 500-1,500 token domain slice, blast-radius & action-contract formatter
│   ├── mcp/                         # WAVE 2A: Dual-mode MCP server (`implementation` vs `elicitation`)
│   │   └── server.py
│   └── cli/                         # WAVE 2B: `ont` CLI entrypoint
│       └── main.py
└── tests/
    ├── domain/
    ├── store/
    ├── extractors/
    ├── governance/
    ├── verify/
    ├── context/
    ├── mcp/
    ├── cli/
    └── e2e/                         # WAVE 3A: All 6 Developer User Journeys end-to-end
```

---

## 3. Swarm Execution Waves & Disjoint Concurrency Plan (`<= 5` Concurrent Agents)

To prevent merge conflicts and interface drift (**Distributed Monolith**), no two concurrent agents ever touch the same directory. Wave 0 freezes the shared `domain/` contracts before Wave 1 fans out to 5 parallel agents.

### Wave 0A — Software Factory Coding Standards & Mechanical Guardrails *(COMPLETED & ARMED)*
- **Status:** Installed, measured green, and enforced via `.git/hooks/pre-commit`, `./scripts/suites/guardrails.sh`, and `.github/workflows/ci.yml` before any feature code:
  - `CLAUDE.md` & `AGENTS.md` (15-line function target, max 3 indentation levels, `Ok[T] | Err` result objects, capability verbs, stubs over mocks, zero `try/except: pass`).
  - `ONT-COMP-R001` (`lizard` CCN `<= 15`, empty delete-only `.lizard-whitelist.txt`) & `ONT-SIZE-R001` (`<= 200` lines per new module).
  - `ONT-CORE-R001` (`.importlinter` with `include_external_packages = True` enforcing the Airplane Test on `domain/` and one-way layering).
  - `ONT-COUPLE-R001`, `ONT-SILENT-R001`, `ONT-GUARD-R001` (pinned Semgrep `1.163.0` + 14 planted-violation & non-vacuity tests in `scripts/tests/`).
  - `ONT-LEDGER-R001` (0 unenforced rule IDs), `ONT-EXPIRY-R001` (dated exception manifests), and `ONT-FLOOR-R001` (`suite_floors.json` with `max_skipped: 0`).

### Wave 0B — Frozen Domain Contracts *(Sequential, 1 Agent — Next Step Before Swarm Fan-Out)*
- **Deliverables:**
  1. `src/ontology_toolkit/domain/*` (`<= 200` lines each, `CCN <= 15`) + `tests/domain/`: All frozen dataclasses/Pydantic schemas (`ScopedEntityId`, `EntitySpec`, `ActionContract`, `StateTransition`, `FlowSpec`, `FlowStep`, `ObservedFact`, `Proposal`, `RatificationProof`, `DriftAlert`, `CoverageStatus`, `CounterexampleStep`, `VerificationVerdict`) using `Result[T] = Ok[T] | Err`.
- **Exit Gate:** `./scripts/suites/guardrails.sh && ./scripts/suites/unit.sh` green, raising `unit` floor in `suite_floors.json`.

---

### Wave 1 — Core Subsystems Fan-Out *(5 Concurrent Agents on Strictly Disjoint Directories)*

| Agent Slot | Owned Directory Slice (Disjoint) | Responsibilities & Key Capabilities | Unit Test Gate |
|---|---|---|---|
| **Agent 1A** *(Store & Graph Index)* | `src/ontology_toolkit/store/`<br>`tests/store/` | `.ontology/` directory layout, atomic temp-file YAML/JSONL persistence, disposable `.ontology/cache.sqlite` compiler with FTS5 search, 1-hop/2-hop neighbor queries, and directed/reverse blast-radius graph walk. | `pytest tests/store` |
| **Agent 1B** *(Component A Extractors)* | `src/ontology_toolkit/extractors/`<br>`tests/extractors/` | Multi-repo scanner (`ont scan`): TS/Python/C# symbol & embedded SQL `SELECT/UPDATE/INSERT` table-reference extractor (`tree-sitter` + deterministic SQL parser), OpenAPI 3.x DTO/route extractor, SQL DDL table extractor, Protobuf event parser, ADR markdown proposal parser, and repo `CoverageStatus` manifest. | `pytest tests/extractors` |
| **Agent 1C** *(Component B Governance & Drift)* | `src/ontology_toolkit/governance/`<br>`tests/governance/` | Polysemy/collision detector (`"Account"` across contexts), `bootstrap_tbox` draft generator, `stage_proposal` / `ratify_proposal` (`assumption -> proposed -> ratified -> superseded`), 21-day TTL expiry sweep, `diff_observed_vs_normative` (`DriftAlert` emitter), quarantine ledger, and `<50 ms` `validate_design_contract` (canonical glossary + `sole_reader`/`sole_writer` DB boundary linter). | `pytest tests/governance` |
| **Agent 1D** *(Formal BFS, TLA+/TLC & Trace Replay)* | `src/ontology_toolkit/verify/`<br>`tests/verify/` | **(1) Pure-Python BFS checker:** caller `timeout` over provider nondeterminism, `idempotent` collapse, `at-least-once` out-of-order duplicates, `TIMER` & `AWAIT`, quiescent completion (`AG EF`), frontier deadlock reporting, domain-prose counterexamples.<br>**(2) TLA+ Compiler & TLC Runner:** deterministic `.tla`/`.cfg` generation, planted-mutant vacuity check, per-action coverage check.<br>**(3) Trace Validator:** JSONL runtime trace replay via `implemented_by` bindings + AST unlogged-mutation guard. | `pytest tests/verify` |
| **Agent 1E** *(Token-Budgeted Context Compiler)* | `src/ontology_toolkit/context/`<br>`tests/context/` | Compiles compact, strictly token-budgeted (`500–1,500` tokens, `max_depth=2`, top-k edge ranking) responses for `get_domain_slice`, `check_blast_radius`, and `get_action_contract`, embedding `CoverageStatus` and `active_drift_warnings` so agents don't imitate quarantined bad code. | `pytest tests/context` |

---

### Wave 2 — Surface Adapters *(2 Concurrent Agents on Disjoint Directories)*

| Agent Slot | Owned Directory Slice (Disjoint) | Responsibilities & Key Capabilities | Integration Gate |
|---|---|---|---|
| **Agent 2A** *(Dual-Mode MCP Server)* | `src/ontology_toolkit/mcp/`<br>`tests/mcp/` | `ontology-mcp` server supporting `--mode=implementation` (registers **only** `get_domain_slice`, `check_blast_radius`, `get_action_contract`, `validate_design_contract`, `verify_flow`, `validate_traces`) and `--mode=elicitation` (adds `stage_proposal`, `ratify_proposal`, `quarantine_drift`, `resolve_scoped_alias`). Tested in-memory over MCP client-server session. | `pytest tests/mcp` |
| **Agent 2B** *(`ont` Developer CLI)* | `src/ontology_toolkit/cli/`<br>`tests/cli/` | Full `ont` CLI (`init`, `scan`, `bootstrap-tbox`, `slice`, `blast`, `validate-contract`, `triage`, `verify`, `validate-traces`, `mcp`) with `--json` output for CI/Factory Loop Gates and clean human terminal formatting + non-zero exit codes on violations. | `pytest tests/cli` |

---

### Wave 3 — 6-Journey Tracer-Bullet E2E Suite & Constitutional Audit *(2 Concurrent Agents)*

1. **Agent 3A (`tests/e2e/` — All 6 User Journeys Verified Against Realistic Multi-Repo Fixture):**
   - **J1 Brownfield Bootstrap:** Scans fixture repos (`identity-api`, `checkout-svc`, `billing-api`), detects `"Account"` polysemy + `reconcile.ts:84` illegal SQL read, splits contexts, quarantines `DRIFT-001`, ratifies baseline TBox.
   - **J2 Daily IDE Coding:** Queries `get_domain_slice` (`<1,500` tokens, flags unindexed `legacy-mailer`), checks blast radius on `Billing::Invoice`, catches `customerOrgId` naming violation in `<50 ms` via `ont validate-contract`.
   - **J3 Vela Elicitation + 34ms BFS Race Catch:** Stages `assumption` (verifies invisible to implementation slice), ratifies via `policy="vela:grill"`, runs `ont verify --engine=bfs` on Tidepay delayed-webhook + 10m expiry timer flow, asserts exact 6-step race counterexample (`Order=canceled && Invoice=paid`), applies compensation rule, re-verifies green.
   - **J4 Software Factory Frozen-Spec Loop + TLC/Trace Gate:** Asserts `--mode=implementation` rejects/hides mutation calls, verifies TLA+ `.tla` + planted mutant emission, checks AST write-coverage guard catches uninstrumented SQL `UPDATE`, and validates test execution traces.
   - **J5 Nightly Drift & TTL Triage:** Detects post-ratification `account_id` OpenAPI drift without overwriting `ADR-011`, archives 21-day expired Slack brainstorm proposal.
   - **J6 Prod Incident Trace Replay:** Replays `incident-req-99b1.jsonl` through `ont validate-traces`, pinpoints non-idempotent duplicate `PaymentAuthorized` rejection at exact `file:line`, and locks regression trace.
2. **Agent 3B (Zero-History Constitutional Audit — Read-Only):**
   - Audits codebase against `CLAUDE.md` & `AGENTS.md`: checks for any `Silent Fallback`, `God Class`, `Leaky Narrative`, `Infected Core`, or vacuous tests; verifies full suite runtime (`<5s`) and `ruff check` cleanliness.
