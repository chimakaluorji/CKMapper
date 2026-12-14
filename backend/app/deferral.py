"""Deferral policy: decide whether the agent accepts, rejects or asks the user.

Per global column (top candidate c* after reranking, combined score s):
  - ASK     if the matchers disagree on the top candidate (when the disagreement rule is on)
  - ACCEPT  if s >= tau_high and the matchers agree on c*
  - REJECT  if s <  tau_low
  - ASK     otherwise
Questions are prioritised (keys first, then the least certain) and capped by a per-source budget; questions
beyond the budget are resolved automatically (accept c* if s >= tau_low, else reject) and flagged as such.
"""
from dataclasses import dataclass

from app.combiner import matcher_top_sets

ACCEPT, ASK, REJECT = "accept", "ask", "reject"
AUTO_ACCEPT, AUTO_REJECT = "auto_accept", "auto_reject"  # decided automatically because the question budget ran out


@dataclass
class Decision:
    action: str
    reason: str
    disagreement: bool = False


def matchers_disagree(per_candidate: list[dict[str, float]], matchers: list[str]) -> bool:
    """True if no single candidate is a top pick of every active matcher (2+ matchers pick different winners)."""
    if len(matchers) < 2 or not per_candidate:
        return False
    tops = list(matcher_top_sets(per_candidate, matchers).values())
    return not set.intersection(*tops)


def matchers_agree_on(candidate: int, per_candidate: list[dict[str, float]], matchers: list[str]) -> bool:
    """Every active matcher ranks `candidate` among its best (ties count)."""
    if not per_candidate:
        return False
    tops = matcher_top_sets(per_candidate, matchers)
    return all(candidate in t for t in tops.values())


def decide(
    top_index: int | None,
    top_score: float,
    per_candidate: list[dict[str, float]],
    matchers: list[str],
    tau_high: float,
    tau_low: float,
    disagreement_rule: bool = True,
) -> Decision:
    if top_index is None or not per_candidate:
        return Decision(REJECT, "no candidate columns available")
    disagree = matchers_disagree(per_candidate, matchers)
    if disagreement_rule and disagree:
        return Decision(ASK, "matchers disagree on the best candidate", disagreement=True)
    agree = matchers_agree_on(top_index, per_candidate, matchers)
    if top_score >= tau_high and agree:
        return Decision(ACCEPT, f"score {top_score:.2f} >= {tau_high:.2f} and matchers agree", disagreement=disagree)
    if top_score < tau_low:
        return Decision(REJECT, f"score {top_score:.2f} < {tau_low:.2f}", disagreement=disagree)
    why = "matchers do not all agree" if top_score >= tau_high else f"score {top_score:.2f} is between {tau_low:.2f} and {tau_high:.2f}"
    return Decision(ASK, why, disagreement=disagree)


def question_priority(is_key: bool, top_score: float, disagreement: bool) -> float:
    """Higher = ask sooner. Keys dominate; then disagreement; then closeness to the middle of the uncertain band."""
    return (100.0 if is_key else 0.0) + (10.0 if disagreement else 0.0) + (1.0 - abs(top_score - 0.5) * 2)


def apply_budget(items: list[dict], budget: int | None, tau_low: float) -> None:
    """items: dicts with decision (Decision), priority, top_score, source_id. Mutates `decision` for overflow questions.

    The budget is per source. Highest-priority questions are kept; the rest are auto-resolved.
    """
    by_source: dict[int, list[dict]] = {}
    for it in items:
        if it["decision"].action == ASK:
            by_source.setdefault(it["source_id"], []).append(it)
    for asks in by_source.values():
        asks.sort(key=lambda it: -it["priority"])
        keep = len(asks) if budget is None else budget
        for it in asks[keep:]:
            d: Decision = it["decision"]
            if it["top_score"] >= tau_low:
                it["decision"] = Decision(AUTO_ACCEPT, f"question budget exhausted; auto-accepted ({d.reason})", d.disagreement)
            else:
                it["decision"] = Decision(AUTO_REJECT, f"question budget exhausted; auto-rejected ({d.reason})", d.disagreement)
