"""Revert engine: dependency-aware cascade, or full rollback after a step.

dependent: the step plus every later step that (transitively) depends on it. Independent steps are kept.
full:      the step plus every later step, independent or not.
Reverted steps are marked, never deleted, so provenance stays complete.
"""
from datetime import datetime, timezone
from typing import Callable

from app.agent.events import emit
from app.models import Decision, Project, Question, RevertEvent, Run, Step
from app.store import Session

# Other step types register a callback here to undo their side effects (e.g. loads delete their rows, Phase 6).
STEP_REVERTERS: dict[str, Callable[[Session, Step], None]] = {}


class RevertError(ValueError):
    pass


def plan_revert(steps: list[dict], root_no: int, mode: str) -> tuple[list[int], list[int]]:
    """steps: dicts with step_no, status, depends_on. Returns (rolled back, kept) step numbers, ascending.

    Only steps that are not already reverted take part.
    """
    if mode not in ("dependent", "full"):
        raise RevertError("mode must be 'dependent' or 'full'")
    live = {s["step_no"]: s for s in steps if s["status"] != "reverted"}
    if root_no not in live:
        raise RevertError("That step does not exist or is already reverted.")
    if mode == "full":
        out = {n for n in live if n >= root_no}
    else:
        out = {root_no}
        changed = True
        while changed:  # fixpoint: dependants of dependants
            changed = False
            for n, s in live.items():
                if n not in out and any(d in out for d in (s["depends_on"] or [])):
                    out.add(n)
                    changed = True
    return sorted(out), sorted(n for n in live if n not in out)


def _step_dicts(db: Session, project_id: int) -> list[dict]:
    return [{"step_no": s.step_no, "status": s.status, "depends_on": s.depends_on}
            for s in db.find(Step, {"project_id": project_id})]


def preview(db: Session, project_id: int, root_no: int, mode: str) -> dict:
    rolled, kept = plan_revert(_step_dicts(db, project_id), root_no, mode)
    by_no = {s.step_no: s for s in db.find(Step, {"project_id": project_id})}
    brief = lambda n: {"step_no": n, "status": by_no[n].status, "message": by_no[n].message, "type": by_no[n].type}
    return {"rollback": [brief(n) for n in rolled], "keep": [brief(n) for n in kept]}


def execute_revert(db: Session, project: Project, root_no: int, mode: str) -> RevertEvent:
    steps = {s.step_no: s for s in db.find(Step, {"project_id": project.id})}
    root = steps.get(root_no)
    if root is not None and root.status == "asked":
        raise RevertError("This step is still waiting for your decision. Answer it first, or revert an earlier step.")
    rolled, kept = plan_revert(_step_dicts(db, project.id), root_no, mode)
    now = datetime.now(timezone.utc)

    for n in rolled:
        s = steps[n]
        was = s.status
        s.status, s.reverted_at = "reverted", now
        s.payload = {**s.payload, "reverted_from": was}
        for q in db.find(Question, {"step_id": s.id, "status": "open"}):
            q.status = "cancelled"  # the question disappears with its step; a re-run asks again if needed
        hook = STEP_REVERTERS.get(s.type)
        if hook:
            hook(db, s)
        p = s.payload
        if s.type == "map_column" and p.get("source_id") and p.get("global_table"):
            db.add(Decision(
                project_id=project.id, step_id=s.id, outcome="revert", actor="user", global_table=p["global_table"],
                global_column=p["global_column"], source_id=p["source_id"], source_table=p.get("source_table"),
                source_column=p.get("source_column"),
                reason=(f"Reverted directly ({mode})" if n == root_no else f"Rolled back because it depends on step {root_no} ({mode})"),
                evidence={"root_step": root_no, "mode": mode, "was": was, "rolled_back": rolled, "kept": kept},
            ))
    ev = RevertEvent(project_id=project.id, root_step_no=root_no, mode=mode, reverted_steps=rolled, kept_steps=kept)
    db.add(ev)
    db.commit()

    latest = db.first(Run, {"project_id": project.id}, sort=[("id", -1)])
    run_id = latest.id if latest else None
    for n in rolled:
        emit(db, project.id, run_id, "step", f"Reverted step {n}: {steps[n].message}", status="reverted", step_no=n,
             payload={"revert_id": ev.id})
    emit(db, project.id, run_id, "log",
         f"Rolled back steps {', '.join(map(str, rolled))}; kept {', '.join(map(str, kept)) or 'none'} ({mode}).")
    return ev
