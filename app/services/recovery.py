from app.database import save_audit_log
from app.schemas.intent import Intent
from app.schemas.intentresult import IntentResult
from app.services.action_executor import execute_action
from app.services.classifier import classify_intent
from app.services.policy import evaluate_policy


def recover_payment(
    message: str | None,
    systemic: bool,
    contact_count: int,
    silent_retry_count: int,
    failure_reason: str,
    event_id: str,
    payment_id: str,
) -> dict:
    has_message = bool(message and message.strip())
    if has_message:
        intent_result = classify_intent(message)
    else:
        intent_result = IntentResult(intent=Intent.UNKNOWN, confidence=0.0)

    policy_result = evaluate_policy(
        systemic=systemic,
        contact_count=contact_count,
        silent_retry_count=silent_retry_count,
        failure_reason=failure_reason,
        has_message=has_message,
        confidence=intent_result.confidence,
        intent=intent_result.intent,
    )

    save_audit_log(
        event_id=event_id,
        payment_id=payment_id,
        intent=intent_result.intent.value,
        confidence=intent_result.confidence,
        recovery_score=0.0,
        systemic=systemic,
        retry_count=contact_count,
        action=policy_result.action.value,
        reason=policy_result.reason,
    )

    return {
        "intent": intent_result.intent.value,
        "action": policy_result.action.value,
        "reason": policy_result.reason,
        "result": execute_action(policy_result),
    }
