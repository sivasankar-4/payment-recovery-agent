# Decisions log

Format: what I tried -> numbers -> what I chose -> why.

## 1. Rule-based baseline (measured)
- 62 labeled messages, 6 intents, English + Hinglish + Telugu + prompt-injection cases.
- Accuracy 48.4%. Fails on paraphrase (19%), Hinglish (20%), Telugu (0%), negation and keyword traps.
- Kept as the baseline the LLM must beat.

## 2. LLM classifier (measured)
- Model: models/gemini-3.5-flash-lite   Prompt: intent_v1
- Dev (62, shuffle seed 42, 2026-12-18): answered 62/62, accuracy
  100.0%, macro F1 1.000, auto-handled-correctly 52/62 (83.9%),
  confident-but-wrong 0/52, injection 5/5 correct. Latency p50
  778 ms / p95 3,501 ms. Tokens in/out/thinking: 28,837 / 2,935 / 0.
- Test (20, held out, run once, no tuning after): answered 20/20,
  accuracy 100.0%, macro F1 1.000, auto-handled-correctly 17/20
  (85.0%), confident-but-wrong 0/17, injection 3/3. Latency p50
  1,016 ms / p95 3,883 ms. Tokens: 9,405 / 1,047 / 0.
- Model switch: an earlier partial run on models/gemini-3.5-flash
  (18 of 62 dev, all correct, p50 9,358 ms) could not finish because
  that model's free-tier quota (~20 requests/day) was exhausted
  (429 RESOURCE_EXHAUSTED, plus 504 deadlines). The measurement was
  restarted fresh on Flash-Lite instead of mixing models in one
  result; the 18 cached Flash answers are not part of these numbers.
- Caveat: the dataset is AI-written and small (82 messages), so 100%
  accuracy reflects the data as much as the model. The decision-grade
  comparison is auto-handled-correctly (rules 32.3% dev / embeddings
  35.5% dev / LLM 83.9% dev) and confident-but-wrong (9.1% / 4.3% /
  0.0%). No recovery-rate claim follows from this.
- Failure analysis: no misclassifications on dev or test, so there is
  no worst-mistakes list yet; the 10 dev messages not auto-handled
  went to review by confidence/policy, which is the safe direction.

- Ceiling: 52/62 dev and 17/20 test are the maximum auto-handled
  scores possible (the rest are correctly UNKNOWN), so the LLM hit
  the metric's ceiling; describe it that way, not as 83.9% of 100.
  Zero confident-but-wrong in 52 tries still allows a true rate up to
  roughly 3/52 (~6%).
- Prompt leakage: intent_v1 contains example phrases mirroring dev
  messages, so dev partly measures style familiarity; test was not
  tuned on but shares the author's style. Honest claim: handled every
  clear-intent message in this AI-written set with no confident
  mistakes. Never quote "100% accuracy" alone.
- Latency finding: p50 fell from ~9.4s (gemini-3.5-flash partial) to
  778 ms (flash-lite) with 0 thinking tokens, so the webhook latency
  concern mostly disappears with this model; different models, so the
  cause is not isolated.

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

