from app.config import MAX_CONTACTS, MAX_SILENT_RETRIES, MIN_CONFIDENCE
from app.schemas.action import Action
from app.schemas.intent import Intent
from app.schemas.policyresult import PolicyResult


def evaluate_policy(
    systemic: bool,
    contact_count: int,
    silent_retry_count: int,
    failure_reason: str,
    has_message: bool,
    confidence: float,
    intent: Intent,
    max_contacts: int = MAX_CONTACTS,
    max_silent_retries: int = MAX_SILENT_RETRIES,
    min_confidence: float = MIN_CONFIDENCE,
) -> PolicyResult:
    """Deterministic gate. Decides the recovery action based on policy rules."""
    if systemic:
        return PolicyResult(
            action=Action.PAUSE_AND_ESCALATE,
            reason="Systemic failure detected; pause and escalate.",
        )

    if (
        not has_message
        and failure_reason == "TEMPORARY_FAILURE"
        and silent_retry_count < max_silent_retries
    ):
        return PolicyResult(
            action=Action.RETRY_PAYMENT,
            reason="Temporary failure without message; silent retry scheduled.",
        )

    if contact_count >= max_contacts:
        return PolicyResult(
            action=Action.NO_ACTION,
            reason="Contact limit reached.",
        )

    if confidence < min_confidence:
        return PolicyResult(
            action=Action.REVIEW,
            reason="Confidence below threshold; human review required.",
        )

    if intent == Intent.DECLINED:
        return PolicyResult(
            action=Action.NO_ACTION,
            reason="Customer declined payment.",
        )

    if failure_reason == "CARD_EXPIRED":
        if intent in (
            Intent.READY_TO_PAY,
            Intent.PAYMENT_DELAY,
            Intent.UPDATE_PAYMENT_METHOD,
        ):
            return PolicyResult(
                action=Action.UPDATE_PAYMENT_METHOD,
                reason="Card expired; update payment method required.",
            )
        if intent == Intent.PAYMENT_FAILURE_QUERY:
            return PolicyResult(
                action=Action.SEND_FAILURE_EXPLANATION,
                reason="Customer asked why the payment failed.",
            )
        if intent == Intent.UNKNOWN:
            return PolicyResult(
                action=Action.REVIEW,
                reason="Unknown intent; human review required.",
            )
        return PolicyResult(
            action=Action.REVIEW,
            reason="No policy rule matched for card expired.",
        )

    if failure_reason in ("INSUFFICIENT_FUNDS", "TEMPORARY_FAILURE"):
        if intent == Intent.READY_TO_PAY:
            return PolicyResult(
                action=Action.SEND_PAYMENT_LINK,
                reason="Customer is ready to pay.",
            )
        if intent == Intent.PAYMENT_DELAY:
            return PolicyResult(
                action=Action.SCHEDULE_PAYMENT_REMINDER,
                reason="Customer requested payment delay.",
            )
        if intent == Intent.UPDATE_PAYMENT_METHOD:
            return PolicyResult(
                action=Action.UPDATE_PAYMENT_METHOD,
                reason="Customer requested updating payment method.",
            )
        if intent == Intent.PAYMENT_FAILURE_QUERY:
            return PolicyResult(
                action=Action.SEND_FAILURE_EXPLANATION,
                reason="Customer asked why the payment failed.",
            )
        if intent == Intent.UNKNOWN:
            return PolicyResult(
                action=Action.REVIEW,
                reason="Unknown intent; human review required.",
            )
        return PolicyResult(
            action=Action.REVIEW,
            reason="No policy rule matched.",
        )

    return PolicyResult(
        action=Action.REVIEW,
        reason=f"Unhandled failure reason: {failure_reason}",
    )
