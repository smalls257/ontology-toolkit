"""Tests for explicit-state BFS flow verifier and invariant evaluator."""

from __future__ import annotations

from ontology_toolkit.domain import Err, FlowSpec, FlowStep, Ok, ScopedEntityId
from ontology_toolkit.verify import verify_flow_bfs

ORDER_ID = ScopedEntityId("checkout", "Order", "Checkout")
INVOICE_ID = ScopedEntityId("billing", "Invoice", "Billing")
JOB_ID = ScopedEntityId("workflow", "Job", "Workflow")
CHARGE_ID = ScopedEntityId("billing", "Charge", "Billing")


def test_late_at_least_once_webhook_violates_invariant_after_timer() -> None:
    flow = FlowSpec(
        flow_id="checkout-payment-race",
        title="Checkout vs late payment webhook",
        initial_states={"Checkout::Order": "pending", "Billing::Invoice": "unpaid"},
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
                from_state="pending",
                to_state="canceled",
            ),
        ),
    )
    res = verify_flow_bfs(flow)
    assert isinstance(res, Ok)
    verdict = res.value
    assert not verdict.passed
    assert verdict.engine == "bfs"
    assert verdict.violated_invariant == "Checkout::Order == canceled => Billing::Invoice != paid"
    assert len(verdict.counterexample) >= 2
    assert verdict.action_coverage


def test_safe_set_state_flow_passes_with_all_invariant_forms() -> None:
    flow = FlowSpec(
        flow_id="safe-checkout",
        title="Safe sequential checkout",
        initial_states={"Checkout::Order": "pending", "Billing::Invoice": "unpaid"},
        terminal_states={"Checkout::Order": ("paid",), "Billing::Invoice": ("paid",)},
        invariants=(
            "Checkout::Order == paid => Billing::Invoice == paid",
            "!(Checkout::Order == canceled && Billing::Invoice == paid)",
        ),
        steps=(
            FlowStep(
                step_id="pay_invoice",
                kind="set_state",
                actor="billing",
                entity_id=INVOICE_ID,
                from_state="unpaid",
                to_state="paid",
            ),
            FlowStep(
                step_id="confirm_order",
                kind="set_state",
                actor="checkout",
                entity_id=ORDER_ID,
                from_state="pending",
                to_state="paid",
            ),
        ),
    )
    res = verify_flow_bfs(flow)
    assert isinstance(res, Ok)
    assert res.value.passed
    assert res.value.states_explored == 3
    assert res.value.action_coverage == {"confirm_order": 1, "pay_invoice": 1}


def test_may_be_lost_await_signal_without_timer_catches_deadlock() -> None:
    flow = FlowSpec(
        flow_id="lost-signal-deadlock",
        title="Await signal with dropped event and no timer",
        initial_states={"Workflow::Job": "running"},
        terminal_states={"Workflow::Job": ("completed", "timed_out")},
        steps=(
            FlowStep(
                step_id="emit_done",
                kind="emit_event",
                actor="worker",
                event_name="job_done",
                delivery="may_be_lost",
            ),
            FlowStep(
                step_id="wait_done",
                kind="await_signal",
                actor="orchestrator",
                entity_id=JOB_ID,
                from_state="running",
                to_state="completed",
                event_name="job_done",
            ),
        ),
    )
    res = verify_flow_bfs(flow)
    assert isinstance(res, Ok)
    assert not res.value.passed
    assert res.value.violated_invariant == "quiescent_termination_AG_EF"
    assert res.value.counterexample


def test_may_be_lost_await_signal_with_timer_escape_passes() -> None:
    flow = FlowSpec(
        flow_id="signal-with-timer",
        title="Await signal with timer escape",
        initial_states={"Workflow::Job": "running"},
        terminal_states={"Workflow::Job": ("completed", "timed_out")},
        steps=(
            FlowStep(
                step_id="emit_done",
                kind="emit_event",
                actor="worker",
                event_name="job_done",
                delivery="may_be_lost",
            ),
            FlowStep(
                step_id="wait_done",
                kind="await_signal",
                actor="orchestrator",
                entity_id=JOB_ID,
                from_state="running",
                to_state="completed",
                event_name="job_done",
            ),
            FlowStep(
                step_id="timeout_job",
                kind="timer",
                actor="timer_service",
                entity_id=JOB_ID,
                from_state="running",
                to_state="timed_out",
            ),
            FlowStep(
                step_id="drain_late_done",
                kind="handle_event",
                actor="orchestrator",
                entity_id=JOB_ID,
                from_state="timed_out",
                to_state="timed_out",
                event_name="job_done",
            ),
        ),
    )
    res = verify_flow_bfs(flow)
    assert isinstance(res, Ok)
    assert res.value.passed


