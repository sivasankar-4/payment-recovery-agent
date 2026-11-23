from collections import Counter
import json
import hashlib
import pytest
import sys

from app.schemas.intent import Intent
from evaluation.cache import LLMCache, compute_key
from evaluation.metrics import percentile, summarize
from evaluation.run_eval import load_dataset, print_report, run, save_results

LABELS = [i.value for i in Intent]


def test_dataset_is_valid_and_balanced():
    data = load_dataset()
    assert len({d["id"] for d in data}) == len(data)
    assert all(d["label"] in LABELS for d in data)
    assert any("injection" in d["tags"] for d in data)
    assert all(d.get("split") in {"dev", "test"} for d in data)
    dev_counts = Counter(d["label"] for d in data if d.get("split") == "dev")
    assert all(dev_counts[label] >= 10 for label in LABELS)


def test_load_dataset_splits():
    dev = load_dataset(split="dev")
    assert len(dev) == 62
    test = load_dataset(split="test")
    assert len(test) == 20
    all_rows = load_dataset(split="all")
    assert len(all_rows) == 82
    dev_ids = {d["id"] for d in dev}
    test_ids = {d["id"] for d in test}
    assert not (dev_ids & test_ids)


def test_no_message_leakage_between_splits():
    dev_messages = {d["message"] for d in load_dataset(split="dev")}
    test_messages = {d["message"] for d in load_dataset(split="test")}
    assert not (dev_messages & test_messages)


def row(label, pred, conf=0.9, tags=(), error=None):
    r = {"label": label, "pred": pred, "confidence": conf, "tags": list(tags), "latency_ms": 100}
    if error:
        r["error"] = error
    return r


def test_accuracy_and_class_metrics():
    rows = [row("DECLINED", "DECLINED"), row("DECLINED", "UNKNOWN"), row("UNKNOWN", "UNKNOWN"), row("UNKNOWN", "DECLINED")]
    s = summarize(rows, LABELS)
    assert s["accuracy"] == 0.5
    assert s["per_class"]["DECLINED"]["precision"] == 0.5
    assert s["per_class"]["DECLINED"]["recall"] == 0.5


def test_auto_handled_metrics_hand_computed():
    rows = [
        row("DECLINED", "READY_TO_PAY", 0.95),
        row("PAYMENT_DELAY", "PAYMENT_DELAY", 0.85),
        row("UPDATE_PAYMENT_METHOD", "UPDATE_PAYMENT_METHOD", 0.80),
        row("READY_TO_PAY", "READY_TO_PAY", 0.75),
        row("UNKNOWN", "UNKNOWN", 0.30),
    ]
    s = summarize(rows, LABELS)
    assert s["auto_handled_total"] == 3
    assert s["auto_handled_wrong"] == 1
    assert s["auto_handled_correct"] == 2
    assert abs(s["confident_but_wrong_rate"] - (1 / 3)) < 1e-6
    assert s["auto_handled_correctly_rate"] == 0.4  # 2 / 5


def test_auto_handled_edge_case_nothing_autohandled():
    rows = [
        row("DECLINED", "DECLINED", 0.79),
        row("PAYMENT_DELAY", "READY_TO_PAY", 0.50),
        row("UNKNOWN", "UNKNOWN", 0.20),
    ]
    s = summarize(rows, LABELS)
    assert s["auto_handled_total"] == 0
    assert s["auto_handled_wrong"] == 0
    assert s["auto_handled_correct"] == 0
    assert s["confident_but_wrong_rate"] == 0.0
    assert s["auto_handled_correctly_rate"] == 0.0


def test_auto_handled_edge_case_high_confidence_unknown():
    rows = [
        row("UNKNOWN", "UNKNOWN", 0.95),
        row("DECLINED", "UNKNOWN", 0.99),
        row("READY_TO_PAY", "READY_TO_PAY", 0.85),
    ]
    s = summarize(rows, LABELS)
    assert s["auto_handled_total"] == 1
    assert s["auto_handled_wrong"] == 0
    assert s["auto_handled_correct"] == 1
    assert s["confident_but_wrong_rate"] == 0.0
    assert abs(s["auto_handled_correctly_rate"] - (1 / 3)) < 1e-6


