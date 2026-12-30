"""Real OpenJDK + TLC 2.19 integration tests for concurrent TLA+ verification."""

from __future__ import annotations

from ontology_toolkit.domain import FlowSpec, FlowStep, Ok, ScopedEntityId
from ontology_toolkit.verify import compile_tla_spec, discover_default_tlc_jar, verify_flow_tlc

ORDER_ID = ScopedEntityId("checkout", "Order", "Checkout")
INVOICE_ID = ScopedEntityId("billing", "Invoice", "Billing")


def _uncompensated_tidepay_flow() -> FlowSpec:
    return FlowSpec(
        flow_id="tidepay-uncompensated-race",
        title="Uncompensated Tidepay delayed webhook vs 10m timer race",
        initial_states={"Checkout::Order": "payment_pending", "Billing::Invoice": "unpaid"},
        terminal_states={
            "Checkout::Order": ("paid", "canceled"),
            "Billing::Invoice": ("paid", "void"),
        },
        invariants=("Checkout::Order == canceled => Billing::Invoice != paid",),
        steps=(
            FlowStep(
                step_id="emit_paid",
                kind="emit_event",
                actor="psp",
                event_name="payment_succeeded",
                delivery="at_least_once",
            ),
            FlowStep(
                step_id="settle_invoice",
                kind="handle_event",
                actor="billing_worker",
                entity_id=INVOICE_ID,
                from_state=None,
                to_state="paid",
                event_name="payment_succeeded",
            ),
            FlowStep(
                step_id="expire_order",
                kind="timer",
                actor="checkout_timer",
                entity_id=ORDER_ID,
                from_state="payment_pending",
                to_state="canceled",
            ),
        ),
    )


def _guarded_tidepay_flow() -> FlowSpec:
    return FlowSpec(
        flow_id="tidepay-compensated-guarded",
        title="Guarded Tidepay flow preventing late webhook after invoice void",
        initial_states={"Checkout::Order": "payment_pending", "Billing::Invoice": "unpaid"},
        terminal_states={
            "Checkout::Order": ("payment_pending", "canceled"),
            "Billing::Invoice": ("paid", "void"),
        },
        invariants=("Checkout::Order == canceled => Billing::Invoice != paid",),
        steps=(
            FlowStep(
                step_id="emit_paid",
                kind="emit_event",
                actor="psp",
                event_name="payment_succeeded",
                delivery="at_least_once",
            ),
            FlowStep(
                step_id="void_invoice",
                kind="set_state",
                actor="billing",
                entity_id=INVOICE_ID,
                from_state="unpaid",
                to_state="void",
            ),
            FlowStep(
                step_id="expire_order",
                kind="set_state",
                actor="checkout_timer",
                entity_id=ORDER_ID,
                from_state="payment_pending",
                to_state="canceled",
            ),
            FlowStep(
                step_id="settle_invoice",
                kind="handle_event",
                actor="billing_worker",
                entity_id=INVOICE_ID,
                from_state="unpaid",
                to_state="paid",
                event_name="payment_succeeded",
            ),
        ),
    )


def test_real_tlc_catches_uncompensated_tidepay_race_with_counterexample() -> None:
    jar_path = discover_default_tlc_jar()
    assert jar_path is not None and jar_path.is_file()

    res = verify_flow_tlc(_uncompensated_tidepay_flow(), tlc_jar_path=jar_path)
    assert isinstance(res, Ok)
    verdict = res.value
    assert verdict.passed is False
    assert verdict.engine == "tlc"
    assert verdict.violated_invariant == "Safety"
    assert verdict.states_explored > 1
    assert verdict.transitions_explored >= verdict.states_explored
    assert len(verdict.counterexample) >= 3
    final_snapshot = verdict.counterexample[-1].state_snapshot
    assert final_snapshot.get("Checkout::Order") == "canceled"
    assert final_snapshot.get("Billing::Invoice") == "paid"


def test_real_tlc_passes_guarded_tidepay_and_kills_behavioral_mutant(monkeypatch) -> None:
    monkeypatch.delenv("TLC_JAR", raising=False)
    flow = _guarded_tidepay_flow()
    tla_text, _, mutant_text = compile_tla_spec(flow)
    assert "Safety == FALSE" not in mutant_text
    assert 'v_Billing__Invoice = "unpaid"' in tla_text
    assert '~(v_Checkout__Order = "canceled")' in mutant_text

    res = verify_flow_tlc(flow, auto_discover_jar=True)
    assert isinstance(res, Ok)
    verdict = res.value
    assert verdict.passed is True
    assert verdict.engine == "tlc"
    assert verdict.states_explored > 1
    assert verdict.vacuity_mutant_killed is True
    assert verdict.violated_invariant is None
    assert verdict.counterexample == ()


def test_real_tlc_handles_may_be_lost_and_call_timeouts() -> None:
    jar_path = discover_default_tlc_jar()
    assert jar_path is not None and jar_path.is_file()

    flow = FlowSpec(
        flow_id="timeout-and-loss-flow",
        title="Call timeout retry and may_be_lost event",
        initial_states={"Checkout::Order": "pending", "Billing::Invoice": "unpaid"},
        invariants=("Checkout::Order != broken",),
        steps=(
            FlowStep(
                step_id="charge",
                kind="call",
                actor="billing",
                entity_id=INVOICE_ID,
                from_state=None,
                to_state="paid",
                can_timeout=True,
                max_retries=1,
            ),
            FlowStep(
                step_id="emit_receipt",
                kind="emit_event",
                actor="billing",
                event_name="receipt_sent",
                delivery="may_be_lost",
            ),
        ),
    )
    res = verify_flow_tlc(flow, tlc_jar_path=jar_path)
    assert isinstance(res, Ok)
    assert res.value.passed is True
    assert res.value.states_explored > 1
    assert res.value.vacuity_mutant_killed is True
    assert len(res.value.action_coverage) > 0


def test_real_tlc_multi_entity_invariant_coverage_and_suffixed_actor_attribution() -> None:
    jar_path = discover_default_tlc_jar()
    assert jar_path is not None and jar_path.is_file()

    flow = FlowSpec(
        flow_id="multi-entity-suffixed-actors",
        title="Multi-entity invariant with suffixed action actor attribution",
        initial_states={"Checkout::Order": "paid", "Billing::Invoice": "unpaid"},
        invariants=("Billing::Invoice != Checkout::Order",),
        steps=(
            FlowStep(
                step_id="charge",
                kind="call",
                actor="billing_gateway",
                entity_id=INVOICE_ID,
                from_state="unpaid",
                to_state="paid",
                can_timeout=True,
                max_retries=1,
            ),
            FlowStep(
                step_id="emit_paid",
                kind="emit_event",
                actor="psp_webhook",
                event_name="payment_succeeded",
                delivery="at_least_once",
            ),
            FlowStep(
                step_id="settle",
                kind="handle_event",
                actor="billing_worker",
                event_name="payment_succeeded",
            ),
            FlowStep(
                step_id="finalize",
                kind="set_state",
                actor="checkout_service",
                entity_id=ORDER_ID,
                from_state="paid",
                to_state="fulfilled",
            ),
        ),
    )
    res = verify_flow_tlc(flow, tlc_jar_path=jar_path)
    assert isinstance(res, Ok)
    verdict = res.value
    assert verdict.passed is False
    assert verdict.violated_invariant == "Safety"
    assert len(verdict.action_coverage) > 0
    step_actors = {step.action: step.actor for step in verdict.counterexample}
    assert any(
        action.startswith("Step_0_charge_") and actor == "billing_gateway"
        for action, actor in step_actors.items()
    )
