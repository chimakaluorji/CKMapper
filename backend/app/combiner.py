"""Combine matcher scores into one score per candidate and shortlist the top-k."""

TIE_EPS = 0.02  # matcher scores closer than this to the matcher's best count as a tie for "top"


def combine(scores: dict[str, float], weights: dict[str, float]) -> float:
    """Weighted mean over the matchers that are enabled (weight > 0)."""
    total = sum(weights.get(m, 0.0) for m in scores)
    if total <= 0:
        return 0.0
    return round(sum(s * weights.get(m, 0.0) for m, s in scores.items()) / total, 4)


def active_matchers(weights: dict[str, float]) -> list[str]:
    return [m for m, w in weights.items() if w > 0]


def shortlist(per_candidate: list[dict[str, float]], weights: dict[str, float], k: int) -> list[int]:
    """Indices of the top-k candidates by combined score (stable on ties)."""
    combined = [combine(s, weights) for s in per_candidate]
    return sorted(range(len(combined)), key=lambda i: (-combined[i], i))[:k]


def matcher_top_sets(per_candidate: list[dict[str, float]], matchers: list[str]) -> dict[str, set[int]]:
    """For each matcher, the set of candidate indices that tie for its best score."""
    tops: dict[str, set[int]] = {}
    for m in matchers:
        vals = [c[m] for c in per_candidate]
        best = max(vals) if vals else 0.0
        tops[m] = {i for i, v in enumerate(vals) if v >= best - TIE_EPS}
    return tops
