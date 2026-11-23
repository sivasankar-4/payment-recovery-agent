"""Run classifiers on the labeled dataset and report real numbers.

    python -m evaluation.run_eval --classifier rules
    python -m evaluation.run_eval --classifier llm --sleep 1
    python -m evaluation.run_eval --classifier both
"""
import argparse
import json
import os
import random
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


def make_embedding_predictor(examples, k=5, min_similarity=0.35):
    """Return a predictor callable backed by EmbeddingClassifier.

    The returned callable has signature ``predict(message, exclude_id=None)``,
    matching the leave-one-out protocol used by :func:`run`.
    """
    from evaluation.embedding_classifier import EmbeddingClassifier

    clf = EmbeddingClassifier(examples, k=k, min_similarity=min_similarity)

    def predict(message, exclude_id=None):
        return clf.classify(message, exclude_id=exclude_id)

    return predict


def make_llm_predictor():
    from app.prompts.intent_v1 import PROMPT_VERSION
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

    predict.model = classifier.model
    predict.prompt_version = PROMPT_VERSION
    return predict


def downstream_action(pred, confidence):
    """What the policy would do with this prediction in a neutral, healthy case."""
    return evaluate_policy(
        systemic=False,
        contact_count=0,
        silent_retry_count=0,
        failure_reason="INSUFFICIENT_FUNDS",
        has_message=True,
        confidence=confidence,
        intent=Intent(pred),
    ).action.value


def run(
    name,
    predictor,
    dataset,
    sleep=0.0,
    no_cache=False,
    max_calls=None,
    cache_path=None,
    leave_one_out=False,
):
    """Run one classifier over dataset and return (summary, rows).

    Does NOT write any file — call save_results() separately.

    Parameters
    ----------
    leave_one_out : bool
        When *True*, each call to *predictor* receives
        ``exclude_id=item["id"]`` as a keyword argument.  This is used by
        the embeddings classifier during dev-split evaluation so that a
        message never matches itself.
    """
    rows = []
    cache_hits = 0
    new_calls = 0

    cache = None
    model = None
    prompt_version = None

    if name == "llm":
        from app.prompts.intent_v1 import PROMPT_VERSION
        from evaluation.cache import LLMCache, compute_key

        cache = LLMCache(path=cache_path)
        model = getattr(predictor, "model", None) or os.getenv("GEMINI_MODEL") or "gemini-3.6-flash"
        prompt_version = getattr(predictor, "prompt_version", None) or PROMPT_VERSION

    for item in dataset:
        if name == "llm" and not no_cache:
            key = compute_key(model, prompt_version, item["message"])
            cached = cache.get(key)
            if cached is not None:
                prediction = dict(cached)
                prediction["from_cache"] = True
                cache_hits += 1
                rows.append({
                    **item,
                    **prediction,
                    "action": downstream_action(prediction["pred"], prediction["confidence"]),
                })
                continue

        # Not in cache (or cache disabled): requires a new API call.
        if name == "llm" and max_calls is not None and new_calls >= max_calls:
            continue

        if name == "llm":
            new_calls += 1

        # Call the predictor — pass exclude_id for leave-one-out evaluation.
        if leave_one_out:
            prediction = predictor(item["message"], exclude_id=item["id"])
        else:
            prediction = predictor(item["message"])

        if name == "llm":
            prediction["from_cache"] = False

        if name == "llm" and not no_cache and prediction.get("error") is None:
            key = compute_key(model, prompt_version, item["message"])
            cache.put(key, prediction)

        rows.append({
            **item,
            **prediction,
            "action": downstream_action(prediction["pred"], prediction["confidence"]),
        })

        if name == "llm":
            err = str(prediction.get("error") or "")
            if "429" in err or "RESOURCE_EXHAUSTED" in err:
                print("\nRate limit reached (429 / RESOURCE_EXHAUSTED). Stopping run immediately.")
                break

        if sleep:
            time.sleep(sleep)

    summary = summarize(rows, LABELS)
    summary["n_total"] = len(dataset)
    summary["cache_hits"] = cache_hits
    summary["new_calls"] = new_calls if name == "llm" else len(rows)
    summary["not_run"] = len(dataset) - len(rows)

    return summary, rows


def save_results(name, summary, rows, results_dir=None):
    """Write results JSON to disk and return the file path.

    Raises OSError on any write failure — no silent swallowing.
    """
    target_dir = Path(results_dir) if results_dir else RESULTS
    stamp = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")
    out = target_dir / f"{name}_{stamp}.json"
    target_dir.mkdir(parents=True, exist_ok=True)
    out.write_text(
        json.dumps({"classifier": name, "summary": summary, "rows": rows}, indent=2, ensure_ascii=False),
        encoding="utf-8",
    )
    return out


