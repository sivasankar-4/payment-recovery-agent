import itertools

import pytest

from app.schemas.action import Action
from app.schemas.intent import Intent
from app.services.policy import evaluate_policy


def run(**overrides):
    args = dict(systemic=False, retry_count=0, recovery_score=95,
                confidence=0.95, intent=Intent.READY_TO_PAY)
    args.update(overrides)
    return evaluate_policy(**args)


def test_systemic_failure_escalates_even_if_customer_is_ready():
    assert run(systemic=True).action == Action.PAUSE_AND_ESCALATE


def test_retry_limit_stops_action():
    assert run(retry_count=2).action == Action.NO_ACTION


def test_low_confidence_goes_to_review():
    assert run(confidence=0.55).action == Action.REVIEW


def test_low_recovery_score_blocks_payment_link():
    assert run(recovery_score=40).action == Action.NO_ACTION


@pytest.mark.parametrize("intent,expected", [
    (Intent.READY_TO_PAY, Action.SEND_PAYMENT_LINK),
    (Intent.PAYMENT_DELAY, Action.SCHEDULE_PAYMENT_REMINDER),
    (Intent.UPDATE_PAYMENT_METHOD, Action.UPDATE_PAYMENT_METHOD),
    (Intent.PAYMENT_FAILURE_QUERY, Action.SEND_FAILURE_EXPLANATION),
    (Intent.DECLINED, Action.NO_ACTION),
])
def test_intent_maps_to_action(intent, expected):
    assert run(intent=intent).action == expected


def test_expired_card_can_still_be_handled_with_low_score():
    # The old policy returned None here and crashed downstream.
    assert run(intent=Intent.UPDATE_PAYMENT_METHOD, recovery_score=60).action == Action.UPDATE_PAYMENT_METHOD


def test_policy_never_returns_none_for_any_input_combination():
    for systemic, retries, score, conf, intent in itertools.product(
        (True, False), (0, 1, 2, 5), (0, 50, 80, 100), (0.1, 0.8, 0.99), list(Intent)
    ):
        result = evaluate_policy(systemic, retries, score, conf, intent)
        assert result is not None and result.action is not None
