"""Meaning matcher: cosine similarity of sentence embeddings (all-MiniLM-L6-v2, CPU).

The text for each column combines its name, type, description and (for sources) a few example values, so
cryptic names can still be matched through what the data looks like. Embedding runs locally: nothing is sent out.
"""
import threading

from app.matchers.base import ColumnInfo, words

NAME = "meaning"
MODEL_NAME = "sentence-transformers/all-MiniLM-L6-v2"
_COS_LOW, _COS_HIGH = 0.15, 0.75  # cosine range stretched to 0..1 (raw MiniLM cosines of related text sit near 0.3-0.7)

_model = None
_lock = threading.Lock()
_cache: dict[str, list[float]] = {}


def _get_model():
    global _model
    with _lock:
        if _model is None:
            from sentence_transformers import SentenceTransformer

            try:  # prefer the local Hugging Face cache; download only if it is missing
                _model = SentenceTransformer(MODEL_NAME, device="cpu", local_files_only=True)
            except Exception:
                _model = SentenceTransformer(MODEL_NAME, device="cpu")
        return _model


def describe(col: ColumnInfo, max_examples: int = 5) -> str:
    parts = [f"{' '.join(words(col.table))} {' '.join(words(col.name))}", col.data_type]
    if col.description:
        parts.append(col.description)
    if col.samples:
        parts.append("example values: " + ", ".join(col.samples[:max_examples]))
    return ". ".join(parts)


def _embed(texts: list[str]) -> list[list[float]]:
    missing = [t for t in dict.fromkeys(texts) if t not in _cache]
    model = _get_model() if missing else None
    for t in missing:
        # one text per call: a vector must not depend on which other texts happen to share its batch (padding changes
        # the last decimals), otherwise the same column gets slightly different scores, and prompts, from run to run
        _cache[t] = model.encode([t], normalize_embeddings=True, show_progress_bar=False)[0].tolist()
    return [_cache[t] for t in texts]


def scale_cosine(cos: float) -> float:
    return round(min(1.0, max(0.0, (cos - _COS_LOW) / (_COS_HIGH - _COS_LOW))), 4)


class MeaningMatcher:
    name = NAME

    def score(self, target: ColumnInfo, sources: list[ColumnInfo]) -> list[float]:
        if not sources:
            return []
        vecs = _embed([describe(target)] + [describe(s) for s in sources])
        t = vecs[0]
        return [scale_cosine(sum(a * b for a, b in zip(t, v))) for v in vecs[1:]]
