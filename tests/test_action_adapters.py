import pytest

from app.schemas.action import Action
from app.schemas.policyresult import PolicyResult
from app.services.action_adapters import (
    ActionContext,
    LogAdapter,
    RazorpayAdapter,
    get_adapter,
)
from app.services.action_executor import execute_action, execute_action_outcome

CTX = ActionContext(
    event_id="evt_1",
    payment_id="pay_1",
    customer_name="Test User",
    customer_email="user@example.com",
    amount=499.0,
    failure_reason="INSUFFICIENT_FUNDS",
)


def _policy(action):
    return PolicyResult(action=action, reason="test")


def test_log_adapter_records_and_sends_nothing():
    adapter = LogAdapter()
    outcome = execute_action_outcome(
        _policy(Action.SEND_PAYMENT_LINK), context=CTX, adapter=adapter
    )
    assert outcome.status == "logged_not_sent"
    assert outcome.provider == "log"
    assert "nothing was sent" in outcome.detail
    assert adapter.records[0]["action"] == "SEND_PAYMENT_LINK"


def test_default_adapter_is_log(monkeypatch):
    monkeypatch.delenv("ACTION_ADAPTER", raising=False)
    assert isinstance(get_adapter(), LogAdapter)


def test_unknown_adapter_rejected():
    with pytest.raises(ValueError):
        get_adapter("carrier-pigeon")


def test_no_action_needs_no_adapter():
    outcome = execute_action_outcome(_policy(Action.NO_ACTION), context=CTX)
    assert outcome.status == "no_op"
    assert execute_action(_policy(Action.REVIEW), context=CTX) == (
        "Payment requires review."
    )


def test_razorpay_refuses_live_keys():
    with pytest.raises(ValueError):
        RazorpayAdapter(key_id="rzp_live_123", key_secret="secret")


def test_razorpay_requires_secret():
    with pytest.raises(ValueError):
        RazorpayAdapter(key_id="rzp_test_123", key_secret="")


class _FakeResponse:
    status_code = 200

    def json(self):
        return {"id": "plink_1", "short_url": "https://rzp.io/i/test123"}


def test_razorpay_creates_test_payment_link():
    calls = []

    def fake_post(url, payload, auth):
        calls.append((url, payload, auth))
        return _FakeResponse()

    adapter = RazorpayAdapter(
        key_id="rzp_test_123", key_secret="secret", http_post=fake_post
    )
    outcome = adapter.create_payment_link(CTX)
    assert outcome.status == "created"
    assert outcome.reference == "https://rzp.io/i/test123"
    url, payload, auth = calls[0]
    assert url.endswith("/payment_links")
    assert payload["amount"] == 49900  # rupees -> paise
    assert payload["notify"] == {"sms": False, "email": False}
    assert auth == ("rzp_test_123", "secret")


def test_razorpay_http_failure_is_error_outcome_not_exception():
    class BadResponse:
        status_code = 400

        def json(self):
            return {}

    adapter = RazorpayAdapter(
        key_id="rzp_test_123",
        key_secret="secret",
        http_post=lambda url, payload, auth: BadResponse(),
    )
    outcome = adapter.create_payment_link(CTX)
    assert outcome.status == "error"


def test_razorpay_unsupported_actions_are_honest():
    adapter = RazorpayAdapter(key_id="rzp_test_123", key_secret="secret")
    outcome = adapter.send_failure_explanation(CTX)
    assert outcome.status == "not_supported"
    assert "nothing was sent" in outcome.detail