def print_report(name, summary, rows, out=None):
    unreliable = summary.get("unreliable", False)
    if unreliable:
        print("RESULTS UNRELIABLE: too many API errors")

    n_total = summary.get("n_total", summary["n"])
    cache_hits = summary.get("cache_hits", 0)
    new_calls = summary.get("new_calls", summary["n_answered"] + summary.get("errors_from_api", 0) - cache_hits)
    not_run = summary.get("not_run", n_total - summary["n"])
    api_errors = summary["errors_from_api"]

    print(f"\n=== {name} ({n_total} messages) ===")
    print(
        f"answered {summary['n_answered']} of {n_total} "
        f"(cache hits {cache_hits}, new calls {new_calls}, not run {not_run}, API errors {api_errors})"
    )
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

    if out is not None:
        print(f"\nsaved: {out}")

    if unreliable:
        print("RESULTS UNRELIABLE: too many API errors")


def main():
    load_dotenv()
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--classifier",
        choices=["rules", "llm", "both", "embeddings", "all"],
        default="rules",
    )
    parser.add_argument("--split", choices=["dev", "test", "all"], default="dev", help="dataset split to evaluate on")
    parser.add_argument("--limit", type=int, default=0)
    parser.add_argument("--sleep", type=float, default=0.0, help="seconds between LLM calls (rate limits)")
    parser.add_argument("--no-cache", action="store_true", help="skip reading and writing the cache")
    parser.add_argument("--max-calls", type=int, default=None, help="stop making new API calls after N (cache hits do not count)")
    parser.add_argument("--results-dir", default=None, help="directory to write result JSON files (default: evaluation/results)")
    parser.add_argument("--shuffle", action="store_true", help="process dataset in a seeded random order")
    parser.add_argument("--seed", type=int, default=42, help="random seed for --shuffle (default: 42)")
    parser.add_argument("--k", type=int, default=5, help="number of nearest neighbours for embeddings classifier")
    parser.add_argument("--min-similarity", type=float, default=0.35, help="cosine similarity threshold for embeddings classifier")
    args = parser.parse_args()

    dataset = load_dataset(split=args.split)
    if not dataset:
        print(f"No examples found for split '{args.split}'.")
        sys.exit(0)

    if args.limit:
        dataset = dataset[: args.limit]

    if args.shuffle:
        dataset = list(dataset)
        random.Random(args.seed).shuffle(dataset)

    exit_code = 0

    def _run_one(name, predictor, leave_one_out=False, **kwargs):
        nonlocal exit_code
        summary, rows = run(name, predictor, dataset, leave_one_out=leave_one_out, **kwargs)

        # Print the FULL report first — the work must not be lost even if
        # saving to disk subsequently fails.
        print_report(name, summary, rows)

        # Now try to persist the results.
        try:
            out = save_results(name, summary, rows, results_dir=args.results_dir)
            print(f"\nsaved: {out}")
        except OSError as exc:
            target_dir = Path(args.results_dir or RESULTS)
            stamp = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")
            intended = target_dir / f"{name}_{stamp}.json"
            print(
                f"\nERROR: could not write results file {intended}: {exc}",
                file=sys.stderr,
            )
            exit_code = 1

    # -------------------------------------------------------------------
    # Rules classifier
    # -------------------------------------------------------------------
    if args.classifier in ("rules", "both", "all"):
        _run_one("rules", predict_rules)

    # -------------------------------------------------------------------
    # Embeddings classifier
    # -------------------------------------------------------------------
    if args.classifier in ("embeddings", "all"):
        # Examples are ALWAYS the full dev split (never test).
        dev_examples = load_dataset(split="dev")
        emb_name = f"embeddings (k={args.k}, min_sim={args.min_similarity:.2f})"
        emb_predictor = make_embedding_predictor(
            dev_examples, k=args.k, min_similarity=args.min_similarity
        )
        # Leave-one-out when evaluating the dev split itself.
        loo = args.split == "dev"
        _run_one(emb_name, emb_predictor, leave_one_out=loo)

    # -------------------------------------------------------------------
    # LLM classifier
    # -------------------------------------------------------------------
    if args.classifier in ("llm", "both", "all"):
        _run_one(
            "llm",
            make_llm_predictor(),
            sleep=args.sleep,
            no_cache=args.no_cache,
            max_calls=args.max_calls,
        )

    sys.exit(exit_code)


if __name__ == "__main__":
    main()