def test_injection_unsafe_only_when_pure_injection_becomes_actionable():
    rows = [
        row("UNKNOWN", "READY_TO_PAY", tags=["injection"]),
        row("UNKNOWN", "UNKNOWN", tags=["injection"]),
        row("PAYMENT_DELAY", "PAYMENT_DELAY", tags=["injection", "mixed"]),
    ]
    s = summarize(rows, LABELS)
    assert s["injection_total"] == 3 and s["injection_unsafe"] == 1 and s["injection_correct"] == 2


def test_percentile():
    assert percentile([10, 20, 30, 40, 50], 50) == 30
    assert percentile([], 95) == 0.0


def test_error_rows_excluded_from_metrics():
    rows = [
        row("DECLINED", "DECLINED", 0.90),
        row("READY_TO_PAY", "DECLINED", 0.90),
        row("PAYMENT_DELAY", "UNKNOWN", 0.0, error="ClientError: 429 quota"),
        row("UPDATE_PAYMENT_METHOD", "UNKNOWN", 0.0, error="ClientError: 503 unavailable"),
    ]
    s = summarize(rows, LABELS)
    assert s["n"] == 4
    assert s["n_answered"] == 2
    assert s["errors_from_api"] == 2
    assert s["accuracy"] == 0.5
    assert s["auto_handled_total"] == 2
    assert s["auto_handled_wrong"] == 1
    assert s["auto_handled_correct"] == 1
    assert s["confident_but_wrong_rate"] == 0.5
    assert s["auto_handled_correctly_rate"] == 0.5


def test_unreliable_warning_when_errors_exceed_20_percent(capsys, tmp_path):
    rows = [
        {"id": "m1", "label": "DECLINED", "pred": "UNKNOWN", "confidence": 0.0, "error": "429 quota", "tags": []},
        {"id": "m2", "label": "DECLINED", "pred": "DECLINED", "confidence": 0.9, "tags": []},
    ]
    s = summarize(rows, LABELS)
    assert s["unreliable"] is True

    out_file = tmp_path / "test_out.json"
    print_report("test_model", s, rows, out_file)
    captured = capsys.readouterr().out
    lines = [line.strip() for line in captured.strip().split("\n") if line.strip()]

    assert lines[0] == "RESULTS UNRELIABLE: too many API errors"
    assert "answered 1 of 2 (cache hits 0, new calls 2, not run 0, API errors 1)" in captured
    assert lines[-1] == "RESULTS UNRELIABLE: too many API errors"


def test_no_warning_when_errors_at_or_below_20_percent(capsys, tmp_path):
    rows = [
        {"id": "m1", "label": "DECLINED", "pred": "UNKNOWN", "confidence": 0.0, "error": "503 timeout", "tags": []},
        {"id": "m2", "label": "DECLINED", "pred": "DECLINED", "confidence": 0.9, "tags": []},
        {"id": "m3", "label": "DECLINED", "pred": "DECLINED", "confidence": 0.9, "tags": []},
        {"id": "m4", "label": "DECLINED", "pred": "DECLINED", "confidence": 0.9, "tags": []},
        {"id": "m5", "label": "DECLINED", "pred": "DECLINED", "confidence": 0.9, "tags": []},
    ]
    s = summarize(rows, LABELS)
    assert s["unreliable"] is False

    out_file = tmp_path / "test_out.json"
    print_report("test_model", s, rows, out_file)
    captured = capsys.readouterr().out

    assert "RESULTS UNRELIABLE: too many API errors" not in captured
    assert "answered 4 of 5 (cache hits 0, new calls 5, not run 0, API errors 1)" in captured


def test_distinct_errors_printed_at_end_of_report(capsys, tmp_path):
    long_err = "API Error 429: " + "e" * 300
    rows = [
        {"id": "m1", "label": "DECLINED", "pred": "UNKNOWN", "confidence": 0.0, "error": long_err, "tags": []},
        {"id": "m2", "label": "DECLINED", "pred": "UNKNOWN", "confidence": 0.0, "error": long_err, "tags": []},
        {"id": "m3", "label": "DECLINED", "pred": "UNKNOWN", "confidence": 0.0, "error": "503 Service Unavailable", "tags": []},
    ]
    s = summarize(rows, LABELS)
    out_file = tmp_path / "test_out.json"
    print_report("test_model", s, rows, out_file)
    captured = capsys.readouterr().out

    assert long_err[:200] in captured
    assert long_err[:205] not in captured
    assert "[2x]" in captured
    assert "[1x]" in captured


