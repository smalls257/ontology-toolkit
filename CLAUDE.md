# Ontology Toolkit — Coding Standards & Guardrails

Aligned with `software-factory` engineering standards. Every module in `src/ontology_toolkit/` must be independently testable, substrate-free at the core, and atomically replaceable without touching unrelated packages.

---

## Code Style & Complexity Guardrails

### Structure
- **Top-down reading order:** High-level entry points first, helpers below. The top of a file reads like a summary of what it does.
- **15-line limit per function:** If a function exceeds 15 lines, extract a named helper. The helper's name is the documentation.
- **Max 3 levels of indentation:** Invert conditions and return early, or extract a helper.
- **One job per function:** If describing a function requires "and", split it.
- **Cyclomatic complexity <= 15 (`ONT-COMP-R001`):** Enforced per-function by `lizard` (`scripts/gates/check_complexity.sh`) with a delete-only `.lizard-whitelist.txt`.
- **Module size <= 200 lines (`ONT-SIZE-R001`):** Enforced by `scripts/gates/check_module_size.py` (blocks any new non-test `.py` file over 200 lines; warns on modified legacy files).
- **No God Classes:** Domain entities and value objects never own I/O or orchestration.

### Naming & Comments
- **Business-domain capability verbs:** `ratify_proposal`, `compile_domain_slice`, `replay_execution_trace`, `quarantine_drift_alert` — never `handle_data`, `process_item`, `do_thing`, `Manager`, or `Helper`.
- **Descriptive state variables:** `ratified_entities`, `unindexed_repos`, `quarantined_alerts` — never `list`, `result`, `data`.
- **Python `snake_case`** throughout. American English spelling everywhere.
- **Comments explain *why*, never *what*:** Business invariants, non-obvious trade-offs, and failure modes prevented. Delete Fossil Comments immediately.

### Result Objects (`Ok[T] | Err`)
Prefer functional result types (`ontology_toolkit.domain.result.Result`) over `None` returns or exceptions for operations with expected domain failure modes:

```python
from ontology_toolkit.domain.result import Err, Ok, Result

match result:
    case Ok(value):
        ...
    case Err(error):
        ...
```

- Do not catch programmer errors or unexpected exceptions defensively (`ONT-SILENT-R001` bans bare `except:` and `except ...: pass`).
- **Stubs over mocks in tests:** Return real-shaped frozen domain objects from in-memory test doubles rather than asserting on mock call counts.

---

## Mechanical Guardrails (Pre-Commit & CI)

Install local git hooks once after cloning:

```bash
./scripts/install-hooks.sh
```

Every rule ID declared in `AGENTS.md` is backed by an automated check (`ONT-LEDGER-R001`):

- **`ONT-CORE-R001` (`.importlinter`):** Transitive import-graph purity (`include_external_packages = True`). Core domain cannot import `mcp`, `typer`, `sqlite3`, HTTP libraries, or surface adapters; subsystems cannot import `cli` or `mcp`.
- **`ONT-COUPLE-R001` (`.semgrep/core/no-consumer-vocabulary.yaml`):** Keeps `ontology-toolkit` self-contained by banning Vela-specific (`grill_session`, `vela_vault`, `epc_id`, `unk_id`) and Software Factory-specific (`cycle_lease`, `factory_state`, `loop_pin`, `catalog_node`) identifiers.
- **`ONT-SILENT-R001` (`.semgrep/core/no-silent-fallback.yaml`):** Bans `except: pass` and bare `except:` across `src/` and `scripts/`.
- **`ONT-GUARD-R001` (`.semgrep/guardrails/checker-hygiene.yaml`):** Bans `os.getcwd()` and `Path.cwd()` in `scripts/` so checkers never scan an empty working directory vacuously; every rule ships with a planted-violation test in `scripts/tests/test_guardrail_rules_fire.py` and non-vacuity target check in `scripts/tests/test_no_vacuous_semgrep_packs.py`.
- **`ONT-EXPIRY-R001` (`scripts/gates/check_expiries.py`):** Every exception manifest under `scripts/gates/` or `scripts/ratchet/` must carry `expires`, `owner`, and `reason`.
- **`ONT-FLOOR-R001` (`scripts/gates/assert_suite_floor.py`):** Test suites fail if collected/passed counts drop below `scripts/gates/suite_floors.json` or if tests skip unexpectedly.
