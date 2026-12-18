from app.config import CONTACT_WINDOW_DAYS
from app.database import (
    count_recent_contacts,
    count_recent_silent_retries,
    save_payment_event,
)
from app.models.payment_event import PaymentEvent
from app.services.recovery import recover_payment
from app.services.systemic_detector import detect_systemic_failure


def handle_payment_event(event: PaymentEvent) -> dict:
    # Atomic idempotency: INSERT OR IGNORE tells us if this event_id was new.
    if not save_payment_event(event):
        return {"status": "already_processed", "event_id": event.event_id}

    # Only failed payments need recovery; successes are recorded and left alone.
    if event.status != "failed":
        return {"status": "recorded", "event_id": event.event_id}

    systemic = detect_systemic_failure()
    contact_count = count_recent_contacts(event.customer.email, CONTACT_WINDOW_DAYS)
    silent_retry_count = count_recent_silent_retries(
        event.customer.email, CONTACT_WINDOW_DAYS
    )

    outcome = recover_payment(
        message=event.customer_message,
        systemic=systemic,
        contact_count=contact_count,
        silent_retry_count=silent_retry_count,
        failure_reason=event.failure_reason,
        event_id=event.event_id,
        payment_id=event.payment_id,
        customer_name=event.customer.name,
        customer_email=event.customer.email,
        amount=event.amount,
    )

    return {"status": "processed", "event_id": event.event_id, **outcome}