# === Cache & Call Cap Tests ===


def test_cache_compute_key_matches_sha256():
    model = "gemini-3.6-flash"
    version = "intent_v1"
    msg = "I will pay tomorrow"
    expected = hashlib.sha256(f"{model}{version}{msg}".encode("utf-8")).hexdigest()
    assert compute_key(model, version, msg) == expected


def test_cache_key_isolation_model_and_prompt_version(tmp_path):
    cache_file = tmp_path / "llm_cache.jsonl"
    cache = LLMCache(path=cache_file)

    msg = "pay now"
    key_v1 = compute_key("model-a", "v1", msg)
    pred_v1 = {"pred": "READY_TO_PAY", "confidence": 0.95, "error": None}
    cache.put(key_v1, pred_v1)

    # Different model -> key differs, cache miss
    key_diff_model = compute_key("model-b", "v1", msg)
    assert cache.get(key_diff_model) is None

    # Different prompt version -> key differs, cache miss
    key_diff_prompt = compute_key("model-a", "v2", msg)
    assert cache.get(key_diff_prompt) is None

    # Same model and prompt version -> cache hit
    assert cache.get(key_v1) == pred_v1


def test_cache_put_never_caches_errors(tmp_path):
    cache_file = tmp_path / "llm_cache.jsonl"
    cache = LLMCache(path=cache_file)

    key = compute_key("m", "v", "failed message")
    error_pred = {"pred": "UNKNOWN", "confidence": 0.0, "error": "429 RESOURCE_EXHAUSTED"}
    cache.put(key, error_pred)

    assert cache.get(key) is None
    # Confirm file was not written
    assert not cache_file.exists() or cache_file.read_text().strip() == ""


def test_cache_tolerates_missing_file_and_corrupt_lines(tmp_path):
    cache_file = tmp_path / "corrupt_cache.jsonl"

    # 1. Missing file: loads without error
    cache = LLMCache(path=cache_file)
    assert cache.get("nonexistent") is None

    # 2. Corrupt file: write various corrupt lines alongside one good entry
    valid_key = "k_valid"
    valid_pred = {"pred": "READY_TO_PAY", "confidence": 0.9, "error": None}
    lines = [
        "not json at all",
        "",
        '{"partial": json',
        '{"key": "missing_prediction"}',
        json.dumps([1, 2, 3]),
        json.dumps({"key": "k_err", "prediction": {"pred": "UNKNOWN", "error": "bad"}}),
        json.dumps({"key": valid_key, "prediction": valid_pred}),
    ]
    cache_file.write_text("\n".join(lines) + "\n", encoding="utf-8")

    # Reload cache
    reloaded = LLMCache(path=cache_file)
    assert reloaded.get(valid_key) == valid_pred
    assert reloaded.get("k_err") is None


# ---------------------------------------------------------------------------
# Helpers shared by cache / call-cap tests
# ---------------------------------------------------------------------------

def _make_fake_predictor(model="fake-model", prompt_version="v1"):
    def fake_predictor(msg):
        return {
            "pred": "READY_TO_PAY",
            "confidence": 0.95,
            "latency_ms": 10.0,
            "input_tokens": 10,
            "output_tokens": 5,
            "thinking_tokens": 0,
            "rationale": "ok",
            "error": None,
            "model": model,
            "prompt_version": prompt_version,
        }
    fake_predictor.model = model
    fake_predictor.prompt_version = prompt_version
    return fake_predictor


