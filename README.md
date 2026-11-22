# Payment Recovery Agent

Receives payment webhooks, classifies what the customer wants, and decides a recovery action.
The classifier only *proposes* an intent. A deterministic policy layer (`app/services/policy.py`) *decides* the action.

## Pipeline
webhook (HMAC-verified) -> idempotency check -> systemic-failure check -> retry count from history
-> recovery score -> intent classifier -> policy gate -> action executor -> audit log

## Run
    pip install -r requirements.txt
    cp .env.example .env        # set WEBHOOK_SECRET
    uvicorn app.main:app --reload
    python scripts/send_sample_events.py

## Test
    pip install -r requirements-dev.txt
    pytest

## Intent classification (step 2)
`CLASSIFIER=rules` (default) or `CLASSIFIER=llm` in `.env`.
- `rules`: keyword baseline (`app/services/intent_classifier.py`)
- `llm`: Gemini with structured output (`app/services/llm_classifier.py`), prompt in `app/prompts/intent_v1.py`.
  Any API failure degrades to UNKNOWN @ 0.0 confidence, which the policy sends to REVIEW.

Measure both on the labeled set:

    python scripts/list_gemini_models.py      # pick a model, put it in GEMINI_MODEL
    python -m evaluation.run_eval --classifier both --sleep 1

| Classifier | Confident-but-wrong | Auto-handled-correctly | Accuracy | Macro F1 | p50 latency | Tokens in/out |
|---|---|---|---|---|---|---|
| rules (measured) | 2 / 22 (9.1%) | 20 / 62 (32.3%) | 48.4% | 0.502 | <1 ms | n/a |
| llm (TODO: run it) | | | | | | |

Dataset: `evaluation/dataset.jsonl` (62 hand-labeled messages; labels need your review).

## Status (be honest about this)
- LLM classifier is built and unit-tested with a fake client, but not yet measured against the real API.
- `recovery_score` is a hand-picked heuristic (`app/services/scoring.py`), not learned.
- Actions are stubs; nothing is actually sent.
- No Razorpay integration yet.
