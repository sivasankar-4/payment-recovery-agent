from app.schemas.action import Action
from app.schemas.intent import Intent
from app.schemas.policyresult import PolicyResult

MAX_RETRIES = 2
MIN_CONFIDENCE = 0.80
MIN_RECOVERY_SCORE = 80


def evaluate_policy(
    systemic: bool,
    retry_count: int,
    recovery_score: float,
    confidence: float,
    intent: Intent,
) -> PolicyResult:
    """Deterministic gate. Whatever proposed the intent, this decides the action.

    Always returns a PolicyResult: anything that matches no rule goes to REVIEW.
    """
    if systemic:
        return PolicyResult(
            action=Action.PAUSE_AND_ESCALATE,
            reason="Systemic payment failure detected.",
        )

    if retry_count >= MAX_RETRIES:
        return PolicyResult(action=Action.NO_ACTION, reason="Retry limit reached.")

    if confidence < MIN_CONFIDENCE:
        return PolicyResult(
            action=Action.REVIEW,
            reason="Intent confidence is below the minimum threshold.",
        )

    if intent == Intent.DECLINED:
        return PolicyResult(
            action=Action.NO_ACTION, reason="Customer declined to pay."
        )

    if intent == Intent.PAYMENT_FAILURE_QUERY:
        return PolicyResult(
            action=Action.SEND_FAILURE_EXPLANATION,
            reason="Customer asked why the payment failed.",
        )

    if intent == Intent.UPDATE_PAYMENT_METHOD:
        return PolicyResult(
            action=Action.UPDATE_PAYMENT_METHOD,
            reason="Customer wants to change the payment method.",
        )

    if intent in (Intent.READY_TO_PAY, Intent.PAYMENT_DELAY):
        if recovery_score < MIN_RECOVERY_SCORE:
            return PolicyResult(
                action=Action.NO_ACTION,
                reason="Recovery score is below the minimum threshold.",
            )
        if intent == Intent.READY_TO_PAY:
            return PolicyResult(
                action=Action.SEND_PAYMENT_LINK, reason="Customer is ready to pay."
            )
        return PolicyResult(
            action=Action.SCHEDULE_PAYMENT_REMINDER,
            reason="Customer wants to pay later.",
        )

    return PolicyResult(action=Action.REVIEW, reason="No policy rule matched.")
