# Payment Recovery Agent

Receives payment webhooks, classifies what the customer wants, and decides a recovery action.
The classifier only *proposes* an intent. A deterministic policy layer (`app/services/policy.py`) *decides* the action.

## Pipeline
webhook (HMAC-verified) -> idempotency check -> systemic-failure check -> contact & silent retry history
-> intent classifier -> policy gate -> action executor -> audit log

## Policy and Configuration
A deterministic policy layer (`app/services/policy.py`) decides recovery actions with strict precedence:
1. Systemic failure detected -> `PAUSE_AND_ESCALATE`
2. No message + `TEMPORARY_FAILURE` + silent retries < `MAX_SILENT_RETRIES` -> `RETRY_PAYMENT`
3. Contact count >= `MAX_CONTACTS` in rolling window -> `NO_ACTION` ("Contact limit reached.")
4. Intent confidence < `MIN_CONFIDENCE` -> `REVIEW`
5. Customer `DECLINED` -> `NO_ACTION`
6. Deterministic action matrix:
   - `CARD_EXPIRED`: `UPDATE_PAYMENT_METHOD` (for `READY_TO_PAY`, `PAYMENT_DELAY`, `UPDATE_PAYMENT_METHOD`), `SEND_FAILURE_EXPLANATION` (for `PAYMENT_FAILURE_QUERY`), or `REVIEW` (for `UNKNOWN`).
   - `INSUFFICIENT_FUNDS` / `TEMPORARY_FAILURE`: `SEND_PAYMENT_LINK` (`READY_TO_PAY`), `SCHEDULE_PAYMENT_REMINDER` (`PAYMENT_DELAY`), `UPDATE_PAYMENT_METHOD` (`UPDATE_PAYMENT_METHOD`), `SEND_FAILURE_EXPLANATION` (`PAYMENT_FAILURE_QUERY`), or `REVIEW` (`UNKNOWN`).
   - Unrecognized failure reasons route to `REVIEW`.

Configuration options (read from environment / `.env` in `app/config.py`):
- `CONTACT_WINDOW_DAYS`: rolling window for customer contact & silent retry counting (default: `30`)
- `MAX_CONTACTS`: maximum contacts per customer in window before stopping outreach (default: `2`)
- `MAX_SILENT_RETRIES`: maximum automated silent retries for temporary failures without message (default: `2`)
- `MIN_CONFIDENCE`: confidence threshold below which classifications are sent to human review (default: `0.80`)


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

**Embeddings baseline (experiment):** `--classifier embeddings` uses
`sentence-transformers` with a multilingual MiniLM model
(`paraphrase-multilingual-MiniLM-L12-v2`, overridable with the
`EMBEDDING_MODEL` env var) to do k-nearest-neighbour classification (cosine
similarity, similarity-weighted vote, configurable via `--k` and
`--min-similarity`).  When evaluating the dev split, leave-one-out is applied
so a message never matches itself.  When evaluating the test split, all dev
messages are used as examples.  `--classifier all` runs rules, embeddings, and
llm in sequence.  This is an experimental baseline kept outside `app/` and not
used in the production webhook.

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
- Actions are stubs; nothing is actually sent.
- No Razorpay integration yet.
