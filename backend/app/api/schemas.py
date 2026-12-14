from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile

from app.db import get_db
from app.demo.seed import seed_demo
from app.deps import current_user
from app.models import Source
from app.schemas.catalog import list_tables
from app.schemas.importer import apply_descriptions, import_global_ddl, read_rows
from app.schemas.util import GLOBAL_SCHEMA
from app.store import Session

router = APIRouter(prefix="/schemas", tags=["schemas"], dependencies=[Depends(current_user)])


@router.get("/global")
def get_global():
    tables = list_tables(GLOBAL_SCHEMA)
    return {"schema": GLOBAL_SCHEMA, "exists": bool(tables), "tables": tables}


@router.post("/global/import")
def import_global(file: UploadFile = File(...), replace: bool = Form(False)):
    try:
        sql = file.file.read().decode("utf-8-sig", errors="replace")
        tables = import_global_ddl(sql, replace)
    except FileExistsError as e:
        raise HTTPException(409, str(e))
    except ValueError as e:
        raise HTTPException(400, f"The DDL file could not be read: {e}")
    return {"imported_tables": len(tables), "tables": tables, "total_tables": len(list_tables(GLOBAL_SCHEMA))}


@router.post("/descriptions")
def import_descriptions(file: UploadFile = File(...), scope: str = Form("global"), source_id: int | None = Form(None),
                        db: Session = Depends(get_db)):
    """Descriptions CSV (table, column, description) for the global schema or one source. They feed the meaning
    matcher and the LLM."""
    if scope == "global":
        namespace = GLOBAL_SCHEMA
    else:
        source = db.get(Source, source_id) if source_id else None
        if source is None:
            raise HTTPException(400, "Choose the source these descriptions belong to.")
        namespace = source.schema_name
    try:
        rows = read_rows(file.file.read(), ("table", "column", "description"))
        return apply_descriptions(namespace, rows)
    except ValueError as e:
        raise HTTPException(400, str(e))


@router.post("/demo")
def load_demo(db: Session = Depends(get_db)):
    try:
        return seed_demo(db)
    except FileExistsError as e:
        raise HTTPException(409, str(e))