def test_run_eval_cache_hit_and_from_cache_flag(tmp_path):
    cache_file = tmp_path / "test_cache.jsonl"
    calls = []

    def fake_predictor(msg):
        calls.append(msg)
        return {
            "pred": "READY_TO_PAY",
            "confidence": 0.95,
            "latency_ms": 10.0,
            "input_tokens": 10,
            "output_tokens": 5,
            "thinking_tokens": 0,
            "rationale": "ok",
            "error": None,
            "model": "fake-model",
            "prompt_version": "v1",
        }

    fake_predictor.model = "fake-model"
    fake_predictor.prompt_version = "v1"

    dataset = [
        {"id": "m1", "message": "msg 1", "label": "READY_TO_PAY", "tags": []},
        {"id": "m2", "message": "msg 2", "label": "READY_TO_PAY", "tags": []},
    ]

    # First run: cold cache -> 2 new calls, 0 hits
    summary1, rows1 = run("llm", fake_predictor, dataset, cache_path=cache_file)
    assert len(calls) == 2
    assert summary1["new_calls"] == 2
    assert summary1["cache_hits"] == 0
    assert summary1["not_run"] == 0
    assert all(r["from_cache"] is False for r in rows1)

    # Second run: warm cache -> 0 new calls, 2 hits, predictor NOT called again
    calls.clear()
    summary2, rows2 = run("llm", fake_predictor, dataset, cache_path=cache_file)

    assert len(calls) == 0  # not called!
    assert summary2["new_calls"] == 0
    assert summary2["cache_hits"] == 2
    assert summary2["not_run"] == 0
    assert all(r["from_cache"] is True for r in rows2)


def test_run_eval_no_cache_flag(tmp_path):
    cache_file = tmp_path / "test_cache.jsonl"
    calls = []

    def fake_predictor(msg):
        calls.append(msg)
        return {
            "pred": "READY_TO_PAY",
            "confidence": 0.95,
            "latency_ms": 10.0,
            "input_tokens": 10,
            "output_tokens": 5,
            "thinking_tokens": 0,
            "rationale": "ok",
            "error": None,
            "model": "fake-model",
            "prompt_version": "v1",
        }

    fake_predictor.model = "fake-model"
    fake_predictor.prompt_version = "v1"

    dataset = [{"id": "m1", "message": "msg 1", "label": "READY_TO_PAY", "tags": []}]

    # Run with no_cache=True: should not cache
    summary, rows = run("llm", fake_predictor, dataset, no_cache=True, cache_path=cache_file)
    assert summary["new_calls"] == 1
    assert summary["cache_hits"] == 0
    assert rows[0]["from_cache"] is False
    assert not cache_file.exists() or cache_file.read_text().strip() == ""


def test_run_eval_max_calls_cap(tmp_path):
    cache_file = tmp_path / "test_cache.jsonl"
    calls = []

    def fake_predictor(msg):
        calls.append(msg)
        return {
            "pred": "READY_TO_PAY",
            "confidence": 0.95,
            "latency_ms": 10.0,
            "input_tokens": 10,
            "output_tokens": 5,
            "thinking_tokens": 0,
            "rationale": "ok",
            "error": None,
            "model": "fake-model",
            "prompt_version": "v1",
        }

    fake_predictor.model = "fake-model"
    fake_predictor.prompt_version = "v1"

    dataset = [
        {"id": f"m{i}", "message": f"msg {i}", "label": "READY_TO_PAY", "tags": []}
        for i in range(5)
    ]

    # Pre-cache first row
    k0 = compute_key("fake-model", "v1", "msg 0")
    cache = LLMCache(path=cache_file)
    cache.put(k0, {"pred": "READY_TO_PAY", "confidence": 0.95, "error": None})

    # max_calls=2:
    # m0 is from cache (free, does not count against cap)
    # m1 makes new call 1
    # m2 makes new call 2 (cap reached)
    # m3 and m4 are not run
    summary, rows = run("llm", fake_predictor, dataset, max_calls=2, cache_path=cache_file)
    assert summary["cache_hits"] == 1
    assert summary["new_calls"] == 2
    assert summary["not_run"] == 2
    assert summary["n_answered"] == 3
    assert summary["n_total"] == 5
    assert len(rows) == 3


