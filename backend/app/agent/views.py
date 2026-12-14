"""Read models for the decision dialog / queue and the overview KPIs."""
from app.models import (Candidate, Decision, Load, LlmCall, MatchResult, Profile, Project, Question, Run, Source, Step,
                        candidate_order)
from app.schemas.catalog import list_tables
from app.schemas.util import GLOBAL_SCHEMA
from app.settings_store import effective_settings
from app.store import Session


def question_view(db: Session, q: Question, detail: bool = True) -> dict:
    res = db.get(MatchResult, q.result_id)
    step = db.get(Step, q.step_id)
    source = db.get(Source, q.source_id)
    base = {
        "id": q.id, "status": q.status, "priority": q.priority, "step_no": step.step_no, "run_id": q.run_id,
        "created_at": q.created_at, "source": source.name, "source_id": source.id,
        "global_table": res.global_table, "global_column": res.global_column, "is_key": res.is_key,
        "reason": res.reason, "disagreement": res.disagreement,
    }
    if not detail:
        top = db.first(Candidate, {"result_id": res.id, "is_top": True})
        return {**base, "best_guess": f"{top.source_table}.{top.source_column}" if top else None,
                "best_score": top.combined if top else None}

    cfg = effective_settings(db, db.get(Project, q.project_id).params)
    gtables = list_tables(GLOBAL_SCHEMA)
    stables = list_tables(source.schema_name)
    gcol = next((c for t in gtables if t["table"] == res.global_table for c in t["columns"] if c["name"] == res.global_column), {})
    profiles = {(p.table_name, p.column_name): p.profile for p in db.find(Profile, {"source_id": source.id})}
    cands = sorted(db.find(Candidate, {"result_id": res.id}), key=candidate_order)
    out = []
    for c in cands:
        p = profiles.get((c.source_table, c.source_column)) or {}
        out.append({
            "id": c.id, "source_table": c.source_table, "source_column": c.source_column, "scores": c.scores,
            "combined": c.combined, "rank": c.rank, "llm_rank": c.llm_rank, "rationale": c.rationale, "is_top": c.is_top,
            "data_type": p.get("data_type"), "samples": (p.get("samples") or [])[: max(cfg.sample_values, 0)],
            "null_rate": p.get("null_rate"), "distinct_ratio": p.get("distinct_ratio"), "format": p.get("format"),
            "min": p.get("min"), "max": p.get("max"),
        })
    return {
        **base,
        "global": {"table": res.global_table, "column": res.global_column, "data_type": gcol.get("data_type"),
                   "description": gcol.get("description"), "is_key": gcol.get("is_key", res.is_key)},
        "candidates": out,
        "llm_used": res.llm_used,
        "source_columns": [{"table": t["table"], "column": c["name"], "data_type": c["data_type"]}
                           for t in stables for c in t["columns"]],
    }


def overview(db: Session, project: Project) -> dict:
    pid = project.id
    steps = db.find(Step, {"project_id": pid, "type": "map_column"})
    gcols = sum(len(t["columns"]) for t in list_tables(GLOBAL_SCHEMA)
                if not project.global_tables or t["table"] in project.global_tables)
    totals = db.aggregate(LlmCall, [{"$match": {"project_id": pid}},
                                    {"$group": {"_id": None, "calls": {"$sum": 1}, "cost": {"$sum": "$cost_usd"}}}])
    calls, cost = (totals[0]["calls"], totals[0]["cost"]) if totals else (0, 0.0)
    asked = len(db.coll(Decision).distinct("step_id", {"project_id": pid, "outcome": "ask"}))
    open_q = db.count(Question, {"project_id": pid, "status": "open"})
    live = [s for s in steps if s.status != "reverted"]
    return {
        "global_columns": gcols * max(len(project.source_ids), 1),
        "mapped": sum(1 for s in live if s.status == "accepted"),
        "auto_accepted": sum(1 for s in live if s.status == "accepted" and s.payload.get("actor") == "agent"),
        "asked": asked,
        "rejected": sum(1 for s in live if s.status == "rejected"),
        "reverted": sum(1 for s in steps if s.status == "reverted"),
        "open_questions": open_q,
        "load_errors": db.count(Load, {"project_id": pid, "status": "failed"}),
        "llm_calls": calls, "llm_cost_usd": float(cost),
    }


def run_view(db: Session, run: Run) -> dict:
    return {"id": run.id, "project_id": run.project_id, "status": run.status, "use_llm": run.use_llm,
            "error": run.error, "created_at": run.created_at, "finished_at": run.finished_at}
