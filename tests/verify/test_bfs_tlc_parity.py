"""BFS <-> Real TLC 2.19 behavioral parity, collision safety, and vacuity tests."""

from __future__ import annotations

from pathlib import Path

from ontology_toolkit.domain import Err, FlowSpec, FlowStep, Ok, ScopedEntityId
from ontology_toolkit.verify import (
    compile_tla_spec,
    discover_default_tlc_jar,
    verify_flow_bfs,
    verify_flow_tlc,
)
from ontology_toolkit.verify._ident_map import build_unique_ident_map

ORDER_ID = ScopedEntityId("checkout", "Order", "Checkout")
INVOICE_ID = ScopedEntityId("billing", "Invoice", "Billing")
JOB_ID = ScopedEntityId("workflow", "Job", "Workflow")
CHARGE_ID = ScopedEntityId("billing", "Charge", "Billing")


def _assert_parity(flow: FlowSpec, expected_passed: bool) -> None:
    jar_path = discover_default_tlc_jar()
    assert jar_path is not None and jar_path.is_file()
    bfs_res = verify_flow_bfs(flow)
    tlc_res = verify_flow_tlc(flow, tlc_jar_path=jar_path)
    assert isinstance(bfs_res, Ok)
    assert isinstance(tlc_res, Ok)
    assert bfs_res.value.passed is expected_passed
    assert tlc_res.value.passed is expected_passed


def test_parity_may_be_lost_await_signal_deadlock() -> None:
    flow = FlowSpec(
        flow_id="parity-lost-signal",
        title="Lost signal deadlock parity",
        initial_states={"Workflow::Job": "running"},
        terminal_states={"Workflow::Job": ("completed",)},
        steps=(
            FlowStep(step_id="emit", kind="emit_event", actor="w", event_name="done", delivery="may_be_lost"),
            FlowStep(
                step_id="wait",
                kind="await_signal",
                actor="orch",
                entity_id=JOB_ID,
                from_state="running",
                to_state="completed",
                event_name="done",
            ),
        ),
    )
    _assert_parity(flow, expected_passed=False)


def test_parity_missed_terminal_states() -> None:
    flow = FlowSpec(
        flow_id="parity-missed-terminal",
        title="Missed terminal states parity",
        initial_states={"Checkout::Order": "pending"},
        terminal_states={"Checkout::Order": ("confirmed",)},
        steps=(
            FlowStep(
                step_id="process",
                kind="set_state",
                actor="checkout",
                entity_id=ORDER_ID,
                from_state="pending",
                to_state="processing",
            ),
        ),
    )
    _assert_parity(flow, expected_passed=False)


