import itertools
import pytest

from app.schemas.action import Action
from app.schemas.intent import Intent
from app.services.policy import evaluate_policy


def run(**overrides):
    args = dict(
        systemic=False,
        contact_count=0,
        silent_retry_count=0,
        failure_reason="INSUFFICIENT_FUNDS",
        has_message=True,
        confidence=0.95,
        intent=Intent.READY_TO_PAY,
    )
    args.update(overrides)
    return evaluate_policy(**args)


def test_systemic_beats_all():
    assert run(
        systemic=True,
        contact_count=5,
        silent_retry_count=0,
        failure_reason="TEMPORARY_FAILURE",
        has_message=False,
        intent=Intent.DECLINED,
    ).action == Action.PAUSE_AND_ESCALATE


def test_silent_retry_on_temporary_failure_without_message():
    res = run(
        has_message=False,
        failure_reason="TEMPORARY_FAILURE",
        silent_retry_count=0,
    )
    assert res.action == Action.RETRY_PAYMENT


def test_silent_retry_limit_reached_falls_through():
    # If silent retries reached max, falls through:
    # has_message is False, confidence defaults to < min_confidence (e.g. 0.0), so it goes to REVIEW
    res = run(
        has_message=False,
        failure_reason="TEMPORARY_FAILURE",
        silent_retry_count=2,
        confidence=0.0,
    )
    assert res.action == Action.REVIEW


def test_contact_limit_reached():
    res = run(contact_count=2)
    assert res.action == Action.NO_ACTION
    assert res.reason == "Contact limit reached."


def test_declined_beats_pending_contact():
    # When contact count is under limit, customer declined leads to NO_ACTION (not contacting customer)
    res = run(contact_count=0, intent=Intent.DECLINED)
    assert res.action == Action.NO_ACTION
    assert "declined" in res.reason.lower()


def test_low_confidence_goes_to_review():
    assert run(confidence=0.79).action == Action.REVIEW


@pytest.mark.parametrize(
    "intent,expected_action",
    [
        (Intent.READY_TO_PAY, Action.UPDATE_PAYMENT_METHOD),
        (Intent.PAYMENT_DELAY, Action.UPDATE_PAYMENT_METHOD),
        (Intent.UPDATE_PAYMENT_METHOD, Action.UPDATE_PAYMENT_METHOD),
        (Intent.PAYMENT_FAILURE_QUERY, Action.SEND_FAILURE_EXPLANATION),
        (Intent.UNKNOWN, Action.REVIEW),
    ],
)
def test_card_expired_matrix(intent, expected_action):
    res = run(failure_reason="CARD_EXPIRED", intent=intent)
    assert res.action == expected_action


@pytest.mark.parametrize(
    "failure_reason",
    ["INSUFFICIENT_FUNDS", "TEMPORARY_FAILURE"],
)
@pytest.mark.parametrize(
    "intent,expected_action",
    [
        (Intent.READY_TO_PAY, Action.SEND_PAYMENT_LINK),
        (Intent.PAYMENT_DELAY, Action.SCHEDULE_PAYMENT_REMINDER),
        (Intent.UPDATE_PAYMENT_METHOD, Action.UPDATE_PAYMENT_METHOD),
        (Intent.PAYMENT_FAILURE_QUERY, Action.SEND_FAILURE_EXPLANATION),
        (Intent.UNKNOWN, Action.REVIEW),
    ],
)
def test_insufficient_funds_and_temporary_failure_matrix(failure_reason, intent, expected_action):
    res = run(failure_reason=failure_reason, intent=intent)
    assert res.action == expected_action


def test_unknown_failure_reason_goes_to_review():
    res = run(failure_reason="FRAUD_SUSPECTED")
    assert res.action == Action.REVIEW


def test_policy_never_returns_none_for_any_input_combination():
    for (
        systemic,
        contacts,
        silent_retries,
        reason,
        has_msg,
        conf,
        intent,
    ) in itertools.product(
        (True, False),
        (0, 1, 2, 5),
        (0, 1, 2, 3),
        ("CARD_EXPIRED", "INSUFFICIENT_FUNDS", "TEMPORARY_FAILURE", "OTHER"),
        (True, False),
        (0.0, 0.5, 0.8, 0.95),
        list(Intent),
    ):
        result = evaluate_policy(
            systemic=systemic,
            contact_count=contacts,
            silent_retry_count=silent_retries,
            failure_reason=reason,
            has_message=has_msg,
            confidence=conf,
            intent=intent,
        )
        assert result is not None
        assert result.action is not None
        assert isinstance(result.reason, str) and len(result.reason) > 0
