import re
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel

from app.agent.events import emit
from app.agent.orchestrator import manager
from app.agent.views import run_view
from app.db import get_db
from app.deps import current_user
from app.models import Decision, Project, RevertEvent, Rule, Run, Source, Step
from app.revert.engine import RevertError, execute_revert, preview
from app.rules.engine import rule_specs_from_feedback
from app.schemas.catalog import list_tables
from app.store import Session

router = APIRouter(tags=["provenance"], dependencies=[Depends(current_user)])


class RevertIn(BaseModel):
    mode: str = "dependent"  # dependent | full


class FeedbackIn(BaseModel):
    reason_type: str  # wrong_match | wrong_rule | other
    reason_text: str | None = None
    instruction: str | None = None  # what to do instead
    rerun: bool = True


class RulePatch(BaseModel):
    active: bool


def _project(db: Session, pid: int) -> Project:
    p = db.get(Project, pid)
    if p is None:
        raise HTTPException(404, "Project not found")
    return p


def _rule_out(r: Rule) -> dict:
    return {"id": r.id, "kind": r.kind, "source_id": r.source_id, "global_table": r.global_table,
            "global_column": r.global_column, "source_table": r.source_table, "source_column": r.source_column,
            "text": r.text, "active": r.active, "revert_id": r.revert_id, "created_at": r.created_at}


def _revert_out(e: RevertEvent) -> dict:
    return {"id": e.id, "root_step_no": e.root_step_no, "mode": e.mode, "reverted_steps": e.reverted_steps,
            "kept_steps": e.kept_steps, "actor": e.actor, "reason_type": e.reason_type, "reason_text": e.reason_text,
            "instruction": e.instruction, "rule_ids": e.rule_ids, "rerun_run_id": e.rerun_run_id,
            "created_at": e.created_at, "answered_at": e.answered_at}


# ------------------------------------------------------------------------------------------------ revert

@router.get("/projects/{pid}/steps/{step_no}/revert-preview")
def revert_preview(pid: int, step_no: int, mode: str = "dependent", db: Session = Depends(get_db)):
    _project(db, pid)
    try:
        return preview(db, pid, step_no, mode)
    except RevertError as e:
        raise HTTPException(409, str(e))


@router.post("/projects/{pid}/steps/{step_no}/revert")
def revert_step(pid: int, step_no: int, body: RevertIn, db: Session = Depends(get_db)):
    project = _project(db, pid)
    try:
        ev = execute_revert(db, project, step_no, body.mode)
    except RevertError as e:
        raise HTTPException(409, str(e))
    return _revert_out(ev)


@router.post("/reverts/{rid}/feedback")
def revert_feedback(rid: int, body: FeedbackIn, db: Session = Depends(get_db)):
    """The user's answer to 'why, and what to do instead': stored as learned rules; the rolled-back steps are re-run."""
    ev = db.get(RevertEvent, rid)
    if ev is None:
        raise HTTPException(404, "Revert not found")
    if ev.answered_at is not None:
        raise HTTPException(409, "This revert already has an answer.")
    if body.reason_type not in ("wrong_match", "wrong_rule", "other"):
        raise HTTPException(400, "reason_type must be wrong_match, wrong_rule or other.")
    root = db.first(Step, {"project_id": ev.project_id, "step_no": ev.root_step_no})
    cols: list[tuple[str, str]] = []
    source = db.get(Source, root.payload.get("source_id")) if root and root.payload.get("source_id") else None
    if source is not None:
        cols = [(t["table"], c["name"]) for t in list_tables(source.schema_name) for c in t["columns"]]
    if root is not None and root.type != "map_column":
        specs, deactivate = [], []  # only column mappings teach rules (a reverted load has nothing to learn from)
    else:
        specs, deactivate = rule_specs_from_feedback(root.payload if root else {}, body.reason_type, body.reason_text,
                                                     body.instruction, cols)
    rules = [Rule(project_id=ev.project_id, revert_id=ev.id, **s) for s in specs]
    db.add_all(rules)
    for r in db.find(Rule, {"project_id": ev.project_id, "id": {"$in": deactivate or [-1]}}):
        r.active = False
    db.flush()
    ev.reason_type, ev.reason_text, ev.instruction = body.reason_type, body.reason_text, body.instruction
    ev.rule_ids, ev.answered_at = [r.id for r in rules], datetime.now(timezone.utc)

    run, note = None, None
    if body.rerun:
        last = db.first(Run, {"project_id": ev.project_id}, sort=[("id", -1)])
        try:
            run = manager.start(db, ev.project_id, last.use_llm if last else True)
            ev.rerun_run_id = run.id
        except ValueError as e:
            note = f"Not re-run now: {e}"
    db.commit()
    latest = db.first(Run, {"project_id": ev.project_id}, sort=[("id", -1)])
    emit(db, ev.project_id, latest.id if latest else None, "log",
         f"Learned {len(rules)} rule(s) from your feedback" + (f"; re-running {len(ev.reverted_steps)} rolled-back step(s)." if run else "."))
    return {"revert": _revert_out(ev), "rules": [_rule_out(r) for r in rules], "run": run_view(db, run) if run else None, "note": note}


