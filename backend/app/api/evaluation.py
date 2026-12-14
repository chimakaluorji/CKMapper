"""Evaluation page: re-decide a project's columns with other thresholds / matchers, on the side."""
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from app.db import get_db
from app.deps import current_user
from app.experiments.sandbox import run_sandbox
from app.models import Project
from app.store import Session

router = APIRouter(tags=["evaluation"], dependencies=[Depends(current_user)])


class SandboxIn(BaseModel):
    tau_high: float
    tau_low: float
    matchers: dict[str, bool] = {"name": True, "meaning": True, "values": True}
    disagreement_rule: bool = True
    refresh: bool = False  # recompute the matcher scores instead of using the ones kept from a recent run


@router.post("/projects/{pid}/evaluation/sandbox")
def sandbox(pid: int, body: SandboxIn, db: Session = Depends(get_db)):
    """Writes nothing; the live match is untouched."""
    project = db.get(Project, pid)
    if project is None:
        raise HTTPException(404, "Project not found")
    try:
        return run_sandbox(db, project, body.tau_high, body.tau_low, body.matchers, body.disagreement_rule, body.refresh)
    except ValueError as e:
        raise HTTPException(400, str(e))
