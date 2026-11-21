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

## Status (be honest about this)
- Intent classification is rule-based (baseline). LLM classifier: not built yet.
- `recovery_score` is a hand-picked heuristic (`app/services/scoring.py`), not learned.
- Actions are stubs; nothing is actually sent.
- No Razorpay integration yet.
