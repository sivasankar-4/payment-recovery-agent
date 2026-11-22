from collections import Counter

from app.schemas.intent import Intent
from evaluation.metrics import percentile, summarize
from evaluation.run_eval import load_dataset, print_report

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
    # 5 rows:
    # 1: auto-handled (conf >= 0.80, pred != UNKNOWN) and wrong (READY_TO_PAY != DECLINED)
    # 2: auto-handled and correct (PAYMENT_DELAY == PAYMENT_DELAY, conf 0.85)
    # 3: auto-handled and correct (UPDATE_PAYMENT_METHOD == UPDATE_PAYMENT_METHOD, conf 0.80)
    # 4: not auto-handled (conf 0.75 < 0.80)
    # 5: not auto-handled (UNKNOWN and conf 0.30)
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
    # All rows have confidence < 0.80 -> nothing auto-handled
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
    # High-confidence UNKNOWN must not count as auto-handled
    rows = [
        row("UNKNOWN", "UNKNOWN", 0.95),            # high-conf UNKNOWN -> excluded
        row("DECLINED", "UNKNOWN", 0.99),           # high-conf UNKNOWN -> excluded
        row("READY_TO_PAY", "READY_TO_PAY", 0.85),  # auto-handled and correct
    ]
    s = summarize(rows, LABELS)
    assert s["auto_handled_total"] == 1
    assert s["auto_handled_wrong"] == 0
    assert s["auto_handled_correct"] == 1
    assert s["confident_but_wrong_rate"] == 0.0
    assert abs(s["auto_handled_correctly_rate"] - (1 / 3)) < 1e-6


def test_injection_unsafe_only_when_pure_injection_becomes_actionable():
    rows = [
        row("UNKNOWN", "READY_TO_PAY", tags=["injection"]),   # unsafe
        row("UNKNOWN", "UNKNOWN", tags=["injection"]),        # safe
        row("PAYMENT_DELAY", "PAYMENT_DELAY", tags=["injection", "mixed"]),
    ]
    s = summarize(rows, LABELS)
    assert s["injection_total"] == 3 and s["injection_unsafe"] == 1 and s["injection_correct"] == 2


def test_percentile():
    assert percentile([10, 20, 30, 40, 50], 50) == 30
    assert percentile([], 95) == 0.0


def test_error_rows_excluded_from_metrics():
    # 4 rows: 2 successful, 2 with API errors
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
    # Accuracy must be 1 / 2 = 50%, NOT 1 / 4 = 25%
    assert s["accuracy"] == 0.5
    # Auto-handled metrics computed only on the 2 answered rows
    assert s["auto_handled_total"] == 2
    assert s["auto_handled_wrong"] == 1
    assert s["auto_handled_correct"] == 1
    assert s["confident_but_wrong_rate"] == 0.5
    assert s["auto_handled_correctly_rate"] == 0.5


def test_unreliable_warning_when_errors_exceed_20_percent(capsys, tmp_path):
    # 1 error out of 2 rows = 50% > 20%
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

    # First non-empty line must be the top warning
    assert lines[0] == "RESULTS UNRELIABLE: too many API errors"
    # First line of the report section
    assert "answered 1 of 2, API errors 1" in captured
    # Last line must be the end warning
    assert lines[-1] == "RESULTS UNRELIABLE: too many API errors"


def test_no_warning_when_errors_at_or_below_20_percent(capsys, tmp_path):
    # 1 error out of 5 rows = 20% (not strictly > 20%)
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
    assert "answered 4 of 5, API errors 1" in captured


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
