"""LLM intent classifier (Gemini, structured output).

Design rules:
- The LLM only PROPOSES an intent. The policy layer still decides the action.
- Any failure (timeout, bad JSON, API error) degrades to UNKNOWN with confidence 0,
  which the policy sends to REVIEW. It must never raise into the webhook.
"""
import os
import time
from dataclasses import dataclass, field

from pydantic import BaseModel, Field

from app.prompts.intent_v1 import (
    MAX_MESSAGE_CHARS,
    PROMPT_VERSION,
    SYSTEM_PROMPT,
    USER_TEMPLATE,
)
from app.schemas.intent import Intent
from app.schemas.intentresult import IntentResult

DEFAULT_MODEL = "gemini-3.6-flash"  # override with GEMINI_MODEL; list yours with scripts/list_gemini_models.py
TIMEOUT_MS = 15_000
MAX_ATTEMPTS = 3
RETRY_DELAYS = (2.0, 5.0)

NON_RETRYABLE_STATUS_CODES = {400, 401, 403, 404, 429}
RETRYABLE_STATUS_CODES = {503, 504}


def is_retryable_error(exc: Exception) -> bool:
    """Determine whether an error is temporary and safe to retry.

    Non-retryable: HTTP 400, 401, 403, 404, 429 (quota/RESOURCE_EXHAUSTED).
    Retryable: HTTP 503, 504, timeouts.
    """
    code = getattr(exc, "code", None) or getattr(exc, "status_code", None)
    if isinstance(code, int):
        if code in NON_RETRYABLE_STATUS_CODES:
            return False
        if code in RETRYABLE_STATUS_CODES:
            return True

    text = f"{type(exc).__name__}: {exc}"
    if any(sig in text for sig in ("400", "401", "403", "404", "429", "RESOURCE_EXHAUSTED")):
        return False

    if isinstance(exc, TimeoutError):
        return True
    lower = text.lower()
    if any(sig in lower for sig in ("503", "504", "timeout", "timed out", "unavailable", "gateway_timeout", "deadline_exceeded", "temporary")):
        return True

    return False


class LLMIntentOutput(BaseModel):
    """Schema the model must follow. Field order matters: rationale first, then the answer."""

    rationale: str = Field(max_length=300)
    intent: Intent
    confidence: float = Field(ge=0.0, le=1.0)


@dataclass
class ClassifierOutput:
    result: IntentResult
    latency_ms: float = 0.0
    input_tokens: int = 0
    output_tokens: int = 0
    thinking_tokens: int = 0
    rationale: str = ""
    error: str | None = None
    prompt_version: str = PROMPT_VERSION
    model: str = ""
    raw: dict = field(default_factory=dict)


def sanitize_message(message: str) -> str:
    """Bound size and stop the message from closing our delimiter tag."""
    text = (message or "")[:MAX_MESSAGE_CHARS]
    return text.replace("</customer_message>", "").replace("<customer_message>", "")


def _failure(error: str, model: str, latency_ms: float) -> ClassifierOutput:
    return ClassifierOutput(
        result=IntentResult(intent=Intent.UNKNOWN, confidence=0.0),
        latency_ms=latency_ms,
        error=error,
        model=model,
    )


class LLMClassifier:
    def __init__(self, client=None, model: str | None = None):
        self._client = client
        self.model = model or os.getenv("GEMINI_MODEL") or DEFAULT_MODEL

    def _get_client(self):
        if self._client is None:
            from google import genai
            from google.genai import types

            self._client = genai.Client(http_options=types.HttpOptions(timeout=TIMEOUT_MS))
        return self._client

    def classify(self, message: str) -> ClassifierOutput:
        from google.genai import types

        start = time.perf_counter()
        last_error = "unknown error"

        for attempt in range(MAX_ATTEMPTS):
            try:
                response = self._get_client().models.generate_content(
                    model=self.model,
                    contents=USER_TEMPLATE.format(message=sanitize_message(message)),
                    config=types.GenerateContentConfig(
                        system_instruction=SYSTEM_PROMPT,
                        response_mime_type="application/json",
                        response_schema=LLMIntentOutput,
                        temperature=0.0,
                        max_output_tokens=300,
                    ),
                )
                parsed = response.parsed
                if not isinstance(parsed, LLMIntentOutput):
                    parsed = LLMIntentOutput.model_validate_json(response.text)

                usage = getattr(response, "usage_metadata", None)
                return ClassifierOutput(
                    result=IntentResult(intent=parsed.intent, confidence=parsed.confidence),
                    latency_ms=(time.perf_counter() - start) * 1000,
                    input_tokens=getattr(usage, "prompt_token_count", 0) or 0,
                    output_tokens=getattr(usage, "candidates_token_count", 0) or 0,
                    thinking_tokens=getattr(usage, "thoughts_token_count", 0) or 0,
                    rationale=parsed.rationale,
                    model=self.model,
                )
            except Exception as exc:  # network, 503, bad JSON, validation: all degrade safely
                last_error = f"{type(exc).__name__}: {exc}"
                if attempt + 1 < MAX_ATTEMPTS and is_retryable_error(exc):
                    delay = RETRY_DELAYS[attempt] if attempt < len(RETRY_DELAYS) else RETRY_DELAYS[-1]
                    time.sleep(delay)
                else:
                    break

        return _failure(last_error, self.model, (time.perf_counter() - start) * 1000)


_classifier: LLMClassifier | None = None


def get_classifier() -> LLMClassifier:
    global _classifier
    if _classifier is None:
        _classifier = LLMClassifier()
    return _classifier


def classify_intent(message: str) -> IntentResult:
    return get_classifier().classify(message).result
