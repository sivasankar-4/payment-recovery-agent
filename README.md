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
| rules (measured, dev) | 2 / 22 (9.1%) | 20 / 62 (32.3%) | 48.4% | 0.502 | <1 ms | n/a |
| embeddings (measured, dev, leave-one-out) | 1 / 23 (4.3%) | 22 / 62 (35.5%) | 74.2% | 0.738 | 7 ms | n/a |
| llm (PARTIAL only: 18 of 62 dev, 2 intents — not comparable) | 0 / 18 (0%) | 18 / 18 answered (100% of answered) | 100% of answered | n/a (only 2 of 6 intents answered) | 9,358 ms | 8,369 / 761 |

Embeddings measurement note: same model
(`paraphrase-multilingual-MiniLM-L12-v2`, k=5, min-similarity 0.35), run
through the ONNX runtime (fastembed) because the PyTorch download was not
available in the measurement environment; the sentence-transformers code
path itself was not re-run there. On the held-out test split (20 messages,
dev messages as examples) embeddings scored 60.0% accuracy, macro F1 0.619,
auto-handled-correctly 4/20 (20.0%), confident-but-wrong 1/5 (20.0%).
Rules on test: 30.0% accuracy, macro F1 0.239.

LLM partial note: the 18 cached answers are the first 18 dev messages
(10 READY_TO_PAY + 8 PAYMENT_DELAY, model `models/gemini-3.5-flash`,
prompt `intent_v1`), all correct — but that slice contains no DECLINED,
UNKNOWN/injection, UPDATE_PAYMENT_METHOD or PAYMENT_FAILURE_QUERY cases,
so it must not be quoted as the LLM's overall accuracy. To finish the
measurement (44 new calls; the 18 cached answers are reused for free):

    GEMINI_MODEL=models/gemini-3.5-flash python -m evaluation.run_eval --classifier llm --split dev --shuffle --seed 42 --sleep 1

(On Windows PowerShell, set `$env:GEMINI_MODEL="models/gemini-3.5-flash"`
first.) Keep the model name and prompt unchanged or the cache will not hit.

Dataset: `evaluation/dataset.jsonl` (62 hand-labeled messages; labels need your review).

## Action adapters
Policy decisions are executed through an adapter
(`app/services/action_adapters.py`), selected with `ACTION_ADAPTER`:
- `log` (default): records the intended action and sends nothing. The
  webhook response `action_outcome.status` is `logged_not_sent`.
- `razorpay`: creates a Razorpay payment link in **test mode only**
  (`RAZORPAY_KEY_ID` must start with `rzp_test_`; live keys are refused).
  The link is created with notifications off, so nothing is sent to the
  customer. Reminder/explanation/retry actions return an explicit
  `not_supported` outcome from this adapter.

## Status (be honest about this)
- LLM classifier is built and unit-tested with a fake client; only a
  partial real-API measurement exists (18 of 62 dev, see table above).
  Full measurement still needs a Gemini run with quota (command above).
- Embeddings baseline is measured (dev + test, ONNX runtime; see note).
- Default action adapter sends nothing. Razorpay is test-mode payment-link
  creation only; no live payments, no customer messaging.
- Test suite: 102 tests passing at last run.