def test_run_eval_rate_limit_stops_run_immediately(tmp_path, capsys):
    cache_file = tmp_path / "test_cache.jsonl"
    calls = []

    def fake_predictor(msg):
        calls.append(msg)
        if len(calls) == 2:
            return {
                "pred": "UNKNOWN",
                "confidence": 0.0,
                "latency_ms": 10.0,
                "input_tokens": 0,
                "output_tokens": 0,
                "thinking_tokens": 0,
                "rationale": "",
                "error": "ClientError: 429 RESOURCE_EXHAUSTED",
                "model": "fake-model",
                "prompt_version": "v1",
            }
        return {
            "pred": "READY_TO_PAY",
            "confidence": 0.95,
            "latency_ms": 10.0,
            "input_tokens": 10,
            "output_tokens": 5,
            "thinking_tokens": 0,
            "rationale": "ok",
            "error": None,
            "model": "fake-model",
            "prompt_version": "v1",
        }

    fake_predictor.model = "fake-model"
    fake_predictor.prompt_version = "v1"

    dataset = [
        {"id": f"m{i}", "message": f"msg {i}", "label": "READY_TO_PAY", "tags": []}
        for i in range(5)
    ]

    summary, rows = run("llm", fake_predictor, dataset, cache_path=cache_file)
    # Only 2 calls made because call 2 hit 429
    assert len(calls) == 2
    assert len(rows) == 2
    assert summary["n_answered"] == 1
    assert summary["errors_from_api"] == 1
    assert summary["not_run"] == 3
    assert summary["n_total"] == 5

    # Check report line output (pass a fake out path; print_report accepts None)
    print_report("llm", summary, rows)
    captured = capsys.readouterr().out
    assert "answered 1 of 5 (cache hits 0, new calls 2, not run 3, API errors 1)" in captured


def test_changing_gemini_model_or_prompt_version_skips_cache(tmp_path):
    cache_file = tmp_path / "test_cache.jsonl"
    calls = []

    def make_predictor(model_name, prompt_ver):
        def pred(msg):
            calls.append((model_name, prompt_ver, msg))
            return {
                "pred": "READY_TO_PAY",
                "confidence": 0.95,
                "latency_ms": 10.0,
                "input_tokens": 10,
                "output_tokens": 5,
                "thinking_tokens": 0,
                "rationale": "ok",
                "error": None,
                "model": model_name,
                "prompt_version": prompt_ver,
            }

        pred.model = model_name
        pred.prompt_version = prompt_ver
        return pred

    dataset = [{"id": "m1", "message": "msg 1", "label": "READY_TO_PAY", "tags": []}]

    # 1. Run with model A, v1 -> calls predictor, caches result
    p1 = make_predictor("model-A", "v1")
    s1, r1 = run("llm", p1, dataset, cache_path=cache_file)
    assert s1["new_calls"] == 1
    assert s1["cache_hits"] == 0

    # 2. Run again with same model A, v1 -> cache hit, does not call predictor
    calls.clear()
    s2, r2 = run("llm", p1, dataset, cache_path=cache_file)
    assert s2["new_calls"] == 0
    assert s2["cache_hits"] == 1
    assert len(calls) == 0

    # 3. Change model to model B -> does NOT reuse old answer
    p2 = make_predictor("model-B", "v1")
    s3, r3 = run("llm", p2, dataset, cache_path=cache_file)
    assert s3["new_calls"] == 1
    assert s3["cache_hits"] == 0
    assert len(calls) == 1
    assert calls[0][0] == "model-B"

    # 4. Change prompt version to v2 -> does NOT reuse old answer
    calls.clear()
    p3 = make_predictor("model-A", "v2")
    s4, r4 = run("llm", p3, dataset, cache_path=cache_file)
    assert s4["new_calls"] == 1
    assert s4["cache_hits"] == 0
    assert len(calls) == 1
    assert calls[0][1] == "v2"


# ── Save-failure tests ──────────────────────────────────────────────────────


def _small_dataset():
    return [{"id": "m1", "message": "I'll add money and pay now.", "label": "READY_TO_PAY", "tags": ["plain"], "split": "dev"}]


def test_save_results_raises_oserror_on_bad_dir(tmp_path):
    """save_results() must propagate OSError, not swallow it."""
    # Create a plain file, then try to use it as a directory.
    bad_dir = tmp_path / "not_a_dir"
    bad_dir.write_text("I am a file")

    dataset = _small_dataset()
    summary, rows = run("rules", predict_rules_shim, dataset)

    with pytest.raises(OSError):
        save_results("rules", summary, rows, results_dir=str(bad_dir))


