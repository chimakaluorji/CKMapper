from fastapi import APIRouter, Depends, File, HTTPException, UploadFile
from pydantic import BaseModel

from app.cascade import delete_source as cascade_delete
from app.db import get_db
from app.deps import current_user
from app.models import Profile, Source
from app.profiler import profile_source
from app.schemas.catalog import drop_namespace, list_tables
from app.schemas.importer import create_schema_only_tables, load_csv, read_rows, run_script
from app.schemas.util import validate_source_name
from app.store import Session

router = APIRouter(prefix="/sources", tags=["sources"], dependencies=[Depends(current_user)])


class SourceIn(BaseModel):
    name: str
    description: str | None = None


def _get(db: Session, source_id: int) -> Source:
    source = db.get(Source, source_id)
    if source is None:
        raise HTTPException(404, "Source not found")
    return source


def _summary(s: Source) -> dict:
    return {"id": s.id, "name": s.name, "schema_name": s.schema_name, "description": s.description,
            "created_at": s.created_at}


@router.get("")
def list_sources(db: Session = Depends(get_db)):
    return [_summary(s) for s in db.find(Source, sort=[("name", 1)])]


@router.post("", status_code=201)
def create_source(body: SourceIn, db: Session = Depends(get_db)):
    try:
        name = validate_source_name(body.name)
    except ValueError as e:
        raise HTTPException(400, str(e))
    if db.first(Source, {"name": name}):
        raise HTTPException(409, f"A source named '{name}' already exists.")
    source = Source(name=name, schema_name=f"src_{name}", description=body.description)  # namespace of its tables
    db.add(source)
    db.commit()
    return _summary(source)


@router.get("/{source_id}")
def get_source(source_id: int, db: Session = Depends(get_db)):
    source = _get(db, source_id)
    profiles: dict[tuple[str, str], dict] = {
        (p.table_name, p.column_name): p.profile
        for p in db.find(Profile, {"source_id": source.id})
    }
    tables = list_tables(source.schema_name)
    for t in tables:
        for c in t["columns"]:
            c["profile"] = profiles.get((t["table"], c["name"]))
    return {**_summary(source), "tables": tables}


@router.delete("/{source_id}", status_code=204)
def delete_source(source_id: int, db: Session = Depends(get_db)):
    source = _get(db, source_id)
    drop_namespace(source.schema_name)
    cascade_delete(db, source)


@router.post("/{source_id}/upload")
def upload_files(source_id: int, files: list[UploadFile] = File(...), db: Session = Depends(get_db)):
    """Each .csv becomes a table (types inferred); a .sql dump's CREATE TABLE and INSERT statements are read
    (never executed) into tables of this source."""
    source = _get(db, source_id)
    results = []
    for f in files:
        name = f.filename or "upload"
        lower = name.lower()
        try:
            if lower.endswith(".csv"):
                info = load_csv(source.schema_name, name, f.file)
                results.append({"file": name, "status": "ok", **info})
            elif lower.endswith(".sql"):
                sql = f.file.read().decode("utf-8-sig", errors="replace")
                results.append({"file": name, "status": "ok", **run_script(source.schema_name, sql)})
            else:
                results.append({"file": name, "status": "error", "error": "Only .csv and .sql files are supported."})
        except Exception as e:
            results.append({"file": name, "status": "error", "error": str(e).splitlines()[0] if str(e) else "Upload failed"})
    if any(r["status"] == "ok" for r in results):
        profile_source(db, source)
    return {"results": results}


@router.post("/{source_id}/schema")
def schema_only(source_id: int, file: UploadFile = File(...), db: Session = Depends(get_db)):
    """Create empty tables from a CSV (table, column, type): a source whose values cannot be shared still lets the
    name and meaning matchers work."""
    source = _get(db, source_id)
    try:
        rows = read_rows(file.file.read(), ("table", "column", "type"))
        info = create_schema_only_tables(source.schema_name, rows)
    except ValueError as e:
        raise HTTPException(400, str(e))
    profile_source(db, source)
    return info


@router.post("/{source_id}/profile")
def reprofile(source_id: int, db: Session = Depends(get_db)):
    source = _get(db, source_id)
    return {"profiled_columns": profile_source(db, source)}
