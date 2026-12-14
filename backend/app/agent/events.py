"""Activity feed: every agent action is stored as an Event and pushed live to WebSocket subscribers."""
import asyncio

from app.models import Event
from app.store import Session


def event_dict(e: Event) -> dict:
    return {"id": e.id, "run_id": e.run_id, "kind": e.kind, "step_no": e.step_no, "status": e.status,
            "message": e.message, "payload": e.payload, "ts": e.created_at.isoformat()}


class Broadcaster:
    """Bridges worker threads (which emit events) and the asyncio WebSocket handlers (which send them)."""

    def __init__(self) -> None:
        self.loop: asyncio.AbstractEventLoop | None = None
        self._subs: dict[int, set[asyncio.Queue]] = {}

    def attach_loop(self, loop: asyncio.AbstractEventLoop) -> None:
        self.loop = loop

    def subscribe(self, run_id: int) -> asyncio.Queue:
        q: asyncio.Queue = asyncio.Queue()
        self._subs.setdefault(run_id, set()).add(q)
        return q

    def unsubscribe(self, run_id: int, q: asyncio.Queue) -> None:
        self._subs.get(run_id, set()).discard(q)

    def publish(self, run_id: int, event: dict) -> None:
        if self.loop is not None and self._subs.get(run_id):
            self.loop.call_soon_threadsafe(self._deliver, run_id, event)

    def _deliver(self, run_id: int, event: dict) -> None:
        for q in list(self._subs.get(run_id, ())):
            q.put_nowait(event)


broadcaster = Broadcaster()


def emit(db: Session, project_id: int, run_id: int | None, kind: str, message: str, status: str | None = None,
         step_no: int | None = None, payload: dict | None = None) -> dict:
    """Persist an event and broadcast it. Commits, so the event is visible to readers immediately."""
    e = Event(project_id=project_id, run_id=run_id, kind=kind, message=message, status=status,
              step_no=step_no, payload=payload or {})
    db.add(e)
    db.commit()
    d = event_dict(e)
    if run_id is not None:
        broadcaster.publish(run_id, d)
    return d
