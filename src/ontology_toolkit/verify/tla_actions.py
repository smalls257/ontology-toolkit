"""Sequential TLA+ action emitters and shared symbol-table helpers."""

from __future__ import annotations

from dataclasses import dataclass, field, replace

from ontology_toolkit.domain.models import FlowSpec, FlowStep
from ontology_toolkit.verify._ident_map import sanitize_ident
from ontology_toolkit.verify.tla_async_actions import (
    emit_call_timeout_actions,
    emit_drop_actions,
    emit_handle_event_action,
    emit_timer_actions,
)


@dataclass(frozen=True)
class TlaSymbolTable:
    """Sanitized TLA+ variable mappings for a FlowSpec."""

    entity_vars: dict[str, str]
    mailbox_vars: dict[int, str] = field(default_factory=dict)
    orphan_vars: dict[str, str] = field(default_factory=dict)
    timer_vars: dict[int, str] = field(default_factory=dict)
    retry_vars: dict[int, str] = field(default_factory=dict)
    effect_vars: dict[int, str] = field(default_factory=dict)
    handled_vars: dict[int, str] = field(default_factory=dict)

    def all_vars(self) -> list[str]:
        return [
            "pc",
            *self.entity_vars.values(),
            *self.mailbox_vars.values(),
            *self.orphan_vars.values(),
            *self.timer_vars.values(),
            *self.retry_vars.values(),
            *self.effect_vars.values(),
            *self.handled_vars.values(),
        ]


def action_name(idx: int, step: FlowStep) -> str:
    """Return the primary TLA+ action name for a FlowStep."""
    return f"Step_{idx}_{sanitize_ident(step.step_id, fallback='act')}"


def emit_all_actions(
    flow: FlowSpec,
    symbols: TlaSymbolTable,
    mutate_step: tuple[int, str] | None = None,
) -> tuple[list[str], list[str]]:
    """Return (action_definitions, next_disjunct_names) for `flow`."""
    defs: list[str] = []
    names: list[str] = []
    for idx, raw_step in enumerate(flow.steps):
        step = replace(raw_step, to_state=mutate_step[1]) if mutate_step and idx == mutate_step[0] else raw_step
        step_defs, step_names = _emit_step_actions(idx, step, flow, symbols)
        defs.extend(step_defs)
        names.extend(step_names)
    drop_defs, drop_names = emit_drop_actions(
        flow,
        symbols.mailbox_vars,
        symbols.orphan_vars,
        lambda g, u, c: _format_conjunction(g, u, c, symbols),
    )
    defs.extend(drop_defs)
    names.extend(drop_names)
    term_def, term_name = _emit_terminal_stutter(flow, symbols)
    return [*defs, term_def], [*names, term_name]


def _emit_step_actions(
    idx: int,
    step: FlowStep,
    flow: FlowSpec,
    symbols: TlaSymbolTable,
) -> tuple[list[str], list[str]]:
    fmt = lambda g, u, c: _format_conjunction(g, u, c, symbols)  # noqa: E731
    if step.kind == "emit_event":
        return _emit_event_actions(idx, step, flow, symbols)
    if step.kind == "handle_event":
        return emit_handle_event_action(
            idx, step, flow, symbols.entity_vars, symbols.mailbox_vars,
            symbols.handled_vars, fmt, _add_entity_guard_and_update, action_name,
        )
    if step.kind == "timer":
        return emit_timer_actions(
            idx, step, symbols.entity_vars, symbols.timer_vars,
            fmt, _add_entity_guard_and_update, action_name,
        )
    if step.kind == "call" and step.can_timeout:
        return emit_call_timeout_actions(
            idx, step, symbols.entity_vars, symbols.retry_vars, symbols.effect_vars,
            fmt, _add_entity_guard_and_update, action_name,
        )
    return _emit_sequential_action(idx, step, symbols)


