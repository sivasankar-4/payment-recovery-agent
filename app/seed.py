"""Seed fake demo events at startup when DEMO_SEED=true and DB is empty.

Only invented sample data (example.com addresses). Never real customers.
Seeding goes through the normal pipeline so audit logs are real decisions
made by the rules classifier + policy layer, with the log adapter.
"""
from app.database import get_payment_events
from app.models.payment_event import PaymentEvent
from app.services.webhook import handle_payment_event


def _customer(name):
    return {"name": name, "email": f"{name.lower()}@example.com"}


DEMO_EVENTS = [
    {"event_id": "evt_demo_001", "payment_id": "pay_demo_001", "status": "failed",
     "failure_reason": "INSUFFICIENT_FUNDS", "amount": 2000,
     "customer": _customer("Asha"),
     "customer_message": "I will add money and pay now."},
    {"event_id": "evt_demo_002", "payment_id": "pay_demo_002", "status": "success",
     "failure_reason": "NONE", "amount": 1500, "customer": _customer("Priya")},
    {"event_id": "evt_demo_003", "payment_id": "pay_demo_003", "status": "failed",
     "failure_reason": "CARD_EXPIRED", "amount": 2500,
     "customer": _customer("Kiran"),
     "customer_message": "My card expired."},
    {"event_id": "evt_demo_004", "payment_id": "pay_demo_004", "status": "failed",
     "failure_reason": "INSUFFICIENT_FUNDS", "amount": 1800,
     "customer": _customer("Meera"),
     "customer_message": "I can pay next Monday."},
    {"event_id": "evt_demo_005", "payment_id": "pay_demo_005", "status": "failed",
     "failure_reason": "TEMPORARY_FAILURE", "amount": 999,
     "customer": _customer("Ravi")},
    {"event_id": "evt_demo_006", "payment_id": "pay_demo_006", "status": "failed",
     "failure_reason": "INSUFFICIENT_FUNDS", "amount": 3200,
     "customer": _customer("Divya"),
     "customer_message": "I do not want this anymore, cancel it."},
]


def seed_demo_data() -> int:
    """Insert demo events only into an empty database. Returns count seeded."""
    if get_payment_events():
        return 0
    for raw in DEMO_EVENTS:
        handle_payment_event(PaymentEvent.model_validate(raw))
    return len(DEMO_EVENTS)
