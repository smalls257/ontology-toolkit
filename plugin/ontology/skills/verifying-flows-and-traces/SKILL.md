---
name: verifying-flows-and-traces
description: Verifies multi-step workflows, webhooks, retries, timeouts, timers, and runtime execution traces against TBox flow specifications. Use when modifying stateful or asynchronous workflows or debugging multi-service incidents.
---

# Verifying Flows and Traces

## Workflow

1. **Run fast BFS state-space verification (`<500ms`)**
   When modifying multi-step workflows, webhooks, retry/timeout policies, or timers, call `verify_flow` with the fast explicit-state engine first:
   - `flow_id`: the target `FlowSpec` ID from `.ontology/tbox/`
   - `engine`: `"bfs"`
   This catches unreachable states, deadlocks, and ordering races immediately.

2. **Run TLA+/TLC concurrent model checking**
   For concurrent transitions, distributed locks, or before finalizing a critical workflow change, call `verify_flow` with the TLC engine:
   - `flow_id`: the target `FlowSpec` ID
   - `engine`: `"tlc"`
   TLC performs exhaustive concurrent model checking and mutant-kill verification using the SHA256-pinned `tla2tools.jar`.

3. **Validate runtime execution traces**
   When debugging multi-service incidents or verifying regression behavior:
   - Call `validate_traces(flow_id="<flow_id>", include_saved_regressions=True)` to replay committed regression traces in `.ontology/traces/` against the TBox flow and AST-observed writes.
   - To check an incident log, pass `trace_events=[...]` decoded from the incident JSONL events alongside `flow_id`.
