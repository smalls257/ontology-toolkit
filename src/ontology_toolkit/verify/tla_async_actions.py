"""Asynchronous TLA+ action disjunct emitters (handle_event, timer, lossy drops)."""

from __future__ import annotations

from collections.abc import Callable

from ontology_toolkit.domain.models import FlowSpec, FlowStep
from ontology_toolkit.verify._ident_map import sanitize_ident


def emit_handle_event_action(
    idx: int,
    step: FlowStep,
    flow: FlowSpec,
    entity_vars: dict[str, str],
    mailbox_vars: dict[int, str],
    handled_vars: dict[int, str],
    format_fn: Callable[[list[str], list[str], set[str]], str],
    entity_fn: Callable[..., None],
    name_fn: Callable[[int, FlowStep], str],
) -> tuple[list[str], list[str]]:
    """Emit `handle_event`, `Skip`, and end-of-flow `DiscardUnmatched` disjuncts."""
    name = name_fn(idx, step)
    mb_var = mailbox_vars[idx]
    h_var = handled_vars[idx]
    guards = [f"{mb_var} > 0"]
    updates = [
        f"{mb_var}' = {mb_var} - 1",
        f"{h_var}' = TRUE",
        f"pc' = IF pc = {idx} THEN {idx + 1} ELSE pc",
    ]
    changed: set[str] = {"pc", mb_var, h_var}
    entity_fn(step, entity_vars, guards, updates, changed, include_guard=True)
    defs = [f"{name} ==\n{format_fn(guards, updates, changed)}\n"]
    names = [name]
    skip_conds = [h_var, f"{mb_var} = 0"]
    has_guard = step.entity_id is not None and step.from_state is not None
    if has_guard and step.entity_id is not None:
        e_var = entity_vars[step.entity_id.canonical]
        skip_conds.append(f'{e_var} # "{step.from_state}"')
    skip_name = f"Skip_{idx}_{sanitize_ident(step.step_id, 'hdl')}"
    skip_body = format_fn([f"pc = {idx}", f"({' \\/ '.join(skip_conds)})"], [f"pc' = {idx + 1}"], {"pc"})
    defs.append(f"{skip_name} ==\n{skip_body}\n")
    names.append(skip_name)
    if has_guard and step.entity_id is not None:
        e_var = entity_vars[step.entity_id.canonical]
        disc_name = f"DiscardUnmatched_{idx}_{sanitize_ident(step.step_id, 'hdl')}"
        done_guard = _discard_done_guard(flow, entity_vars)
        disc_body = format_fn(
            [done_guard, f"{mb_var} > 0", f'{e_var} # "{step.from_state}"'],
            [f"{mb_var}' = 0"],
            {mb_var},
        )
        defs.append(f"{disc_name} ==\n{disc_body}\n")
        names.append(disc_name)
    return defs, names


def _discard_done_guard(flow: FlowSpec, entity_vars: dict[str, str]) -> str:
    pc_done = f"pc = {len(flow.steps)}"
    term_conds = [
        f"{entity_vars[ent]} \\in {{{', '.join(f'\"{s}\"' for s in allowed)}}}"
        for ent, allowed in sorted(flow.terminal_states.items())
        if ent in entity_vars and allowed
    ]
    if not term_conds:
        return pc_done
    return f"({pc_done} \\/ ({' /\\ '.join(term_conds)}))"


def emit_timer_actions(
    idx: int,
    step: FlowStep,
    entity_vars: dict[str, str],
    timer_vars: dict[int, str],
    format_fn: Callable[[list[str], list[str], set[str]], str],
    entity_fn: Callable[..., None],
    name_fn: Callable[[int, FlowStep], str],
) -> tuple[list[str], list[str]]:
    """Emit concurrent `timer` disjunct and optional `pc` skip when guard is false."""
    name = name_fn(idx, step)
    t_var = timer_vars[idx]
    guards = [f"~{t_var}"]
    updates = [f"{t_var}' = TRUE", f"pc' = IF pc = {idx} THEN {idx + 1} ELSE pc"]
    changed: set[str] = {"pc", t_var}
    entity_fn(step, entity_vars, guards, updates, changed)
    defs = [f"{name} ==\n{format_fn(guards, updates, changed)}\n"]
    names = [name]
    skip_name = f"Skip_{idx}_{sanitize_ident(step.step_id, 'tmr')}"
    if step.entity_id is not None and step.from_state is not None:
        e_var = entity_vars[step.entity_id.canonical]
        skip_guard = f'({t_var} \\/ {e_var} # "{step.from_state}")'
    else:
        skip_guard = t_var
    skip_body = format_fn([f"pc = {idx}", skip_guard], [f"pc' = {idx + 1}"], {"pc"})
    defs.append(f"{skip_name} ==\n{skip_body}\n")
    names.append(skip_name)
    return defs, names


