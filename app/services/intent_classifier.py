"""Rule-based intent classifier. Kept as the BASELINE the LLM classifier is compared against."""
from app.schemas.intent import Intent
from app.schemas.intentresult import IntentResult

PAYMENT_DELAY_SIGNALS = (
    "next monday", "next tuesday", "next wednesday", "next thursday",
    "next friday", "next saturday", "next sunday", "next week", "tomorrow",
)
DECLINED_SIGNALS = ("don't want to pay", "do not want to pay", "decline", "declined")
READY_TO_PAY_SIGNALS = ("add money", "ready to pay", "pay now")
FAILURE_QUERY_SIGNALS = ("why did", "failed", "failure", "what happened")


def classify_intent(message: str) -> IntentResult:
    text = message.lower()

    if any(s in text for s in PAYMENT_DELAY_SIGNALS):
        return IntentResult(intent=Intent.PAYMENT_DELAY, confidence=0.95)

    if any(s in text for s in DECLINED_SIGNALS):
        return IntentResult(intent=Intent.DECLINED, confidence=0.9)

    if any(s in text for s in READY_TO_PAY_SIGNALS):
        return IntentResult(intent=Intent.READY_TO_PAY, confidence=0.9)

    if (
        "card" in text and any(s in text for s in ("new", "update", "replace", "change", "expired"))
    ) or "payment method" in text:
        return IntentResult(intent=Intent.UPDATE_PAYMENT_METHOD, confidence=0.9)

    if any(s in text for s in FAILURE_QUERY_SIGNALS):
        return IntentResult(intent=Intent.PAYMENT_FAILURE_QUERY, confidence=0.8)

    return IntentResult(intent=Intent.UNKNOWN, confidence=0.3)
