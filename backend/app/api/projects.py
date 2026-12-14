from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ValidationError

from app.cascade import delete_project as cascade_delete
from app.db import get_db
from app.deps import current_user
from app.models import Project, Source
from app.settings_store import PROJECT_PARAMS, effective_settings
from app.store import Session

router = APIRouter(prefix="/projects", tags=["projects"], dependencies=[Depends(current_user)])


class ProjectIn(BaseModel):
    name: str
    description: str | None = None
    global_tables: list[str] = []
    source_ids: list[int] = []
    params: dict = {}


def _out(p: Project) -> dict:
    return {"id": p.id, "name": p.name, "description": p.description, "global_tables": p.global_tables,
            "source_ids": p.source_ids, "params": p.params, "created_at": p.created_at}


def _get(db: Session, pid: int) -> Project:
    p = db.get(Project, pid)
    if p is None:
        raise HTTPException(404, "Project not found")
    return p


def _apply(db: Session, p: Project, body: ProjectIn) -> None:
    name = body.name.strip()
    if not name:
        raise HTTPException(400, "Project name is required.")
    clash = db.first(Project, {"name": name, "id": {"$ne": p.id or -1}})
    if clash:
        raise HTTPException(409, f"A project named '{name}' already exists.")
    params = {k: v for k, v in body.params.items() if k in PROJECT_PARAMS and (v is not None or k == "question_budget") and v != ""}
    try:
        effective_settings(db, params)  # reject invalid overrides early
    except (ValidationError, ValueError) as e:
        raise HTTPException(422, f"Invalid parameters: {str(e).splitlines()[0]}")
    missing = [i for i in body.source_ids if db.get(Source, i) is None]
    if missing:
        raise HTTPException(400, f"Unknown source id(s): {missing}")
    p.name, p.description = name, body.description
    p.global_tables, p.source_ids, p.params = body.global_tables, body.source_ids, params


@router.get("")
def list_projects(db: Session = Depends(get_db)):
    return [_out(p) for p in db.find(Project, sort=[("name", 1)])]


@router.post("", status_code=201)
def create_project(body: ProjectIn, db: Session = Depends(get_db)):
    p = Project()
    _apply(db, p, body)
    db.add(p)
    db.commit()
    return _out(p)


@router.get("/{pid}")
def get_project(pid: int, db: Session = Depends(get_db)):
    p = _get(db, pid)
    return {**_out(p), "effective_params": effective_settings(db, p.params).model_dump()}


@router.put("/{pid}")
def update_project(pid: int, body: ProjectIn, db: Session = Depends(get_db)):
    p = _get(db, pid)
    _apply(db, p, body)
    db.commit()
    return _out(p)


@router.delete("/{pid}", status_code=204)
def delete_project(pid: int, db: Session = Depends(get_db)):
    cascade_delete(db, _get(db, pid))