# -------------------------------------------------------------------------------------------- provenance

@router.get("/projects/{pid}/decisions")
def decisions(pid: int, actor: str | None = None, outcome: str | None = None, q: str | None = None,
              step_no: int | None = None, limit: int = Query(500, le=2000), db: Session = Depends(get_db)):
    _project(db, pid)
    step_nos = {s.id: s.step_no for s in db.find(Step, {"project_id": pid})}
    filt: dict = {"project_id": pid}
    if actor:
        filt["actor"] = actor
    if outcome:
        filt["outcome"] = outcome
    if step_no is not None:
        filt["step_id"] = {"$in": [i for i, n in step_nos.items() if n == step_no]}
    if q:
        like = {"$regex": re.escape(q), "$options": "i"}
        filt["$or"] = [{f: like} for f in ("global_table", "global_column", "source_table", "source_column", "reason")]
    rows = [(d, step_nos.get(d.step_id)) for d in db.find(Decision, filt, sort=[("id", -1)], limit=limit)]
    sources = {s.id: s.name for s in db.find(Source)}
    return [
        {"id": d.id, "step_no": n, "outcome": d.outcome, "actor": d.actor, "global": f"{d.global_table}.{d.global_column}",
         "source": sources.get(d.source_id), "source_column": f"{d.source_table}.{d.source_column}" if d.source_column else None,
         "reason": d.reason, "evidence": d.evidence, "created_at": d.created_at}
        for d, n in rows
    ]


@router.get("/projects/{pid}/graph")
def graph(pid: int, db: Session = Depends(get_db)):
    _project(db, pid)
    steps = db.find(Step, {"project_id": pid}, sort=[("step_no", 1)])
    return {
        "nodes": [{"step_no": s.step_no, "status": s.status, "type": s.type, "message": s.message,
                   "label": f"{s.payload.get('global_table', '')}.{s.payload.get('global_column', '')}".strip("."),
                   "depends_on": s.depends_on} for s in steps],
        "edges": [{"from": d, "to": s.step_no} for s in steps for d in s.depends_on],
    }


@router.get("/projects/{pid}/reverts")
def reverts(pid: int, db: Session = Depends(get_db)):
    _project(db, pid)
    return [_revert_out(e) for e in db.find(RevertEvent, {"project_id": pid}, sort=[("id", -1)])]


# ------------------------------------------------------------------------------------------ learned rules

@router.get("/projects/{pid}/rules")
def rules(pid: int, db: Session = Depends(get_db)):
    _project(db, pid)
    return [_rule_out(r) for r in db.find(Rule, {"project_id": pid}, sort=[("id", -1)])]


@router.patch("/rules/{rule_id}")
def patch_rule(rule_id: int, body: RulePatch, db: Session = Depends(get_db)):
    r = db.get(Rule, rule_id)
    if r is None:
        raise HTTPException(404, "Rule not found")
    r.active = body.active
    db.commit()
    return _rule_out(r)


@router.delete("/rules/{rule_id}", status_code=204)
def delete_rule(rule_id: int, db: Session = Depends(get_db)):
    r = db.get(Rule, rule_id)
    if r is None:
        raise HTTPException(404, "Rule not found")
    db.delete(r)
    db.commit()
