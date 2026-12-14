"""Compile accepted mappings into a MongoDB load, and the conversion rules that decide which values can be loaded.

Pure functions (no database access) so they are easy to test. Types are the catalog's PostgreSQL-style names such as
'integer', 'date', 'character varying(10)', 'numeric(10,2)' (schemas/catalog.py).

A load reads every document of the source collection, converts each mapped value to the global column's type, and
inserts one document per source row into the global collection, tagged with load_step_id. `build_pipeline` writes the
same load as a MongoDB aggregation pipeline (shown on the Mappings page; it can be run as is in mongosh). The app
executes it in Python so that it can first count every value that would not convert and write nothing if any exist.
"""
import json
import re
from dataclasses import dataclass
from datetime import datetime, timezone

from app.schemas.catalog import (INT_TYPES, NUM_TYPES, TEXT_TYPES, TS_TYPES, base_type, from_text,
                                 to_text)
from app.schemas.util import LOAD_STEP_COLUMN

LOAD_STEP_PLACEHOLDER = "<load_step_id>"  # replaced by the integer id of the load step when it runs

_MONGO_TYPE = {"smallint": "int", "integer": "int", "bigint": "long", "numeric": "double", "real": "double",
               "double precision": "double", "date": "date", "boolean": "bool",
               "timestamp without time zone": "date", "timestamp with time zone": "date"}


@dataclass
class ColMap:
    global_column: str
    source_column: str
    global_type: str
    source_type: str
    nullable: bool = True  # is the global column nullable?


def _length(t: str) -> int | None:
    m = re.search(r"\((\d+)\)", t or "")
    return int(m.group(1)) if m and base_type(t) in ("character varying", "character") else None


def needs_conversion(cm: ColMap) -> bool:
    return bool(cm.global_type) and (cm.global_type or "").lower() != (cm.source_type or "").lower()


def project_expr(cm: ColMap) -> object:
    """$project expression for one column: the source field, converted when the types differ."""
    field = f"${cm.source_column}"
    if not needs_conversion(cm):
        return field
    to = _MONGO_TYPE.get(base_type(cm.global_type), "string")
    return {"$convert": {"input": field, "to": to}}


def build_pipeline(global_ns: str, global_table: str, source_ns: str, source_table: str, cols: list[ColMap]) -> str:
    """The load as mongosh code: $project the mapped (converted) fields plus load_step_id, then $merge into the
    global collection."""
    if not cols:
        raise ValueError("A mapping rule needs at least one column.")
    proj = {"_id": 0, **{c.global_column: project_expr(c) for c in cols}, LOAD_STEP_COLUMN: "__LSID__"}
    body = json.dumps([{"$project": proj}, {"$merge": {"into": f"{global_ns}.{global_table}", "whenMatched": "fail"}}],
                      indent=2)
    body = body.replace('"__LSID__"', LOAD_STEP_PLACEHOLDER)
    return f'db.getCollection("{source_ns}.{source_table}").aggregate({body})'


class Unconvertible(ValueError):
    pass


def convert(v, cm: ColMap):
    """The source value as the global column stores it. Raises Unconvertible where PostgreSQL's CAST would fail
    (the same rules the loader used before the move to MongoDB). None stays None (NOT NULL is checked separately)."""
    if v is None:
        return None
    g, s = base_type(cm.global_type), base_type(cm.source_type)
    if not g:
        return v
    if g in TEXT_TYPES:
        t = to_text(v, cm.source_type)
        n = _length(cm.global_type)
        if n is not None and len(t) > n:
            raise Unconvertible(t)
        return t
    if s in TEXT_TYPES or isinstance(v, str):
        try:
            return from_text(str(v), g)
        except ValueError:
            raise Unconvertible(v)
    # number, date and boolean sources
    if g in INT_TYPES:
        if s in ("date", "boolean") + TS_TYPES or isinstance(v, (bool, datetime)):
            raise Unconvertible(v)
        return int(round(v))
    if g in NUM_TYPES:
        if s in ("date", "boolean") + TS_TYPES or isinstance(v, (bool, datetime)):
            raise Unconvertible(v)
        return float(v)
    if g == "date":
        if not isinstance(v, datetime):
            raise Unconvertible(v)
        return datetime(v.year, v.month, v.day, tzinfo=timezone.utc)
    if g in TS_TYPES:
        if not isinstance(v, datetime):
            raise Unconvertible(v)
        return v
    if g == "boolean":
        if isinstance(v, bool):
            return v
        if isinstance(v, int) and s in INT_TYPES:
            return v != 0
        raise Unconvertible(v)
    return v
