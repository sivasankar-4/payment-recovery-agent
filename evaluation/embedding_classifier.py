"""Embeddings-based k-NN intent classifier (experimental baseline).

This module is kept outside app/ and is never imported by the production
webhook or policy.  sentence-transformers is imported lazily so the rest of
the project (and the test suite) works without that heavy dependency.
"""
import os
import time

import numpy as np

DEFAULT_EMBEDDING_MODEL = "paraphrase-multilingual-MiniLM-L12-v2"


class EmbeddingClassifier:
    """k-NN classifier using cosine-similarity over sentence embeddings.

    Parameters
    ----------
    examples : list of dict
        Each dict must have keys ``id``, ``message``, and ``label``.
    embed_fn : callable(list[str]) -> array-like, optional
        Takes a list of strings and returns a 2-D array of shape
        ``(len(texts), dim)``.  If *None* the real sentence-transformers
        model is loaded lazily on first use.
    k : int
        Number of nearest neighbours to consider (default 5).
    min_similarity : float
        If the best cosine similarity among the top-k is below this
        threshold the prediction is ``UNKNOWN`` with confidence 0.0.
    """

    def __init__(self, examples, embed_fn=None, k=5, min_similarity=0.35):
        self._examples = list(examples)
        self._k = k
        self._min_similarity = min_similarity
        self._embed_fn = embed_fn
        self._example_vecs = None  # computed lazily on first classify()

    # ------------------------------------------------------------------
    # Private helpers
    # ------------------------------------------------------------------

    def _get_embed_fn(self):
        """Return the embedding callable, loading the real model if needed."""
        if self._embed_fn is not None:
            return self._embed_fn
        # Lazy import — only executed when no embed_fn is provided.
        from sentence_transformers import SentenceTransformer  # noqa: PLC0415

        model_name = os.getenv("EMBEDDING_MODEL", DEFAULT_EMBEDDING_MODEL)
        model = SentenceTransformer(model_name)
        # Cache the bound method so we only load once.
        self._embed_fn = lambda texts: model.encode(texts, normalize_embeddings=True)
        return self._embed_fn

    @staticmethod
    def _normalize(vecs):
        """Row-normalize a 2-D float array in place and return it."""
        norms = np.linalg.norm(vecs, axis=1, keepdims=True)
        norms = np.where(norms == 0, 1.0, norms)
        return vecs / norms

    def _ensure_example_vecs(self):
        """Embed all examples once and cache the unit-normalised matrix."""
        if self._example_vecs is None:
            fn = self._get_embed_fn()
            vecs = np.array(
                fn([e["message"] for e in self._examples]), dtype=float
            )
            self._example_vecs = self._normalize(vecs)
        return self._example_vecs

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    def classify(self, message, exclude_id=None):
        """Classify *message* and return a prediction dict.

        Returns
        -------
        dict with keys:
            ``pred``          – predicted label string
            ``confidence``    – winning label's share of total neighbour weight
            ``latency_ms``    – wall-clock time in milliseconds

        When the best similarity is below *min_similarity* the method returns
        ``{"pred": "UNKNOWN", "confidence": 0.0, "latency_ms": ...}``.

        Parameters
        ----------
        message : str
            The text to classify.
        exclude_id : str, optional
            If provided, the example whose ``id`` matches this value is
            skipped when building the candidate list (leave-one-out for dev).
        """
        start = time.perf_counter()

        fn = self._get_embed_fn()
        q = np.array(fn([message])[0], dtype=float)
        norm = np.linalg.norm(q)
        if norm > 0:
            q = q / norm

        example_vecs = self._ensure_example_vecs()
        sims = example_vecs @ q  # shape (n_examples,)

        # Build candidate list, excluding the message itself when requested.
        candidates = [
            (float(sims[i]), self._examples[i])
            for i in range(len(self._examples))
            if exclude_id is None or self._examples[i]["id"] != exclude_id
        ]

        if not candidates:
            latency_ms = (time.perf_counter() - start) * 1000
            return {"pred": "UNKNOWN", "confidence": 0.0, "latency_ms": latency_ms}

        # Sort descending by similarity and take top-k.
        candidates.sort(key=lambda x: x[0], reverse=True)
        top_k = candidates[: self._k]

        best_sim = top_k[0][0]
        latency_ms = (time.perf_counter() - start) * 1000

        if best_sim < self._min_similarity:
            return {"pred": "UNKNOWN", "confidence": 0.0, "latency_ms": latency_ms}

        # Similarity-weighted vote per label.
        weights: dict[str, float] = {}
        total = 0.0
        for sim, ex in top_k:
            w = max(sim, 0.0)
            label = ex["label"]
            weights[label] = weights.get(label, 0.0) + w
            total += w

        if total == 0.0:
            return {"pred": "UNKNOWN", "confidence": 0.0, "latency_ms": latency_ms}

        best_label = max(weights, key=weights.__getitem__)
        confidence = weights[best_label] / total

        return {"pred": best_label, "confidence": confidence, "latency_ms": latency_ms}