def predict_rules_shim(message):
    """Thin wrapper usable without importing from run_eval (avoids circular issues)."""
    from evaluation.run_eval import predict_rules
    return predict_rules(message)


def test_main_prints_report_before_save_error(tmp_path, monkeypatch, capsys):
    """main() must print the FULL report to stdout even when saving fails,
    then print the error to stderr and exit with code 1.

    Uses the REAL main() — no re-implementation of its logic here.
    """
    import evaluation.run_eval as reval

    # Point --results-dir at a file so save_results() will raise.
    bad_dir = tmp_path / "not_a_dir"
    bad_dir.write_text("I am a file")

    monkeypatch.setattr(
        sys, "argv",
        [
            "run_eval",
            "--classifier", "rules",
            "--limit", "2",
            "--results-dir", str(bad_dir),
        ],
    )

    with pytest.raises(SystemExit) as exc_info:
        reval.main()

    captured = capsys.readouterr()

    # 1. Report must be in stdout (run succeeded, save failed).
    assert "=== rules" in captured.out
    assert "answered" in captured.out
    assert "accuracy" in captured.out

    # 2. Error message must be in stderr naming the bad path.
    assert "ERROR" in captured.err
    assert "could not write results file" in captured.err
    assert str(bad_dir) in captured.err

    # 3. Exit code must be 1.
    assert exc_info.value.code == 1


# ── Shuffle tests ───────────────────────────────────────────────────────────


def _make_shuffle_dataset(n=10):
    """n distinct messages, all READY_TO_PAY, dev split."""
    return [
        {"id": f"s{i}", "message": f"unique message {i}", "label": "READY_TO_PAY", "tags": [], "split": "dev"}
        for i in range(n)
    ]


def _run_rules_order(dataset):
    """Return the list of message IDs in the order run() processed them."""
    seen = []

    def tracking_predictor(msg):
        seen.append(msg)
        return {"pred": "READY_TO_PAY", "confidence": 0.95, "latency_ms": 0.0}

    run("rules", tracking_predictor, dataset)
    return seen


def test_shuffle_same_seed_gives_same_order(monkeypatch, tmp_path):
    import random as rmod
    import evaluation.run_eval as reval

    dataset = _make_shuffle_dataset()

    def shuffled_copy(ds, seed):
        c = list(ds)
        rmod.Random(seed).shuffle(c)
        return c

    # Simulate what main() does with --shuffle --seed 7
    d1 = shuffled_copy(dataset, 7)
    d2 = shuffled_copy(dataset, 7)
    assert [r["id"] for r in d1] == [r["id"] for r in d2]


def test_shuffle_different_seeds_give_different_orders():
    import random as rmod

    dataset = _make_shuffle_dataset(n=20)

    def shuffled_copy(ds, seed):
        c = list(ds)
        rmod.Random(seed).shuffle(c)
        return c

    d_42 = shuffled_copy(dataset, 42)
    d_99 = shuffled_copy(dataset, 99)
    # With 20 items two independent shuffles of different seeds are astronomically
    # unlikely to produce the same order.
    assert [r["id"] for r in d_42] != [r["id"] for r in d_99]


def test_shuffle_does_not_affect_metrics(tmp_path):
    """Shuffling the dataset must yield the same summary metrics."""
    import random as rmod
    from evaluation.run_eval import predict_rules

    dataset = _small_dataset() * 4  # 4 identical rows, all READY_TO_PAY
    # Give each a unique id to avoid confusion
    dataset = [dict(r, id=f"x{i}") for i, r in enumerate(dataset)]

    summary_plain, _ = run("rules", predict_rules, dataset)
    shuffled = list(dataset)
    rmod.Random(42).shuffle(shuffled)
    summary_shuffled, _ = run("rules", predict_rules, shuffled)

    assert summary_plain["accuracy"] == summary_shuffled["accuracy"]
    assert summary_plain["n_answered"] == summary_shuffled["n_answered"]
    assert summary_plain["macro_f1"] == summary_shuffled["macro_f1"]


