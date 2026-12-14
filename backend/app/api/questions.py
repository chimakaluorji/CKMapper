from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from app.agent.answers import CommandError, answer_question, parse_command
from app.agent.views import question_view
from app.db import get_db
from app.deps import current_user
from app.models import Question
from app.store import Session

router = APIRouter(prefix="/questions", tags=["questions"], dependencies=[Depends(current_user)])


class AnswerIn(BaseModel):
    action: str = "accept"            # accept | reject | command
    source_table: str | None = None   # Edit: choose another column
    source_column: str | None = None
    command: str | None = None        # free text, e.g. "use bd; it means birth date"
    note: str | None = None
    clicks: int | None = None         # UI interactions used for this answer (effort metric)


def _get(db: Session, qid: int) -> Question:
    q = db.get(Question, qid)
    if q is None:
        raise HTTPException(404, "Question not found")
    return q


@router.get("")
def list_questions(project_id: int | None = None, status: str = "open", db: Session = Depends(get_db)):
    filt = {"status": status, **({"project_id": project_id} if project_id is not None else {})}
    return [question_view(db, q, detail=False) for q in db.find(Question, filt, sort=[("priority", -1), ("id", 1)])]


@router.get("/{qid}")
def get_question(qid: int, db: Session = Depends(get_db)):
    return question_view(db, _get(db, qid))


@router.post("/{qid}/answer")
def answer(qid: int, body: AnswerIn, db: Session = Depends(get_db)):
    q = _get(db, qid)
    view = question_view(db, q)
    cols = [(c["table"], c["column"]) for c in view["source_columns"]]
    action, source, note = body.action, None, body.note
    try:
        if body.action == "command":
            action, source, parsed_note = parse_command(body.command or "", cols)
            note = parsed_note or note
        elif body.source_table and body.source_column:
            source = (body.source_table, body.source_column)
            if source not in cols:
                raise CommandError(f"Source column {source[0]}.{source[1]} does not exist.")
        step = answer_question(db, q, action, source, note, command=body.command if body.action == "command" else None,
                               clicks=body.clicks)
    except CommandError as e:
        raise HTTPException(400, str(e))
    except ValueError as e:
        raise HTTPException(409, str(e))
    return {"step_no": step.step_no, "status": step.status, "message": step.message}
