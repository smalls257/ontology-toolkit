"""Tests for deterministic TLA+ compilation and TLC runner integration."""

from __future__ import annotations

from pathlib import Path

from ontology_toolkit.domain import Err, FlowSpec, FlowStep, Ok, ScopedEntityId
from ontology_toolkit.verify import compile_tla_spec, verify_flow_tlc

ORDER_ID = ScopedEntityId("checkout", "Order", "Checkout")


def _sample_flow() -> FlowSpec:
    return FlowSpec(
        flow_id="order-commit",
        title="Order commit flow",
        initial_states={"Checkout::Order": "pending"},
        terminal_states={"Checkout::Order": ("paid",)},
        invariants=("Checkout::Order != broken",),
        steps=(
            FlowStep(
                step_id="mark_paid",
                kind="set_state",
                actor="checkout",
                entity_id=ORDER_ID,
                from_state="pending",
                to_state="paid",
            ),
        ),
    )


def test_compile_tla_spec_is_deterministic_and_complete() -> None:
    flow = _sample_flow()
    first = compile_tla_spec(flow)
    second = compile_tla_spec(flow)
    assert first == second
    tla_text, cfg_text, mutant_text = first
    assert "---- MODULE order_commit ----" in tla_text
    assert "Init ==" in tla_text
    assert "Next ==" in tla_text
    assert "Spec == Init /\\ [][Next]_vars" in tla_text
    assert "SPECIFICATION Spec" in cfg_text
    assert "INVARIANT Safety" in cfg_text
    assert 'v_Checkout__Order\' = "broken"' in mutant_text


def test_verify_flow_tlc_without_jar_returns_err(monkeypatch) -> None:
    monkeypatch.delenv("TLC_JAR", raising=False)
    res = verify_flow_tlc(_sample_flow())
    assert isinstance(res, Err)
    assert res.code == "tlc_jar_unavailable"


def test_verify_flow_tlc_with_stub_runner_kills_mutant() -> None:
    def _stub_runner(tla_path: Path, _cfg_path: Path, _workdir: Path) -> tuple[int, str]:
        text = tla_path.read_text(encoding="utf-8")
        if 'v_Checkout__Order\' = "broken"' in text or "Safety == FALSE" in text:
            return 12, "Error: Invariant Safety is violated."
        return (
            0,
            "4 states generated, 2 distinct states found.\n"
            "<Step_0_mark_paid line 10>: 1\n",
        )

    res = verify_flow_tlc(_sample_flow(), runner=_stub_runner)
    assert isinstance(res, Ok)
    verdict = res.value
    assert verdict.passed
    assert verdict.engine == "tlc"
    assert verdict.vacuity_mutant_killed is True
    assert verdict.states_explored == 2
    assert verdict.transitions_explored == 4
    assert verdict.action_coverage == {"Step_0_mark_paid": 1}


def test_verify_flow_tlc_reports_spec_violation() -> None:
    def _failing_runner(_tla: Path, _cfg: Path, _workdir: Path) -> tuple[int, str]:
        return 12, "Error: Invariant Safety is violated.\n2 states generated, 2 distinct states found."

    res = verify_flow_tlc(_sample_flow(), runner=_failing_runner)
    assert isinstance(res, Ok)
    assert not res.value.passed
    assert res.value.violated_invariant == "Safety"
    assert res.value.vacuity_mutant_killed is True


def test_compile_tla_spec_quotes_invariant_string_literals() -> None:
    flow = FlowSpec(
        flow_id="order-commit",
        title="Order commit flow",
        initial_states={"Checkout::Order": "pending"},
        terminal_states={"Checkout::Order": ("paid",)},
        invariants=("Checkout::Order != paid",),
    )
    tla_text, _, _ = compile_tla_spec(flow)
    assert '(v_Checkout__Order # "paid")' in tla_text


def test_verify_flow_tlc_fails_when_vacuity_mutant_survives() -> None:
    def _vacuous_runner(_tla: Path, _cfg: Path, _workdir: Path) -> tuple[int, str]:
        return 0, "2 states generated, 1 distinct states found."

    res = verify_flow_tlc(_sample_flow(), runner=_vacuous_runner)
    assert isinstance(res, Ok)
    assert not res.value.passed
    assert res.value.vacuity_mutant_killed is False
    assert res.value.violated_invariant == "vacuous_spec_mutant_survived"


def test_compile_tla_spec_multi_entity_invariant_unquoted_and_declared() -> None:
    flow = FlowSpec(
        flow_id="multi-entity-inv",
        title="Multi-entity invariant",
        initial_states={"Checkout::Order": "pending"},
        invariants=("Billing::Invoice != Checkout::Order",),
    )
    tla_text, _, _ = compile_tla_spec(flow)
    assert "v_Billing__Invoice" in tla_text
    assert "v_Checkout__Order" in tla_text
    assert "(v_Billing__Invoice # v_Checkout__Order)" in tla_text
    assert '"v_Checkout__Order"' not in tla_text


def test_verify_flow_tlc_nonexistent_jar_returns_unavailable(monkeypatch) -> None:
    monkeypatch.delenv("TLC_JAR", raising=False)
    res = verify_flow_tlc(_sample_flow(), tlc_jar_path=Path("/nonexistent/tla2tools.jar"))
    assert isinstance(res, Err)
    assert res.code == "tlc_jar_unavailable"


def test_verify_flow_tlc_syntax_crash_returns_execution_error_and_no_false_kill() -> None:
    def _crash_main(_tla: Path, _cfg: Path, _workdir: Path) -> tuple[int, str]:
        return 1, "Semantic errors:\n*** Errors: 1\n"

    res_main = verify_flow_tlc(_sample_flow(), runner=_crash_main)
    assert isinstance(res_main, Err)
    assert res_main.code == "tlc_execution_error"

    def _crash_mutant(tla_path: Path, _cfg: Path, _workdir: Path) -> tuple[int, str]:
        text = tla_path.read_text(encoding="utf-8")
        if 'v_Checkout__Order\' = "broken"' in text or "Safety == FALSE" in text:
            return 1, "Error: Could not find or load main class tlc2.TLC"
        return 0, "2 states generated, 1 distinct states found."

    res_mutant = verify_flow_tlc(_sample_flow(), runner=_crash_mutant)
    assert isinstance(res_mutant, Ok)
    assert res_mutant.value.vacuity_mutant_killed is False
    assert not res_mutant.value.passed