def test_parity_non_idempotent_call_retry() -> None:
    flow = FlowSpec(
        flow_id="parity-non-idempotent-call",
        title="Non-idempotent call retry parity",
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
    _assert_parity(flow, expected_passed=False)


def test_parity_two_subscriber_pubsub_fanout() -> None:
    flow = FlowSpec(
        flow_id="parity-pubsub-fanout",
        title="Two-subscriber pub/sub fan-out",
        initial_states={"Checkout::Order": "pending", "Billing::Invoice": "unpaid"},
        terminal_states={"Checkout::Order": ("paid",), "Billing::Invoice": ("paid",)},
        invariants=("Checkout::Order != broken",),
        steps=(
            FlowStep(step_id="emit_paid", kind="emit_event", actor="psp", event_name="paid_ev"),
            FlowStep(
                step_id="mark_order",
                kind="handle_event",
                actor="checkout",
                entity_id=ORDER_ID,
                from_state="pending",
                to_state="paid",
                event_name="paid_ev",
            ),
            FlowStep(
                step_id="mark_invoice",
                kind="handle_event",
                actor="billing",
                entity_id=INVOICE_ID,
                from_state="unpaid",
                to_state="paid",
                event_name="paid_ev",
            ),
        ),
    )
    _assert_parity(flow, expected_passed=True)


def test_parity_guarded_handle_event_buffered_until_later_set_state() -> None:
    flow = FlowSpec(
        flow_id="parity-buffered-handle",
        title="Guarded handle_event buffered until later set_state",
        initial_states={"Checkout::Order": "pending", "Billing::Invoice": "unpaid"},
        terminal_states={"Checkout::Order": ("ready",), "Billing::Invoice": ("paid",)},
        invariants=("Billing::Invoice != paid",),
        steps=(
            FlowStep(step_id="emit_paid", kind="emit_event", actor="psp", event_name="paid_ev"),
            FlowStep(
                step_id="settle_when_paid",
                kind="handle_event",
                actor="billing",
                entity_id=INVOICE_ID,
                from_state="ready_to_pay",
                to_state="paid",
                event_name="paid_ev",
            ),
            FlowStep(
                step_id="prep_invoice",
                kind="set_state",
                actor="billing",
                entity_id=INVOICE_ID,
                from_state="unpaid",
                to_state="ready_to_pay",
            ),
            FlowStep(
                step_id="confirm_order",
                kind="set_state",
                actor="checkout",
                entity_id=ORDER_ID,
                from_state="pending",
                to_state="ready",
            ),
        ),
    )
    _assert_parity(flow, expected_passed=False)


def test_parity_one_shot_timer() -> None:
    flow = FlowSpec(
        flow_id="parity-oneshot-timer",
        title="One-shot timer parity",
        initial_states={"Checkout::Order": "pending"},
        terminal_states={"Checkout::Order": ("timed_out",)},
        invariants=("Checkout::Order != broken",),
        steps=(
            FlowStep(
                step_id="expire",
                kind="timer",
                actor="timer_svc",
                entity_id=ORDER_ID,
                from_state="pending",
                to_state="timed_out",
            ),
        ),
    )
    _assert_parity(flow, expected_passed=True)


def test_parity_hyphenated_and_single_quoted_states_and_true_false() -> None:
    flow = FlowSpec(
        flow_id="parity-hyphen-quote",
        title="Hyphenated and single-quoted states",
        initial_states={"Checkout::Order": "payment-pending", "Billing::Invoice": "TRUE"},
        terminal_states={"Checkout::Order": ("payment-done",), "Billing::Invoice": ("TRUE",)},
        invariants=(
            "Checkout::Order != 'failed'",
            "Billing::Invoice == TRUE",
        ),
        steps=(
            FlowStep(
                step_id="finish",
                kind="set_state",
                actor="checkout",
                entity_id=ORDER_ID,
                from_state="payment-pending",
                to_state="payment-done",
            ),
        ),
    )
    _assert_parity(flow, expected_passed=True)


def test_collision_free_ident_map_and_orphan_events() -> None:
    ent_map = build_unique_ident_map(["A::B-C", "A::B_C"], prefix="v")
    assert len(set(ent_map.values())) == 2
    ev_map = build_unique_ident_map(["order-paid", "order_paid"], prefix="ev_orphan")
    assert len(set(ev_map.values())) == 2

    flow = FlowSpec(
        flow_id="collision-flow",
        title="Collision safety",
        initial_states={"A::B-C": "init", "A::B_C": "init"},
        terminal_states={"A::B-C": ("done",), "A::B_C": ("done",)},
        steps=(
            FlowStep(step_id="e1", kind="emit_event", actor="a", event_name="order-paid", delivery="may_be_lost"),
            FlowStep(step_id="e2", kind="emit_event", actor="a", event_name="order_paid", delivery="may_be_lost"),
        ),
    )
    tla_text, _, _ = compile_tla_spec(flow)
    assert "v_A__B_C," in tla_text
    assert "v_A__B_C_2," in tla_text
    assert "ev_orphan_order_paid," in tla_text
    assert "ev_orphan_order_paid_2" in tla_text


def test_zero_states_explored_returns_err() -> None:
    flow = FlowSpec(
        flow_id="zero-states",
        title="Zero states",
        initial_states={"Checkout::Order": "pending"},
    )

    def _zero_runner(_tla: Path, _cfg: Path, _workdir: Path) -> tuple[int, str]:
        return 0, "0 states generated, 0 distinct states found."

    res = verify_flow_tlc(flow, runner=_zero_runner)
    assert isinstance(res, Err)
    assert res.code == "tlc_zero_states_explored"


def test_real_tlc_rejects_vacuous_implication_invariant() -> None:
    jar_path = discover_default_tlc_jar()
    assert jar_path is not None and jar_path.is_file()
    flow = FlowSpec(
        flow_id="vacuous-implication",
        title="Vacuous implication spec",
        initial_states={"Checkout::Order": "pending"},
        terminal_states={"Checkout::Order": ("paid",)},
        invariants=("Checkout::Order == nonexistent_state => Checkout::Order == exploded",),
        steps=(
            FlowStep(
                step_id="pay",
                kind="set_state",
                actor="checkout",
                entity_id=ORDER_ID,
                from_state="pending",
                to_state="paid",
            ),
        ),
    )
    res = verify_flow_tlc(flow, tlc_jar_path=jar_path)
    assert isinstance(res, Ok)
    assert res.value.passed is False
    assert res.value.vacuity_mutant_killed is False
    assert res.value.violated_invariant == "vacuous_spec_mutant_survived"