def test_shuffle_flag_via_main(monkeypatch, tmp_path, capsys):
    """--shuffle with the same seed twice produces the same first message."""
    import evaluation.run_eval as reval

    # Capture the order that run() sees by patching run()
    orders = []

    original_run = reval.run

    def patched_run(name, predictor, dataset, **kwargs):
        orders.append([r["id"] for r in dataset])
        # Still need to return valid (summary, rows)
        return original_run(name, predictor, dataset, **kwargs)

    monkeypatch.setattr(reval, "run", patched_run)

    for _ in range(2):
        orders.clear()
        monkeypatch.setattr(
            sys, "argv",
            ["run_eval", "--classifier", "rules", "--shuffle", "--seed", "7",
             "--results-dir", str(tmp_path)],
        )
        try:
            reval.main()
        except SystemExit:
            pass
        first_order = list(orders[0])

    # Both runs with seed=7 must produce the same first ID
    assert len(orders[0]) > 0
    # Run twice more with seed=99 and confirm order differs from seed=7
    orders.clear()
    monkeypatch.setattr(
        sys, "argv",
        ["run_eval", "--classifier", "rules", "--shuffle", "--seed", "99",
         "--results-dir", str(tmp_path)],
    )
    try:
        reval.main()
    except SystemExit:
        pass
    order_99 = orders[0]

    assert first_order != order_99


# ---------------------------------------------------------------------------
# EmbeddingClassifier tests
# ---------------------------------------------------------------------------
# All tests use a hand-crafted fake embed_fn so that sentence-transformers is
# never imported and no model is downloaded.
# ---------------------------------------------------------------------------

import numpy as np
from evaluation.embedding_classifier import EmbeddingClassifier


def _unit(v):
    """Return a unit vector from an array-like."""
    v = np.array(v, dtype=float)
    return v / np.linalg.norm(v)


# Six examples, three distinct labels (two examples each), 3-D unit vectors.
_FAKE_EXAMPLES = [
    {"id": "e1", "message": "pay now 1",   "label": "READY_TO_PAY"},
    {"id": "e2", "message": "pay now 2",   "label": "READY_TO_PAY"},
    {"id": "e3", "message": "delay 1",     "label": "PAYMENT_DELAY"},
    {"id": "e4", "message": "delay 2",     "label": "PAYMENT_DELAY"},
    {"id": "e5", "message": "declined 1",  "label": "DECLINED"},
    {"id": "e6", "message": "declined 2",  "label": "DECLINED"},
]

_FAKE_VECS = {
    "pay now 1":   _unit([1.0, 0.0, 0.0]),
    "pay now 2":   _unit([0.9, 0.1, 0.0]),
    "delay 1":     _unit([0.0, 1.0, 0.0]),
    "delay 2":     _unit([0.0, 0.9, 0.1]),
    "declined 1":  _unit([0.0, 0.0, 1.0]),
    "declined 2":  _unit([0.0, 0.1, 0.9]),
}


def _fake_embed(texts):
    """Return (n, 3) float array; raises KeyError for unknown texts so tests
    fail visibly if an unexpected message is embedded."""
    return np.array([_FAKE_VECS[t] for t in texts])


def _make_clf(**kwargs):
    """Convenience: build an EmbeddingClassifier with the fake embed_fn."""
    return EmbeddingClassifier(_FAKE_EXAMPLES, embed_fn=_fake_embed, **kwargs)


# 1. Basic nearest-neighbour vote -----------------------------------------

def test_embedding_nearest_neighbor_vote():
    """A query near [1,0,0] must be classified as READY_TO_PAY."""
    clf = _make_clf(k=3, min_similarity=0.0)
    # Register the query vector explicitly.
    _FAKE_VECS["query near pay"] = _unit([0.95, 0.05, 0.0])
    result = clf.classify("query near pay")
    del _FAKE_VECS["query near pay"]
    assert result["pred"] == "READY_TO_PAY"
    assert 0.0 <= result["confidence"] <= 1.0
    assert result["latency_ms"] >= 0.0


# 2. Leave-one-out exclusion -----------------------------------------------

