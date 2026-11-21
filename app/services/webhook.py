from app.database import count_prior_failures, save_payment_event
from app.models.payment_event import PaymentEvent
from app.services.recovery import recover_payment
from app.services.scoring import compute_recovery_score
from app.services.systemic_detector import detect_systemic_failure


def handle_payment_event(event: PaymentEvent) -> dict:
    # Atomic idempotency: INSERT OR IGNORE tells us if this event_id was new.
    if not save_payment_event(event):
        return {"status": "already_processed", "event_id": event.event_id}

    # Only failed payments need recovery; successes are recorded and left alone.
    if event.status != "failed":
        return {"status": "recorded", "event_id": event.event_id}

    systemic = detect_systemic_failure()
    retry_count = count_prior_failures(event.customer.email, event.event_id)
    recovery_score = compute_recovery_score(event.failure_reason, retry_count)

    outcome = recover_payment(
        message=event.customer_message,
        systemic=systemic,
        retry_count=retry_count,
        recovery_score=recovery_score,
        event_id=event.event_id,
        payment_id=event.payment_id,
    )

    return {"status": "processed", "event_id": event.event_id, **outcome}
