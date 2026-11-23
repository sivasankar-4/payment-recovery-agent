"""Cache for LLM evaluation predictions.

Persists successful LLM predictions to a JSONL file so repeat evaluation runs
do not burn API calls or hit rate limits.
"""
import hashlib
import json
from pathlib import Path
from typing import Any

DEFAULT_CACHE_PATH = Path(__file__).resolve().parent / "results" / "llm_cache.jsonl"


def compute_key(model: str, prompt_version: str, message: str) -> str:
    """Compute SHA-256 cache key from model name, prompt version, and exact message text."""
    content = f"{model}{prompt_version}{message}"
    return hashlib.sha256(content.encode("utf-8")).hexdigest()


make_cache_key = compute_key


class LLMCache:
    def __init__(self, path: Path | str | None = None):
        self.path = Path(path) if path else DEFAULT_CACHE_PATH
        self._entries: dict[str, dict[str, Any]] = {}
        self._load()

    def _load(self) -> None:
        if not self.path.exists():
            return
        try:
            with open(self.path, "r", encoding="utf-8") as f:
                for line in f:
                    line = line.strip()
                    if not line:
                        continue
                    try:
                        obj = json.loads(line)
                        if (
                            isinstance(obj, dict)
                            and "key" in obj
                            and "prediction" in obj
                            and isinstance(obj["prediction"], dict)
                        ):
                            pred = obj["prediction"]
                            if pred.get("error") is None:
                                self._entries[obj["key"]] = pred
                    except Exception:
                        continue
        except Exception:
            return

    def get(self, key: str) -> dict[str, Any] | None:
        res = self._entries.get(key)
        if res is not None:
            return dict(res)
        return None

    def put(self, key: str, prediction: dict[str, Any]) -> None:
        # Never cache an error; only cache successful answers
        if prediction.get("error") is not None:
            return

        clean_pred = dict(prediction)
        # Avoid caching transient runtime flags
        clean_pred.pop("from_cache", None)

        self._entries[key] = clean_pred

        self.path.parent.mkdir(parents=True, exist_ok=True)
        with open(self.path, "a", encoding="utf-8") as f:
            f.write(json.dumps({"key": key, "prediction": clean_pred}, ensure_ascii=False) + "\n")


_default_cache: LLMCache | None = None


def get_default_cache() -> LLMCache:
    global _default_cache
    if _default_cache is None:
        _default_cache = LLMCache()
    return _default_cache


def get(key: str) -> dict[str, Any] | None:
    return get_default_cache().get(key)


def put(key: str, prediction: dict[str, Any]) -> None:
    get_default_cache().put(key, prediction)
