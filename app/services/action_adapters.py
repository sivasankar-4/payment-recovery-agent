"""Action adapter boundary.

The policy layer decides *what* should happen; an adapter is responsible for
*doing* it. The default adapter only logs: it never sends anything and its
outcome says so explicitly. The Razorpay adapter can create a payment link,
but only with test-mode keys (``rzp_test_...``) supplied via environment
variables; live keys are refused so this project can never move real money
by accident.
"""
import logging
import os
from dataclasses import dataclass, field

logger = logging.getLogger(__name__)


@dataclass
class ActionContext:
    event_id: str = ""
    payment_id: str = ""
    customer_name: str = ""
    customer_email: str = ""
    amount: float = 0.0
    failure_reason: str = ""


@dataclass
class ActionOutcome:
    status: str  # e.g. "logged_not_sent", "created", "not_supported", "error"
    detail: str
    provider: str
    reference: str = ""

    def as_dict(self) -> dict:
        return {
            "status": self.status,
            "detail": self.detail,
            "provider": self.provider,
            "reference": self.reference,
        }


class LogAdapter:
    """Default adapter: records the intended action, sends nothing."""

    provider = "log"

    def __init__(self):
        self.records: list[dict] = []

    def _record(self, action: str, context: ActionContext) -> ActionOutcome:
        reference = f"log:{context.event_id or 'unknown'}:{action}"
        self.records.append(
            {"action": action, "reference": reference, "context": context}
        )
        logger.info("action %s for payment %s (log adapter, not sent)",
                    action, context.payment_id)
        return ActionOutcome(
            status="logged_not_sent",
            detail=f"{action} recorded by log adapter; nothing was sent.",
            provider=self.provider,
            reference=reference,
        )

    def create_payment_link(self, context: ActionContext) -> ActionOutcome:
        return self._record("SEND_PAYMENT_LINK", context)

    def send_payment_reminder(self, context: ActionContext) -> ActionOutcome:
        return self._record("SEND_PAYMENT_REMINDER", context)

    def schedule_payment_reminder(self, context: ActionContext) -> ActionOutcome:
        return self._record("SCHEDULE_PAYMENT_REMINDER", context)

    def request_payment_method_update(self, context: ActionContext) -> ActionOutcome:
        return self._record("UPDATE_PAYMENT_METHOD", context)

    def send_failure_explanation(self, context: ActionContext) -> ActionOutcome:
        return self._record("SEND_FAILURE_EXPLANATION", context)

    def retry_payment(self, context: ActionContext) -> ActionOutcome:
        return self._record("RETRY_PAYMENT", context)


class RazorpayAdapter:
    """Razorpay payment-link creation, test mode only.

    Other actions are not implemented by Razorpay's payment-link API, so
    they return an explicit ``not_supported`` outcome instead of pretending
    to have sent something.
    """

    provider = "razorpay_test"
    BASE_URL = "https://api.razorpay.com/v1"

    def __init__(self, key_id: str | None = None, key_secret: str | None = None,
                 http_post=None):
        self.key_id = key_id if key_id is not None else os.getenv("RAZORPAY_KEY_ID", "")
        self.key_secret = (
            key_secret if key_secret is not None else os.getenv("RAZORPAY_KEY_SECRET", "")
        )
        if not self.key_id.startswith("rzp_test_"):
            raise ValueError(
                "Razorpay adapter requires a test-mode key id (rzp_test_...); "
                "live keys are refused."
            )
        if not self.key_secret:
            raise ValueError("RAZORPAY_KEY_SECRET is not set.")
        self._http_post = http_post  # injectable for tests

    def _post(self, url: str, payload: dict):
        if self._http_post is not None:
            return self._http_post(url, payload, auth=(self.key_id, self.key_secret))
        import requests

        return requests.post(
            url, json=payload, auth=(self.key_id, self.key_secret), timeout=15
        )

    def create_payment_link(self, context: ActionContext) -> ActionOutcome:
        payload = {
            "amount": int(round(context.amount * 100)),  # paise
            "currency": "INR",
            "description": f"Payment recovery for {context.payment_id}",
            "customer": {
                "name": context.customer_name,
                "email": context.customer_email,
            },
            "notify": {"sms": False, "email": False},
            "reference_id": context.event_id or context.payment_id,
        }
        try:
            response = self._post(f"{self.BASE_URL}/payment_links", payload)
        except Exception as exc:  # network failure must not crash the webhook
            return ActionOutcome(
                status="error",
                detail=f"Razorpay payment-link request failed: {exc}",
                provider=self.provider,
            )
        if getattr(response, "status_code", 0) not in (200, 201):
            return ActionOutcome(
                status="error",
                detail=(
                    "Razorpay payment-link creation failed with "
                    f"HTTP {getattr(response, 'status_code', '?')}."
                ),
                provider=self.provider,
            )
        data = response.json()
        return ActionOutcome(
            status="created",
            detail="Razorpay test-mode payment link created (not sent to customer).",
            provider=self.provider,
            reference=data.get("short_url") or data.get("id", ""),
        )

    def _not_supported(self, action: str) -> ActionOutcome:
        return ActionOutcome(
            status="not_supported",
            detail=f"{action} is not implemented by the Razorpay adapter; nothing was sent.",
            provider=self.provider,
        )

    def send_payment_reminder(self, context: ActionContext) -> ActionOutcome:
        return self._not_supported("SEND_PAYMENT_REMINDER")

    def schedule_payment_reminder(self, context: ActionContext) -> ActionOutcome:
        return self._not_supported("SCHEDULE_PAYMENT_REMINDER")

    def request_payment_method_update(self, context: ActionContext) -> ActionOutcome:
        return self._not_supported("UPDATE_PAYMENT_METHOD")

    def send_failure_explanation(self, context: ActionContext) -> ActionOutcome:
        return self._not_supported("SEND_FAILURE_EXPLANATION")

    def retry_payment(self, context: ActionContext) -> ActionOutcome:
        return self._not_supported("RETRY_PAYMENT")


def get_adapter(name: str | None = None):
    """Return the adapter named by ACTION_ADAPTER (default: log)."""
    chosen = (name or os.getenv("ACTION_ADAPTER", "log")).strip().lower()
    if chosen == "log":
        return LogAdapter()
    if chosen == "razorpay":
        return RazorpayAdapter()
    raise ValueError(f"Unknown ACTION_ADAPTER: {chosen!r} (expected 'log' or 'razorpay')")
