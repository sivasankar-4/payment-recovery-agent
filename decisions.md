# Decisions log

Format: what I tried -> numbers -> what I chose -> why.

## 1. Rule-based baseline (measured)
- 62 labeled messages, 6 intents, English + Hinglish + Telugu + prompt-injection cases.
- Accuracy 48.4%. Fails on paraphrase (19%), Hinglish (20%), Telugu (0%), negation and keyword traps.
- Kept as the baseline the LLM must beat.

## 2. LLM classifier (TODO: fill after running)
- Model: ____   Prompt: intent_v1   Accuracy: ____   Macro F1: ____
- High-confidence errors: ____   Injection unsafe: ____   Latency p50/p95: ____   Tokens: ____
- What failed and why: ____

## 5. Policy rules and contact frequency capping
- Status: Built
- Replaced arbitrary recovery score heuristic with a deterministic policy matrix based on failure reasons and customer intents.
- Added contact window and silent retry tracking (`CONTACT_WINDOW_DAYS=30`, `MAX_CONTACTS=2`, `MAX_SILENT_RETRIES=2`, `MIN_CONFIDENCE=0.80`).
- Automated silent retries for temporary failures without customer messages (`RETRY_PAYMENT`).
- Strict precedence: systemic pause > silent retries > contact limit > confidence threshold > customer declined > deterministic action matrix.

