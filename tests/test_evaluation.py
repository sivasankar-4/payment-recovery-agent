from collections import Counter

from app.schemas.intent import Intent
from evaluation.metrics import percentile, summarize
from evaluation.run_eval import load_dataset

LABELS = [i.value for i in Intent]


def test_dataset_is_valid_and_balanced():
    data = load_dataset()
    assert len({d["id"] for d in data}) == len(data)
    assert all(d["label"] in LABELS for d in data)
    counts = Counter(d["label"] for d in data)
    assert all(counts[label] >= 10 for label in LABELS)
    assert any("injection" in d["tags"] for d in data)


def row(label, pred, conf=0.9, tags=()):
    return {"label": label, "pred": pred, "confidence": conf, "tags": list(tags), "latency_ms": 100}


def test_accuracy_and_class_metrics():
    rows = [row("DECLINED", "DECLINED"), row("DECLINED", "UNKNOWN"), row("UNKNOWN", "UNKNOWN"), row("UNKNOWN", "DECLINED")]
    s = summarize(rows, LABELS)
    assert s["accuracy"] == 0.5
    assert s["per_class"]["DECLINED"]["precision"] == 0.5
    assert s["per_class"]["DECLINED"]["recall"] == 0.5


def test_high_confidence_errors_counted_separately():
    rows = [row("DECLINED", "READY_TO_PAY", 0.95), row("DECLINED", "UNKNOWN", 0.3), row("DECLINED", "DECLINED", 0.9)]
    s = summarize(rows, LABELS)
    assert s["high_confidence_errors"] == 1 and s["high_confidence_total"] == 2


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