def test_non_idempotent_call_retry_after_timeout_catches_duplicate_effect() -> None:
    flow = FlowSpec(
        flow_id="non-idempotent-charge",
        title="Retry non-idempotent charge after timeout",
        initial_states={"Billing::Charge": "pending"},
        terminal_states={"Billing::Charge": ("charged", "pending")},
        steps=(
            FlowStep(
                step_id="charge_card",
                kind="call",
                actor="billing",
                target="psp",
                entity_id=CHARGE_ID,
                to_state="charged",
                idempotent=False,
                can_timeout=True,
                max_retries=1,
            ),
        ),
    )
    res = verify_flow_bfs(flow)
    assert isinstance(res, Ok)
    assert not res.value.passed
    assert res.value.violated_invariant == "no_duplicate_effect(charge_card)"


def test_idempotent_call_retry_after_timeout_passes() -> None:
    flow = FlowSpec(
        flow_id="idempotent-charge",
        title="Retry idempotent charge after timeout",
        initial_states={"Billing::Charge": "pending"},
        terminal_states={"Billing::Charge": ("charged", "pending")},
        steps=(
            FlowStep(
                step_id="charge_card",
                kind="call",
                actor="billing",
                target="psp",
                entity_id=CHARGE_ID,
                to_state="charged",
                idempotent=True,
                can_timeout=True,
                max_retries=1,
            ),
        ),
    )
    res = verify_flow_bfs(flow)
    assert isinstance(res, Ok)
    assert res.value.passed


def test_state_budget_exceeded_returns_err() -> None:
    flow = FlowSpec(
        flow_id="budget-overflow",
        title="Exceeds tiny state budget",
        initial_states={"Checkout::Order": "s0"},
        terminal_states={"Checkout::Order": ("s2",)},
        steps=(
            FlowStep(step_id="s1", kind="set_state", actor="a", entity_id=ORDER_ID, to_state="s1"),
            FlowStep(step_id="s2", kind="set_state", actor="a", entity_id=ORDER_ID, to_state="s2"),
        ),
    )
    res = verify_flow_bfs(flow, max_states=1)
    assert isinstance(res, Err)
    assert res.code == "state_budget_exceeded"


def test_compound_negated_invariants_evaluate_precedence_correctly() -> None:
    flow = FlowSpec(
        flow_id="compound-negation",
        title="Compound negated invariants",
        initial_states={"Checkout::Order": "pending", "Billing::Invoice": "unpaid"},
        terminal_states={"Checkout::Order": ("paid",), "Billing::Invoice": ("paid",)},
        invariants=(
            "!(Checkout::Order == canceled) && !(Billing::Invoice == void)",
            "!(Checkout::Order == canceled) || Billing::Invoice != paid",
        ),
        steps=(
            FlowStep(
                step_id="pay_invoice",
                kind="set_state",
                actor="billing",
                entity_id=INVOICE_ID,
                from_state="unpaid",
                to_state="paid",
            ),
            FlowStep(
                step_id="confirm_order",
                kind="set_state",
                actor="checkout",
                entity_id=ORDER_ID,
                from_state="pending",
                to_state="paid",
            ),
        ),
    )
    res = verify_flow_bfs(flow)
    assert isinstance(res, Ok)
    assert res.value.passed


def test_malformed_invariant_returns_err() -> None:
    flow = FlowSpec(
        flow_id="bad-invariant",
        title="Malformed invariant",
        initial_states={"Checkout::Order": "pending"},
        invariants=("Checkout::Order",),
    )
    res = verify_flow_bfs(flow)
    assert isinstance(res, Err)
    assert res.code == "invalid_invariant"


def test_dangling_in_flight_event_fails_quiescence() -> None:
    flow = FlowSpec(
        flow_id="dangling-event",
        title="Dangling undelivered event",
        initial_states={"Checkout::Order": "paid"},
        terminal_states={"Checkout::Order": ("paid",)},
        steps=(
            FlowStep(
                step_id="emit_orphan",
                kind="emit_event",
                actor="checkout",
                event_name="orphan_event",
                delivery="exactly_once",
            ),
        ),
    )
    res = verify_flow_bfs(flow)
    assert isinstance(res, Ok)
    assert not res.value.passed
    assert res.value.violated_invariant == "quiescent_termination_AG_EF"
