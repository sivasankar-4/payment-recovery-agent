"""Chooses the intent classifier. CLASSIFIER=rules (default) or CLASSIFIER=llm."""
import os

from app.schemas.intentresult import IntentResult
from app.services import intent_classifier


def classify_intent(message: str) -> IntentResult:
    if os.getenv("CLASSIFIER", "rules").lower() == "llm":
        from app.services import llm_classifier

        return llm_classifier.classify_intent(message)
    return intent_classifier.classify_intent(message)
