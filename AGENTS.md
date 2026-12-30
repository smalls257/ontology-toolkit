# AGENTS.md — Local Operating Rules for `ontology-toolkit`

Read this file and `CLAUDE.md` before modifying any package or script in this repository.

## Architectural Boundary
`ontology-toolkit` is a **100% self-contained current-state ontology, drift sensor, BFS/TLA+ formal verifier, and MCP harness**. It has zero knowledge of Vela's project-management internals or Software Factory's cycle-lease runtime (`ONT-COUPLE-R001`).

## Enforced Rule Ledger (`ONT-LEDGER-R001`)
Every rule ID below has a live mechanical enforcer and a planted-violation test. Do not mint a new rule ID in prose without adding its Semgrep rule or architecture test in the same commit:

- `ONT-COMP-R001` — Per-function cyclomatic complexity `<= 15` (`scripts/gates/check_complexity.sh`, delete-only `.lizard-whitelist.txt`).
- `ONT-SIZE-R001` — New non-test Python modules `<= 200` lines (`scripts/gates/check_module_size.py`).
- `ONT-CORE-R001` — Transitive import purity for `ontology_toolkit.domain` and one-way adapter layering (`.importlinter`).
- `ONT-COUPLE-R001` — Zero Vela or Software Factory vocabulary inside `src/ontology_toolkit/` (`.semgrep/core/no-consumer-vocabulary.yaml`).
- `ONT-SILENT-R001` — Zero silent exception swallowing (`except ...: pass` or bare `except:`) (`.semgrep/core/no-silent-fallback.yaml`).
- `ONT-GUARD-R001` — Checkers anchor to `--root` / `git rev-parse --show-toplevel`, never `Path.cwd()` / `os.getcwd()` (`.semgrep/guardrails/checker-hygiene.yaml`).
- `ONT-LEDGER-R001` — Zero unenforced rule IDs declared in `AGENTS.md` (`scripts/check_rule_ledger.py`).
- `ONT-EXPIRY-R001` — Every exception/ratchet manifest carries a machine-checked ISO `expires` date, `owner`, and `reason` (`scripts/gates/check_expiries.py`).
- `ONT-FLOOR-R001` — Test suites assert non-zero passed floor and zero unexpected skips (`scripts/gates/assert_suite_floor.py`).

## Verification Command Before Any Commit or Subagent Handoff
```bash
./scripts/suites/guardrails.sh
./scripts/suites/unit.sh
```
