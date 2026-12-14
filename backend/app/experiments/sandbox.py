"""Evaluation sandbox: re-run a project's matching decisions with other thresholds and matchers, on the side.

Nothing is written to the database: the live match (its results, steps, questions and mappings) is untouched. The
matcher scores are computed once per project and kept in memory for a few minutes, so trying several settings is fast.
The LLM rerank is not used (free and repeatable), there is no question budget, and learned rules are not applied:
what is shown is how the thresholds and the matchers alone decide.
"""
import threading
import time
from dataclasses import dataclass

from app.combiner import active_matchers, combine
from app.deferral import ACCEPT, ASK, AUTO_ACCEPT, AUTO_REJECT, REJECT, decide
from app.matching import MATCHER_CLASSES, load_global_columns, load_source_columns
from app.models import Candidate, MatchResult, Project, Source
from app.settings_store import effective_settings
from app.store import Session

MATCHERS = ("name", "meaning", "values")


@dataclass
class Item:
    """One global column against one source: every candidate column with its per-matcher scores."""

    source_id: int
    gt: str
    gc: str
    is_key: bool
    g_type: str
    cands: list[tuple[str, str]]          # (source_table, source_column)
    cand_types: list[str]
    scored: list[dict[str, float]]


def precompute(db: Session, project: Project) -> tuple[list[Item], object]:
    """Scores of all three matchers for every (global column, source) pair of the project; no LLM."""
    cfg = effective_settings(db, project.params)
    sources = [s for s in (db.get(Source, sid) for sid in project.source_ids) if s]
    if not sources:
        raise ValueError("The project has no sources.")
    targets = load_global_columns(project.global_tables or None, None, cfg.sample_values)
    if not targets:
        raise ValueError("No global columns found for this project.")
    matchers = {m: MATCHER_CLASSES[m]() for m in MATCHERS}
    items: list[Item] = []
    for s in sources:
        cols = load_source_columns(db, s, cfg.sample_values)
        for t in targets:
            per = {m: matchers[m].score(t, cols) for m in MATCHERS}
            items.append(Item(
                source_id=s.id, gt=t.table, gc=t.name, is_key=t.is_key, g_type=t.data_type,
                cands=[(c.table, c.name) for c in cols], cand_types=[c.data_type for c in cols],
                scored=[{m: per[m][i] for m in MATCHERS} for i in range(len(cols))],
            ))
    return items, cfg


CACHE_SECONDS = 600
_cache: dict[int, tuple[float, list[Item]]] = {}
_lock = threading.Lock()

LIVE = {ACCEPT: "accept", AUTO_ACCEPT: "accept", REJECT: "reject", AUTO_REJECT: "reject", ASK: "ask"}


def _items(db: Session, project: Project, refresh: bool) -> list[Item]:
    with _lock:
        hit = _cache.get(project.id)
        if hit and not refresh and time.time() - hit[0] < CACHE_SECONDS:
            return hit[1]
    items, _ = precompute(db, project)
    with _lock:
        _cache[project.id] = (time.time(), items)
    return items


def _live_outcomes(db: Session, project_id: int) -> dict[tuple, dict]:
    """The live match's current decision per (source, global column), to compare against."""
    out = {}
    results = db.find(MatchResult, {"project_id": project_id})
    tops = {c.result_id: c for c in db.find(Candidate, {"result_id": {"$in": [r.id for r in results]}, "is_top": True})} if results else {}
    for r in results:
        c = tops.get(r.id)
        out[(r.source_id, r.global_table, r.global_column)] = {
            "decision": LIVE.get(r.action, r.action),
            "column": f"{c.source_table}.{c.source_column}" if c else None,
        }
    return out


def run_sandbox(db: Session, project: Project, tau_high: float, tau_low: float, matchers: dict[str, bool],
                disagreement_rule: bool = True, refresh: bool = False) -> dict:
    if not 0 <= tau_low < tau_high <= 1:
        raise ValueError("tau_low must be smaller than tau_high, both between 0 and 1.")
    weights = {m: 1.0 if matchers.get(m, True) else 0.0 for m in MATCHERS}
    if not any(weights.values()):
        raise ValueError("Switch on at least one matcher.")
    started = time.time()
    items = _items(db, project, refresh)
    active = active_matchers(weights)
    names = {s.id: s.name for s in db.find(Source)}
    live = _live_outcomes(db, project.id)

    rows, counts = [], {"accept": 0, "ask": 0, "reject": 0}
    differs = 0
    for it in items:
        combined = [combine(s, weights) for s in it.scored]
        order = sorted(range(len(combined)), key=lambda i: (-combined[i], i))
        top = order[0] if order else None
        score = combined[top] if top is not None else 0.0
        d = decide(top, score, it.scored, active, tau_high, tau_low, disagreement_rule)
        decision = LIVE[d.action]
        counts[decision] += 1
        best = "%s.%s" % it.cands[top] if top is not None else None
        lv = live.get((it.source_id, it.gt, it.gc))
        changed = bool(lv) and (lv["decision"] != decision or (decision == "accept" and lv["column"] != best))
        differs += changed
        rows.append({
            "global": f"{it.gt}.{it.gc}", "is_key": it.is_key, "source": names.get(it.source_id),
            "decision": decision, "reason": d.reason, "disagreement": d.disagreement,
            "best": best, "score": round(score, 4),
            "scores": {m: round(it.scored[top][m], 4) for m in MATCHERS} if top is not None else None,
            "live": lv, "differs": changed,
        })
    return {
        "params": {"tau_high": tau_high, "tau_low": tau_low, "matchers": [m for m in MATCHERS if weights[m]],
                   "disagreement_rule": disagreement_rule},
        "summary": {**counts, "columns": len(rows), "differs_from_live": differs, "live_available": bool(live),
                    "seconds": round(time.time() - started, 1)},
        "rows": rows,
    }
