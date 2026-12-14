import asyncio

from fastapi import APIRouter, Depends, HTTPException, Query, WebSocket, WebSocketDisconnect
from pydantic import BaseModel

from app.agent.events import broadcaster, event_dict
from app.agent.orchestrator import manager
from app.agent.views import overview, run_view
from app.auth.security import decode_token
from app.db import SessionLocal, get_db
from app.deps import current_user
from app.models import Event, Project, Run, Step
from app.store import Session

router = APIRouter(tags=["runs"], dependencies=[Depends(current_user)])
ws_router = APIRouter()


class StartIn(BaseModel):
    project_id: int
    use_llm: bool = True


def _run(db: Session, run_id: int) -> Run:
    run = db.get(Run, run_id)
    if run is None:
        raise HTTPException(404, "Run not found")
    return run


def _project(db: Session, pid: int) -> Project:
    p = db.get(Project, pid)
    if p is None:
        raise HTTPException(404, "Project not found")
    return p


@router.post("/runs", status_code=201)
def start_run(body: StartIn, db: Session = Depends(get_db)):
    _project(db, body.project_id)
    try:
        return run_view(db, manager.start(db, body.project_id, body.use_llm))
    except ValueError as e:
        raise HTTPException(409, str(e))


@router.post("/runs/{run_id}/pause")
def pause(run_id: int, db: Session = Depends(get_db)):
    run = _run(db, run_id)
    try:
        manager.pause(db, run)
    except ValueError as e:
        raise HTTPException(409, str(e))
    return run_view(db, run)


@router.post("/runs/{run_id}/resume")
def resume(run_id: int, db: Session = Depends(get_db)):
    run = _run(db, run_id)
    try:
        return run_view(db, manager.resume(db, run))
    except ValueError as e:
        raise HTTPException(409, str(e))


@router.post("/runs/{run_id}/stop")
def stop(run_id: int, db: Session = Depends(get_db)):
    run = _run(db, run_id)
    try:
        manager.stop(db, run)
    except ValueError as e:
        raise HTTPException(409, str(e))
    return run_view(db, run)


@router.get("/runs/{run_id}")
def get_run(run_id: int, db: Session = Depends(get_db)):
    return run_view(db, _run(db, run_id))


@router.get("/runs/{run_id}/events")
def run_events(run_id: int, after: int = 0, limit: int = Query(500, le=2000), db: Session = Depends(get_db)):
    rows = db.find(Event, {"run_id": run_id, "id": {"$gt": after}}, sort=[("id", 1)], limit=limit)
    return [event_dict(e) for e in rows]


@router.get("/projects/{pid}/run")
def latest_run(pid: int, db: Session = Depends(get_db)):
    _project(db, pid)
    run = db.first(Run, {"project_id": pid}, sort=[("id", -1)])
    return run_view(db, run) if run else None


@router.get("/projects/{pid}/steps")
def steps(pid: int, db: Session = Depends(get_db)):
    _project(db, pid)
    return [
        {"id": s.id, "step_no": s.step_no, "type": s.type, "status": s.status, "message": s.message,
         "payload": s.payload, "depends_on": s.depends_on, "created_at": s.created_at, "reverted_at": s.reverted_at}
        for s in db.find(Step, {"project_id": pid}, sort=[("step_no", 1)])
    ]


@router.get("/projects/{pid}/overview")
def get_overview(pid: int, db: Session = Depends(get_db)):
    p = _project(db, pid)
    data = overview(db, p)
    recent = db.find(Event, {"project_id": pid, "kind": {"$in": ["step", "run_status", "error"]}},
                     sort=[("id", -1)], limit=10)
    return {"kpis": data, "recent": [event_dict(e) for e in recent]}


@ws_router.websocket("/ws/runs/{run_id}")
async def run_feed(ws: WebSocket, run_id: int, token: str = ""):
    """Live activity feed. The browser cannot set headers on a WebSocket, so the (short-lived) access token
    travels in the query string."""
    if not token or decode_token(token, "access") is None:
        await ws.close(code=4401)
        return
    await ws.accept()
    queue = broadcaster.subscribe(run_id)  # subscribe first so nothing is missed between backlog and live
    try:
        last = 0

        def backlog():
            with SessionLocal() as db:
                return [event_dict(e) for e in db.find(Event, {"run_id": run_id}, sort=[("id", 1)])]

        for ev in await asyncio.to_thread(backlog):
            await ws.send_json(ev)
            last = ev["id"]
        while True:
            ev = await queue.get()
            if ev["id"] > last:
                await ws.send_json(ev)
                last = ev["id"]
    except (WebSocketDisconnect, RuntimeError):
        pass
    finally:
        broadcaster.unsubscribe(run_id, queue)
