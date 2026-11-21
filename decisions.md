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
