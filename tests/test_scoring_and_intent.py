import pytest

from app.schemas.intent import Intent
from app.services.intent_classifier import classify_intent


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