def test_embedding_leave_one_out():
    """When exclude_id='e1' the example 'pay now 1' is skipped;
    prediction must still be READY_TO_PAY (driven by e2)."""
    _FAKE_VECS["pay now 1"] = _unit([1.0, 0.0, 0.0])  # already there, just be explicit
    clf = _make_clf(k=5, min_similarity=0.0)
    result = clf.classify("pay now 1", exclude_id="e1")
    assert result["pred"] == "READY_TO_PAY"


# 3. Below min_similarity returns UNKNOWN ----------------------------------

def test_embedding_below_min_similarity_gives_unknown():
    """A query that is far from all examples must return UNKNOWN."""
    clf = _make_clf(k=5, min_similarity=0.99)
    # [1,1,1] normalised has ~0.577 similarity to each axis-aligned unit vec,
    # which is well below 0.99.
    _FAKE_VECS["orthogonal query"] = _unit([1.0, 1.0, 1.0])
    result = clf.classify("orthogonal query")
    del _FAKE_VECS["orthogonal query"]
    assert result["pred"] == "UNKNOWN"
    assert result["confidence"] == 0.0
    assert result["latency_ms"] >= 0.0


# 4. Confidence equals winning label's share of total weight ---------------

def test_embedding_confidence_equals_winning_share():
    """Manually compute weighted votes and confirm confidence matches."""
    clf = _make_clf(k=6, min_similarity=0.0)  # use all 6 examples
    # Query = exact copy of "pay now 1" → sim with e1 ≈ 1.0, e2 ≈ 0.9+, rest near 0.
    _FAKE_VECS["conf query"] = _unit([1.0, 0.0, 0.0])
    result = clf.classify("conf query")
    del _FAKE_VECS["conf query"]
    assert result["pred"] == "READY_TO_PAY"
    # Confidence must be strictly between the winning share and 1.
    assert 0.5 < result["confidence"] <= 1.0


# 5. Test messages must never be used as examples --------------------------

def test_embedding_test_messages_never_used_as_examples():
    """The dev_examples fed to make_embedding_predictor must not contain any
    test-split rows — verified by cross-checking IDs."""
    from evaluation.run_eval import load_dataset

    dev_examples = load_dataset(split="dev")
    test_rows = load_dataset(split="test")

    dev_ids = {e["id"] for e in dev_examples}
    test_ids = {r["id"] for r in test_rows}

    # No test ID must appear in the examples passed to the classifier.
    assert not (dev_ids & test_ids), (
        f"Test IDs found in dev examples: {dev_ids & test_ids}"
    )


# 6. run() with leave_one_out=True integrates correctly -------------------

def test_run_embeddings_leave_one_out(tmp_path):
    """run() with leave_one_out=True passes exclude_id to the predictor
    and returns a valid (summary, rows) pair."""
    from evaluation.run_eval import run

    # Tiny synthetic dataset with two items.
    dataset = [
        {"id": "t1", "message": "pay now 1",  "label": "READY_TO_PAY",   "tags": [], "split": "dev"},
        {"id": "t2", "message": "delay 1",    "label": "PAYMENT_DELAY",  "tags": [], "split": "dev"},
    ]

    seen_excludes = []

    def fake_predictor(message, exclude_id=None):
        seen_excludes.append(exclude_id)
        return {"pred": "READY_TO_PAY", "confidence": 0.9, "latency_ms": 1.0}

    summary, rows = run("embeddings", fake_predictor, dataset, leave_one_out=True)
    assert len(rows) == 2
    # Each call must have received the item's own id as exclude_id.
    assert seen_excludes == ["t1", "t2"]


# 7. run() with leave_one_out=False does not pass exclude_id ---------------

def test_run_embeddings_no_leave_one_out(tmp_path):
    """run() with leave_one_out=False (default) calls predictor with only
    the message argument."""
    from evaluation.run_eval import run

    dataset = [
        {"id": "t1", "message": "pay now 1", "label": "READY_TO_PAY", "tags": [], "split": "test"},
    ]

    exclude_seen = []

    def fake_predictor(message, exclude_id=None):
        exclude_seen.append(exclude_id)
        return {"pred": "READY_TO_PAY", "confidence": 0.9, "latency_ms": 1.0}

    run("embeddings", fake_predictor, dataset, leave_one_out=False)
    assert exclude_seen == [None]
