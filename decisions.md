# Decisions log

Format: what I tried -> numbers -> what I chose -> why.

## 1. Rule-based baseline (measured)
- 62 labeled messages, 6 intents, English + Hinglish + Telugu + prompt-injection cases.
- Accuracy 48.4%. Fails on paraphrase (19%), Hinglish (20%), Telugu (0%), negation and keyword traps.
- Kept as the baseline the LLM must beat.

## 2. LLM classifier (PARTIAL measurement only)
- Model: models/gemini-3.5-flash   Prompt: intent_v1
- Answered: 18 of 62 dev messages (the first 18: 10 READY_TO_PAY,
  8 PAYMENT_DELAY), all 18 correct, 0 confident-but-wrong.
- Latency p50 9,358 ms / p95 13,556 ms. Tokens in/out/thinking:
  8,369 / 761 / 2,137 for the 18 answered.
- This slice has no DECLINED, UNKNOWN/injection, UPDATE_PAYMENT_METHOD or
  PAYMENT_FAILURE_QUERY cases, so overall accuracy / macro F1 / injection
  safety are still UNKNOWN. Do not quote 100% as the headline number.
- To finish (44 new calls, cache reused): set
  GEMINI_MODEL=models/gemini-3.5-flash and run
  `python -m evaluation.run_eval --classifier llm --split dev --shuffle --seed 42 --sleep 1`.
  Shuffle keeps any further quota-limited partial run mixed across intents.

## 3. Embeddings baseline (measured)
- Model: paraphrase-multilingual-MiniLM-L12-v2, k=5, min-similarity 0.35,
  similarity-weighted vote; dev evaluated leave-one-out, test evaluated
  with dev messages as examples. Measured via ONNX runtime (fastembed);
  the sentence-transformers/PyTorch path was not re-run in that environment.
- Dev (62): accuracy 74.2%, macro F1 0.738, auto-handled-correctly
  22/62 (35.5%), confident-but-wrong 1/23 (4.3%), injection 2/5 correct
  with 3 read as an actionable intent, latency p50 7 ms.
- Test (20): accuracy 60.0%, macro F1 0.619, auto-handled-correctly
  4/20 (20.0%), confident-but-wrong 1/5 (20.0%), injection 2/3 correct
  with 1 read as an actionable intent.
- Reading: accuracy is far above rules (48.4% dev), but the vote-share
  confidence rarely reaches the 0.80 policy threshold, so auto-handled
  coverage barely improves (35.5% vs 32.3%). Hinglish/Telugu remain weak
  (40% each on dev) and injection handling is unsafe compared with rules
  (rules: 5/5 injection correct on dev). Embeddings alone are not a safe
  replacement; they are a measured baseline, kept outside `app/`.

## 4. Action adapter boundary
- Replaced string stubs (including a fake payment URL) with adapters:
  `log` by default (records, sends nothing, outcome `logged_not_sent`),
  `razorpay` for test-mode payment-link creation only (live keys refused,
  notifications off). Unsupported actions return `not_supported` instead
  of pretending to send. Webhook responses now include `action_outcome`.

## 5. Policy rules and contact frequency capping
- Status: Built
- Replaced arbitrary recovery score heuristic with a deterministic policy matrix based on failure reasons and customer intents.
- Added contact window and silent retry tracking (`CONTACT_WINDOW_DAYS=30`, `MAX_CONTACTS=2`, `MAX_SILENT_RETRIES=2`, `MIN_CONFIDENCE=0.80`).
- Automated silent retries for temporary failures without customer messages (`RETRY_PAYMENT`).
- Strict precedence: systemic pause > silent retries > contact limit > confidence threshold > customer declined > deterministic action matrix.

