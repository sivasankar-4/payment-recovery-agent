# Payment Recovery Agent

**Live demo:** https://payment-recovery-agent-8qod.onrender.com (read-only, fake seeded data, masked customer details; free host sleeps when idle, first load may take ~1 minute)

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
| llm (`models/gemini-3.5-flash-lite`, prompt `intent_v1`) | 0 / 52 (0.0%) | 52 / 62 (83.9%) | 100.0% | 1.000 | 778 ms | 28,837 / 2,935 |

Embeddings measurement note: same model
(`paraphrase-multilingual-MiniLM-L12-v2`, k=5, min-similarity 0.35), run
through the ONNX runtime (fastembed) because the PyTorch download was not
available in the measurement environment; the sentence-transformers code
path itself was not re-run there. On the held-out test split (20 messages,
dev messages as examples) embeddings scored 60.0% accuracy, macro F1 0.619,
auto-handled-correctly 4/20 (20.0%), confident-but-wrong 1/5 (20.0%).
Rules on test: 30.0% accuracy, macro F1 0.239.

LLM measurement note: measured 2026-12-18 with
`models/gemini-3.5-flash-lite`, prompt `intent_v1`, shuffle seed 42.
Dev (62): answered 62/62, accuracy 100.0%, macro F1 1.000,
auto-handled-correctly 52/62 (83.9%), confident-but-wrong 0/52,
injection 5/5, latency p50 778 ms / p95 3,501 ms, tokens
28,837 in / 2,935 out / 0 thinking. Held-out test (20, run once, no
tuning after): answered 20/20, accuracy 100.0%, macro F1 1.000,
auto-handled-correctly 17/20 (85.0%), confident-but-wrong 0/17,
injection 3/3, latency p50 1,016 ms / p95 3,883 ms, tokens
9,405 in / 1,047 out. An earlier partial run on
`models/gemini-3.5-flash` (18 of 62 dev, all correct) could not be
completed because that model's free-tier quota (~20 requests/day) was
exhausted; the measurement was restarted fresh on Flash-Lite rather
than mixing models. The dataset is AI-written and small, so 100%
accuracy reflects the data as much as the model; the headline
comparison is auto-handled-correctly and confident-but-wrong.

Two more caveats: 52/62 is the maximum auto-handled score possible on
this dev set (10 messages are correctly UNKNOWN and never count as
auto-handled), so the LLM hit the metric's ceiling rather than scoring
83.9% of 100; likewise 17/20 is the test ceiling. And prompt
`intent_v1` contains example phrases that mirror dev messages, so the
dev result partly reflects the model having seen the set's style; the
test split was not tuned on but was written in the same style. Zero
confident-but-wrong in 52 tries does not prove a 0% rate (rough upper
bound ~3/52, about 6%). The honest claim is: the LLM handled every
clear-intent message in this AI-written set with no confident
mistakes. Do not quote "100% accuracy" without that context.

Dataset: `evaluation/dataset.jsonl` (82 hand-labeled messages: 62 dev + 20 test; labels need your review).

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
- LLM classifier is measured against the real API on dev (62/62) and
  the held-out test split (20/20); see table and note above.
- Embeddings baseline is measured (dev + test, ONNX runtime; see note).
- Default action adapter sends nothing. Razorpay is test-mode payment-link
  creation only; no live payments, no customer messaging.
- Test suite: 102 tests passing at last run.

## Deploy (public demo on Render)

Safe demo defaults: `CLASSIFIER=rules` (never calls Gemini),
`ACTION_ADAPTER=log` (sends nothing; no Razorpay keys on the host),
fake demo events seeded at startup (`DEMO_SEED=true`), customer
name/email masked in `/api/payments`, per-IP rate limit on
`/api/*` and `/webhooks/*` (`RATE_LIMIT_PER_MINUTE`, default 60).
SQLite lives on the host's ephemeral disk, so data resets on every
restart and is re-seeded — that is expected for the demo.

Exact steps:

1. Push this repo to GitHub.
2. In Render: New → Blueprint → select this repo. Render reads
   `render.yaml` (build: `pip install -r requirements.txt`, then
   `cd frontend && npm ci && npm run build`; start:
   `uvicorn app.main:app --host 0.0.0.0 --port $PORT`).
3. When prompted, set `WEBHOOK_SECRET` to a long random value in
   Render's environment settings. Never commit it. Do not set any
   Gemini or Razorpay keys.
4. Deploy, then open the service URL: `/` is the dashboard,
   `/health` is the health check. Free instances sleep when idle;
   the first request after sleep takes ~30-60s.