def _emit_sequential_action(
    idx: int,
    step: FlowStep,
    symbols: TlaSymbolTable,
) -> tuple[list[str], list[str]]:
    name = action_name(idx, step)
    guards = [f"pc = {idx}"]
    updates = [f"pc' = {idx + 1}"]
    changed: set[str] = {"pc"}
    _add_entity_guard_and_update(step, symbols.entity_vars, guards, updates, changed)
    if step.kind == "await_signal":
        mb_var = symbols.mailbox_vars[idx]
        guards.append(f"{mb_var} > 0")
        updates.append(f"{mb_var}' = {mb_var} - 1")
        changed.add(mb_var)
    body = _format_conjunction(guards, updates, changed, symbols)
    return [f"{name} ==\n{body}\n"], [name]


def _emit_event_actions(
    idx: int,
    step: FlowStep,
    flow: FlowSpec,
    symbols: TlaSymbolTable,
) -> tuple[list[str], list[str]]:
    base_name = action_name(idx, step)
    event = step.event_name or step.step_id
    target_vars = [
        symbols.mailbox_vars[sub_idx]
        for sub_idx, sub_step in enumerate(flow.steps)
        if sub_step.kind in ("handle_event", "await_signal")
        and (sub_step.event_name or sub_step.step_id) == event
    ] or [symbols.orphan_vars[event]]
    counts = (1, 2) if step.delivery == "at_least_once" else (1,)
    defs: list[str] = []
    names: list[str] = []
    for count in counts:
        name = f"{base_name}_{count}x" if len(counts) > 1 else base_name
        updates = [f"pc' = {idx + 1}"]
        changed: set[str] = {"pc"}
        for mb_var in target_vars:
            updates.append(f"{mb_var}' = IF {mb_var} + {count} > 4 THEN 4 ELSE {mb_var} + {count}")
            changed.add(mb_var)
        body = _format_conjunction([f"pc = {idx}"], updates, changed, symbols)
        defs.append(f"{name} ==\n{body}\n")
        names.append(name)
    return defs, names


def _emit_terminal_stutter(flow: FlowSpec, symbols: TlaSymbolTable) -> tuple[str, str]:
    if not flow.steps and not flow.terminal_states:
        return "Stutter == UNCHANGED vars\n", "Stutter"
    conds: list[str] = []
    if not flow.terminal_states:
        conds.append(f"pc = {len(flow.steps)}")
    else:
        for ent_key, allowed in sorted(flow.terminal_states.items()):
            if ent_key in symbols.entity_vars and allowed:
                e_var = symbols.entity_vars[ent_key]
                quoted = ", ".join(f'"{s}"' for s in allowed)
                conds.append(f"{e_var} \\in {{{quoted}}}")
    for mb_var in symbols.mailbox_vars.values():
        conds.append(f"{mb_var} = 0")
    for orph_var in symbols.orphan_vars.values():
        conds.append(f"{orph_var} = 0")
    conds.append("UNCHANGED vars")
    body = "    /\\ " + "\n    /\\ ".join(conds)
    return f"Terminated ==\n{body}\n", "Terminated"


def _add_entity_guard_and_update(
    step: FlowStep,
    entity_vars: dict[str, str],
    guards: list[str],
    updates: list[str],
    changed: set[str],
    include_guard: bool = True,
    include_update: bool = True,
) -> None:
    if step.entity_id is None or step.entity_id.canonical not in entity_vars:
        return
    var = entity_vars[step.entity_id.canonical]
    if include_guard and step.from_state is not None:
        guards.append(f'{var} = "{step.from_state}"')
    if include_update and step.to_state is not None:
        updates.append(f'{var}\' = "{step.to_state}"')
        changed.add(var)


def _format_conjunction(
    guards: list[str],
    updates: list[str],
    changed: set[str],
    symbols: TlaSymbolTable,
) -> str:
    unchanged = [var for var in symbols.all_vars() if var not in changed]
    clauses = [*guards, *updates]
    if unchanged:
        clauses.append(f"UNCHANGED <<{', '.join(unchanged)}>>")
    return "    /\\ " + "\n    /\\ ".join(clauses)
