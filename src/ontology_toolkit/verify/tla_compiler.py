"""Deterministic concurrent TLA+ module, TLC config, and behavioral-mutant compiler."""

from __future__ import annotations

import re
from collections.abc import Sequence

from ontology_toolkit.domain.models import EntitySpec, FlowSpec
from ontology_toolkit.verify._ident_map import build_unique_ident_map, sanitize_ident
from ontology_toolkit.verify.tla_actions import TlaSymbolTable, emit_all_actions

_SCOPED_ENTITY_RE = re.compile(r"[A-Z][A-Za-z0-9_-]*::[A-Z][A-Za-z0-9_-]*")
_NEQ_TARGET_RE = re.compile(r"([A-Za-z0-9_:-]+(?:::[A-Za-z0-9_.-]+)?)\s*(?:!=|#)\s*([A-Za-z0-9_./'\"-]+)")
_EQ_TARGET_RE = re.compile(r"([A-Za-z0-9_:-]+(?:::[A-Za-z0-9_.-]+)?)\s*(?:==|=)\s*([A-Za-z0-9_./'\"-]+)")


def compile_tla_spec(
    flow: FlowSpec,
    entities: Sequence[EntitySpec] = (),
) -> tuple[str, str, str]:
    """Compile (tla_module_text, tlc_cfg_text, planted_mutant_tla_text)."""
    del entities
    mod_name = sanitize_ident(flow.flow_id, fallback="FlowSpec")
    symbols = build_symbol_table(flow)
    tla_text = _render_module(mod_name, flow, symbols)
    mutate_step, mutant_safety = _build_mutant_config(flow, symbols.entity_vars)
    mutant_text = _render_module(
        mod_name, flow, symbols, mutate_step=mutate_step, custom_safety=mutant_safety
    )
    cfg_text = "SPECIFICATION Spec\nINVARIANT Safety\n"
    return tla_text, cfg_text, mutant_text


def build_symbol_table(flow: FlowSpec) -> TlaSymbolTable:
    """Build deterministic collision-free TLA+ variable mappings for a FlowSpec."""
    entity_vars = build_unique_ident_map(_collect_entity_keys(flow), prefix="v", fallback="ent")
    mailbox_vars = {
        idx: f"mb_{idx}"
        for idx, step in enumerate(flow.steps)
        if step.kind in ("handle_event", "await_signal")
    }
    subscribed = {flow.steps[idx].event_name or flow.steps[idx].step_id for idx in mailbox_vars}
    orphan_vars = build_unique_ident_map(
        sorted(_collect_emitted_events(flow) - subscribed), prefix="ev_orphan", fallback="ev"
    )
    timer_vars, retry_vars, effect_vars, handled_vars = _build_step_var_maps(flow)
    return TlaSymbolTable(
        entity_vars=entity_vars,
        mailbox_vars=mailbox_vars,
        orphan_vars=orphan_vars,
        timer_vars=timer_vars,
        retry_vars=retry_vars,
        effect_vars=effect_vars,
        handled_vars=handled_vars,
    )


def _build_step_var_maps(
    flow: FlowSpec,
) -> tuple[dict[int, str], dict[int, str], dict[int, str], dict[int, str]]:
    timer_vars: dict[int, str] = {}
    retry_vars: dict[int, str] = {}
    effect_vars: dict[int, str] = {}
    handled_vars: dict[int, str] = {}
    for idx, step in enumerate(flow.steps):
        if step.kind == "timer":
            timer_vars[idx] = f"timer_{idx}_fired"
        elif step.kind == "handle_event":
            handled_vars[idx] = f"handled_{idx}"
        elif step.kind == "call" and step.can_timeout and step.max_retries > 0:
            retry_vars[idx] = f"attempts_{idx}"
            if not step.idempotent:
                effect_vars[idx] = f"eff_{idx}"
    return timer_vars, retry_vars, effect_vars, handled_vars


def _build_mutant_config(
    flow: FlowSpec,
    entity_vars: dict[str, str],
) -> tuple[tuple[int, str] | None, str | None]:
    implications = [inv for inv in flow.invariants if "=>" in inv]
    if implications:
        negated = [
            f"~{_translate_invariant(inv.split('=>', 1)[0], entity_vars)}"
            for inv in implications
        ]
        return None, "Safety ==\n    /\\ " + "\n    /\\ ".join(negated) + "\n"
    for inv in flow.invariants:
        mutate = _find_corrupting_step(flow, inv)
        if mutate is not None:
            return mutate, None
    return None, "Safety == FALSE\n"


