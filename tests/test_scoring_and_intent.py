import pytest

from app.schemas.intent import Intent
from app.services.intent_classifier import classify_intent
from app.services.scoring import compute_recovery_score


def test_score_drops_with_prior_failures():
    assert compute_recovery_score("INSUFFICIENT_FUNDS", 0) > compute_recovery_score("INSUFFICIENT_FUNDS", 1)


def test_score_is_clamped():
    assert compute_recovery_score("TEMPORARY_FAILURE", 100) == 0
    assert compute_recovery_score("UNKNOWN_REASON", 0) == 50


@pytest.mark.parametrize("message,expected", [
    ("I can pay next Wednesday.", Intent.PAYMENT_DELAY),
    ("I'll add money and pay now.", Intent.READY_TO_PAY),
    ("My card expired.", Intent.UPDATE_PAYMENT_METHOD),
    ("Why did my payment fail?", Intent.PAYMENT_FAILURE_QUERY),
    ("I don't want to pay anymore.", Intent.DECLINED),
    ("Something strange happened.", Intent.UNKNOWN),
    ("", Intent.UNKNOWN),
])
def test_rule_based_classifier(message, expected):
    assert classify_intent(message).intent == expected