def emit_drop_actions(
    flow: FlowSpec,
    mailbox_vars: dict[int, str],
    orphan_vars: dict[str, str],
    format_fn: Callable[[list[str], list[str], set[str]], str],
) -> tuple[list[str], list[str]]:
    """Emit nondeterministic `Drop` disjuncts for `may_be_lost` mailboxes."""
    lossy_events = {
        step.event_name or step.step_id
        for step in flow.steps
        if step.kind == "emit_event" and step.delivery == "may_be_lost"
    }
    defs: list[str] = []
    names: list[str] = []
    for sub_idx, mb_var in mailbox_vars.items():
        ev = flow.steps[sub_idx].event_name or flow.steps[sub_idx].step_id
        if ev in lossy_events:
            name = f"Drop_mb_{sub_idx}"
            defs.append(f"{name} ==\n{format_fn([f'{mb_var} > 0'], [f'{mb_var}\' = 0'], {mb_var})}\n")
            names.append(name)
    for ev, orph_var in orphan_vars.items():
        if ev in lossy_events:
            name = f"Drop_{orph_var}"
            defs.append(f"{name} ==\n{format_fn([f'{orph_var} > 0'], [f'{orph_var}\' = 0'], {orph_var})}\n")
            names.append(name)
    return defs, names


def emit_call_timeout_actions(
    idx: int,
    step: FlowStep,
    entity_vars: dict[str, str],
    retry_vars: dict[int, str],
    effect_vars: dict[int, str],
    format_fn: Callable[[list[str], list[str], set[str]], str],
    entity_fn: Callable[..., None],
    name_fn: Callable[[int, FlowStep], str],
) -> tuple[list[str], list[str]]:
    """Emit nondeterministic call success, timeout-with-effect, and timeout-noop disjuncts."""
    base = name_fn(idx, step)
    defs: list[str] = []
    names: list[str] = []
    for suffix, apply_effect, is_timeout in (
        ("ok", True, False),
        ("timeout_effect", True, True),
        ("timeout_noop", False, True),
    ):
        name = f"{base}_{suffix}"
        guards, updates, changed = _build_call_clauses(
            idx, step, entity_vars, retry_vars, effect_vars, entity_fn, apply_effect, is_timeout
        )
        defs.append(f"{name} ==\n{format_fn(guards, updates, changed)}\n")
        names.append(name)
    return defs, names


def _build_call_clauses(
    idx: int,
    step: FlowStep,
    entity_vars: dict[str, str],
    retry_vars: dict[int, str],
    effect_vars: dict[int, str],
    entity_fn: Callable[..., None],
    apply_effect: bool,
    is_timeout: bool,
) -> tuple[list[str], list[str], set[str]]:
    guards = [f"pc = {idx}"]
    updates: list[str] = []
    changed: set[str] = {"pc"}
    entity_fn(step, entity_vars, guards, updates, changed, include_update=apply_effect)
    if apply_effect and idx in effect_vars:
        eff_var = effect_vars[idx]
        updates.append(f"{eff_var}' = IF {eff_var} < 2 THEN {eff_var} + 1 ELSE 2")
        changed.add(eff_var)
    if is_timeout and idx in retry_vars:
        r_var = retry_vars[idx]
        updates.append(f"pc' = IF {r_var} < {step.max_retries} THEN {idx} ELSE {idx + 1}")
        updates.append(f"{r_var}' = IF {r_var} < {step.max_retries} THEN {r_var} + 1 ELSE {r_var}")
        changed.add(r_var)
    else:
        updates.append(f"pc' = {idx + 1}")
    return guards, updates, changed