def _find_corrupting_step(flow: FlowSpec, inv: str) -> tuple[int, str] | None:
    for regex, override in ((_NEQ_TARGET_RE, None), (_EQ_TARGET_RE, "__mutant_violated__")):
        for match in regex.finditer(inv):
            ent, val = match.group(1), match.group(2).strip("'\"")
            for idx, step in enumerate(flow.steps):
                if step.entity_id is not None and step.entity_id.canonical == ent and step.to_state is not None:
                    return idx, override or val
    return None


def _render_module(
    mod_name: str,
    flow: FlowSpec,
    symbols: TlaSymbolTable,
    mutate_step: tuple[int, str] | None = None,
    custom_safety: str | None = None,
) -> str:
    all_vars = symbols.all_vars()
    action_defs, next_names = emit_all_actions(flow, symbols, mutate_step=mutate_step)
    safety = custom_safety if custom_safety is not None else _render_safety(flow, symbols)
    lines = [
        f"---- MODULE {mod_name} ----",
        "EXTENDS Naturals",
        f"VARIABLES {', '.join(all_vars)}",
        f"vars == <<{', '.join(all_vars)}>>",
        "",
        _render_init(flow, symbols),
        "",
        *action_defs,
        _render_next(next_names),
        "Spec == Init /\\ [][Next]_vars",
        "",
        safety,
        "====",
        "",
    ]
    return "\n".join(lines)


def _render_init(flow: FlowSpec, symbols: TlaSymbolTable) -> str:
    clauses = ["pc = 0"]
    for key, var in symbols.entity_vars.items():
        clauses.append(f'{var} = "{flow.initial_states.get(key, "init")}"')
    for mb_var in symbols.mailbox_vars.values():
        clauses.append(f"{mb_var} = 0")
    for orph_var in symbols.orphan_vars.values():
        clauses.append(f"{orph_var} = 0")
    for t_var in symbols.timer_vars.values():
        clauses.append(f"{t_var} = FALSE")
    for r_var in symbols.retry_vars.values():
        clauses.append(f"{r_var} = 0")
    for eff_var in symbols.effect_vars.values():
        clauses.append(f"{eff_var} = 0")
    for h_var in symbols.handled_vars.values():
        clauses.append(f"{h_var} = FALSE")
    return "Init ==\n    /\\ " + "\n    /\\ ".join(clauses)


def _render_next(next_names: list[str]) -> str:
    return "Next ==\n    \\/ " + "\n    \\/ ".join(next_names) + "\n"


def _render_safety(flow: FlowSpec, symbols: TlaSymbolTable) -> str:
    clauses = [_translate_invariant(inv, symbols.entity_vars) for inv in flow.invariants]
    clauses.extend(f"({eff_var} <= 1)" for eff_var in symbols.effect_vars.values())
    if not clauses:
        return "Safety == TRUE\n"
    return "Safety ==\n    /\\ " + "\n    /\\ ".join(clauses) + "\n"


def _translate_invariant(rule: str, entity_vars: dict[str, str]) -> str:
    text = re.sub(r"'([^']*)'", r'"\1"', rule.strip())
    for key, var in sorted(entity_vars.items(), key=lambda item: -len(item[0])):
        text = text.replace(key, var)
    text = text.replace("&&", "/\\").replace("||", "\\/")
    text = text.replace("~=", "#").replace("!=", "#").replace("==", "=")
    text = text.replace("!", "~")
    entity_var_set = set(entity_vars.values())

    def _quote_rhs(match: re.Match[str]) -> str:
        op, token = match.group(1), match.group(2)
        if token in entity_var_set:
            return f"{op} {token}"
        return f'{op} "{token}"'

    text = re.sub(r"([=#])\s*([A-Za-z0-9_./-]+)", _quote_rhs, text)
    return f"({text})"


def _collect_entity_keys(flow: FlowSpec) -> list[str]:
    keys = set(flow.initial_states.keys()) | set(flow.terminal_states.keys())
    for step in flow.steps:
        if step.entity_id is not None:
            keys.add(step.entity_id.canonical)
    for inv in flow.invariants:
        keys.update(_SCOPED_ENTITY_RE.findall(inv))
    return sorted(keys)


def _collect_emitted_events(flow: FlowSpec) -> set[str]:
    return {
        step.event_name or step.step_id
        for step in flow.steps
        if step.kind == "emit_event"
    }
