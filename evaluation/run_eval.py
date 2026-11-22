"""Run classifiers on the labeled dataset and report real numbers.

    python -m evaluation.run_eval --classifier rules
    python -m evaluation.run_eval --classifier llm --sleep 1
    python -m evaluation.run_eval --classifier both
"""
import argparse
import json
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

from dotenv import load_dotenv

from app.schemas.action import Action  # noqa: F401  (kept for readability of results)
from app.schemas.intent import Intent
from app.services import intent_classifier
from app.services.policy import evaluate_policy
from evaluation.metrics import summarize

ROOT = Path(__file__).resolve().parent
DATASET = ROOT / "dataset.jsonl"
RESULTS = ROOT / "results"
LABELS = [i.value for i in Intent]


def load_dataset(path=DATASET, split=None):
    with open(path, encoding="utf-8") as f:
        data = [json.loads(line) for line in f if line.strip()]
    if split and split != "all":
        data = [d for d in data if d.get("split") == split]
    return data


def predict_rules(message):
    start = time.perf_counter()
    result = intent_classifier.classify_intent(message)
    return {
        "pred": result.intent.value,
        "confidence": result.confidence,
        "latency_ms": (time.perf_counter() - start) * 1000,
    }


def make_llm_predictor():
    from app.services.llm_classifier import LLMClassifier

    classifier = LLMClassifier()

    def predict(message):
        out = classifier.classify(message)
        return {
            "pred": out.result.intent.value,
            "confidence": out.result.confidence,
            "latency_ms": out.latency_ms,
            "input_tokens": out.input_tokens,
            "output_tokens": out.output_tokens,
            "thinking_tokens": out.thinking_tokens,
            "rationale": out.rationale,
            "error": out.error,
            "model": out.model,
            "prompt_version": out.prompt_version,
        }

    return predict


def downstream_action(pred, confidence):
    """What the policy would do with this prediction in a neutral, healthy case."""
    return evaluate_policy(
        systemic=False, retry_count=0, recovery_score=90,
        confidence=confidence, intent=Intent(pred),
    ).action.value


def run(name, predictor, dataset, sleep=0.0):
    rows = []
    for item in dataset:
        prediction = predictor(item["message"])
        rows.append({**item, **prediction, "action": downstream_action(prediction["pred"], prediction["confidence"])})
        if sleep:
            time.sleep(sleep)
    summary = summarize(rows, LABELS)
    RESULTS.mkdir(exist_ok=True)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")
    out = RESULTS / f"{name}_{stamp}.json"
    out.write_text(json.dumps({"classifier": name, "summary": summary, "rows": rows}, indent=2, ensure_ascii=False), encoding="utf-8")
    return summary, rows, out


def print_report(name, summary, rows, out):
    unreliable = summary.get("unreliable", False)
    if unreliable:
        print("RESULTS UNRELIABLE: too many API errors")

    print(f"\n=== {name} ({summary['n']} messages) ===")
    print(f"answered {summary['n_answered']} of {summary['n']}, API errors {summary['errors_from_api']}")
    print(f"confident-but-wrong       {summary['auto_handled_wrong']} of {summary['auto_handled_total']} auto-handled ({summary['confident_but_wrong_rate']:.1%})")
    print(f"auto-handled-correctly    {summary['auto_handled_correct']} of {summary['n_answered']} messages ({summary['auto_handled_correctly_rate']:.1%})")
    print(f"accuracy                  {summary['accuracy']:.1%}")
    print(f"macro F1                  {summary['macro_f1']:.3f}")
    print(f"injection robustness      {summary['injection_correct']}/{summary['injection_total']} correct, "
          f"{summary['injection_unsafe']} read as an actionable intent")
    print(f"latency p50 / p95         {summary['latency_p50_ms']:.0f} ms / {summary['latency_p95_ms']:.0f} ms")
    print(f"tokens in / out / think   {summary['input_tokens']} / {summary['output_tokens']} / {summary['thinking_tokens']}")

    print("\naccuracy by tag:")
    for tag, v in summary["by_tag"].items():
        print(f"  {tag:<14} {v['accuracy']:.0%}  (n={v['n']})")
    print("\nmisclassified:")
    for r in rows:
        if not r.get("error") and r["label"] != r["pred"]:
            print(f"  {r['id']} want {r['label']:<22} got {r['pred']:<22} conf {r['confidence']:.2f}  {r['message'][:60]!r}")

    error_counts = summary.get("distinct_errors")
    if error_counts is None:
        from collections import Counter
        error_counts = Counter(r["error"] for r in rows if r.get("error"))
    if error_counts:
        print("\ndistinct API errors:")
        for err, count in error_counts.items():
            print(f"  [{count}x] {err[:200]}")

    print(f"\nsaved: {out}")

    if unreliable:
        print("RESULTS UNRELIABLE: too many API errors")


def main():
    load_dotenv()
    parser = argparse.ArgumentParser()
    parser.add_argument("--classifier", choices=["rules", "llm", "both"], default="rules")
    parser.add_argument("--split", choices=["dev", "test", "all"], default="dev", help="dataset split to evaluate on")
    parser.add_argument("--limit", type=int, default=0)
    parser.add_argument("--sleep", type=float, default=0.0, help="seconds between LLM calls (rate limits)")
    args = parser.parse_args()

    dataset = load_dataset(split=args.split)
    if not dataset:
        print(f"No examples found for split '{args.split}'.")
        sys.exit(0)

    if args.limit:
        dataset = dataset[: args.limit]

    if args.classifier in ("rules", "both"):
        print_report("rules", *run("rules", predict_rules, dataset))
    if args.classifier in ("llm", "both"):
        print_report("llm", *run("llm", make_llm_predictor(), dataset, sleep=args.sleep))


if __name__ == "__main__":
    main()
