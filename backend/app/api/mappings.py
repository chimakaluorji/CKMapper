from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from app.db import get_db
from app.deps import current_user
from app.loader.service import LoadConflict, execute_rule, live_load, sync_rules
from app.models import Load, Project, Run, Source, Step
from app.store import Session

router = APIRouter(prefix="/projects/{pid}", tags=["mappings"], dependencies=[Depends(current_user)])


class LoadIn(BaseModel):
    rule_id: int | None = None  # None = every rule that is not loaded yet


def _project(db: Session, pid: int) -> Project:
    p = db.get(Project, pid)
    if p is None:
        raise HTTPException(404, "Project not found")
    return p


def _load_out(l: Load, source: str | None = None, step_no: int | None = None) -> dict:
    return {"id": l.id, "rule_id": l.rule_id, "step_no": step_no, "load_step_id": l.load_step_id, "global_table": l.global_table,
            "source_table": l.source_table, "rows": l.rows, "status": l.status, "error": l.error,
            "violations": l.violations, "rows_deleted": l.rows_deleted, "created_at": l.created_at,
            "reverted_at": l.reverted_at}


@router.get("/mappings")
def mappings(pid: int, db: Session = Depends(get_db)):
    project = _project(db, pid)
    rules = sync_rules(db, project)
    sources = {s.id: s.name for s in db.find(Source)}
    step_no = {s.id: s.step_no for s in db.find(Step, {"project_id": pid, "type": "load"})}
    loads = db.find(Load, {"project_id": pid}, sort=[("id", -1)])
    out_rules, corr = [], []
    for r in rules:
        ld = live_load(db, r.id)
        last = next((l for l in loads if l.rule_id == r.id), None)
        out_rules.append({
            "id": r.id, "source": sources.get(r.source_id), "global_table": r.global_table, "source_table": r.source_table,
            "pipeline": r.pipeline, "columns": r.columns, "loaded": _load_out(ld, step_no=step_no.get(ld.step_id)) if ld else None,
            "last_load": _load_out(last, step_no=step_no.get(last.step_id)) if last else None,
        })
        for c in r.columns:
            corr.append({"step_no": c["step_no"], "global_column": f"{r.global_table}.{c['global_column']}",
                         "source": sources.get(r.source_id), "source_column": f"{r.source_table}.{c['source_column']}",
                         "decided_by": c.get("actor"), "score": c.get("score"),
                         "type_change": None if c["global_type"] == c["source_type"] else f"{c['source_type']} → {c['global_type']}"})
    return {"rules": out_rules, "correspondences": sorted(corr, key=lambda c: c["step_no"]),
            "loads": [_load_out(l, step_no=step_no.get(l.step_id)) for l in loads]}


@router.post("/loads")
def run_loads(pid: int, body: LoadIn, db: Session = Depends(get_db)):
    project = _project(db, pid)
    active = db.first(Run, {"project_id": pid, "status": {"$in": ["running", "paused"]}})
    if active is not None:
        raise HTTPException(409, f"Run {active.id} is {active.status}. Stop it or wait until it finishes before loading.")
    rules = sync_rules(db, project)
    if body.rule_id is not None:
        rules = [r for r in rules if r.id == body.rule_id]
        if not rules:
            raise HTTPException(404, "Mapping rule not found (it may have changed after a revert).")
    if not rules:
        raise HTTPException(409, "There are no accepted mappings to load yet.")
    results = []
    for r in rules:
        try:
            ld = execute_rule(db, project, r)
            results.append({"rule_id": r.id, "global_table": r.global_table, "status": ld.status, "rows": ld.rows, "error": ld.error})
        except LoadConflict as e:
            if body.rule_id is not None:
                raise HTTPException(409, str(e))
            results.append({"rule_id": r.id, "global_table": r.global_table, "status": "skipped", "rows": 0, "error": str(e)})
    return {"results": results}
