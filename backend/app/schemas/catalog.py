"""The schema catalog and the data collections, all in MongoDB.

MongoDB itself is schemaless, so the structure CKMapper maps between is kept explicitly in the `catalog_tables`
collection: one document per table with its columns (name, type, nullable, key flags, description, position).

  namespace   `global_schema` for the global (target) schema, `src_<name>` for each source
  data        the rows of a table live in the collection `<namespace>.<table>`, e.g. `global_schema.person`,
              `src_clinic_b.patients`; dates and timestamps are stored as BSON dates, numbers as numbers
  types       PostgreSQL-style names (`integer`, `character varying(50)`, `date`, ...), as in the OMOP DDL: the
              matchers compare them and the loader converts values to them
"""
import re
from datetime import date, datetime, timezone

from app import store
from app.schemas.util import GLOBAL_SCHEMA, LOAD_STEP_COLUMN  # noqa: F401  (re-exported)

CATALOG = "catalog_tables"

_ALIASES = {
    "int": "integer", "int4": "integer", "integer": "integer", "serial": "integer", "serial4": "integer",
    "int8": "bigint", "bigint": "bigint", "bigserial": "bigint", "serial8": "bigint",
    "int2": "smallint", "smallint": "smallint",
    "float": "double precision", "float8": "double precision", "double precision": "double precision",
    "double": "double precision", "float4": "real", "real": "real",
    "numeric": "numeric", "decimal": "numeric", "number": "numeric",
    "varchar": "character varying", "character varying": "character varying", "nvarchar": "character varying",
    "char": "character", "character": "character", "bpchar": "character",
    "text": "text", "string": "text", "clob": "text",
    "date": "date",
    "timestamp": "timestamp without time zone", "timestamp without time zone": "timestamp without time zone",
    "datetime": "timestamp without time zone", "datetime2": "timestamp without time zone",
    "timestamptz": "timestamp with time zone", "timestamp with time zone": "timestamp with time zone",
    "bool": "boolean", "boolean": "boolean",
}
_SIZED = ("character varying", "character", "numeric")
_TYPE_RE = re.compile(r"^([a-z][a-z0-9 ]*?)\s*(\(\s*\d+\s*(?:,\s*\d+\s*)?\))?$")

INT_TYPES = ("smallint", "integer", "bigint")
NUM_TYPES = ("numeric", "real", "double precision")
TEXT_TYPES = ("text", "character varying", "character")
TS_TYPES = ("timestamp without time zone", "timestamp with time zone")


def normalize_type(raw: str) -> tuple[str, str]:
    """'VARCHAR(50)' -> ('character varying', 'character varying(50)'); 'TIMESTAMP' -> ('timestamp without time
    zone', same). Returns (data_type as information_schema names it, full type as format_type writes it)."""
    t = re.sub(r"\s+", " ", (raw or "text").strip().lower())
    m = _TYPE_RE.match(t)
    if not m or m.group(1).strip() not in _ALIASES:
        raise ValueError(f"Unsupported column type '{raw}'.")
    dt = _ALIASES[m.group(1).strip()]
    args = (m.group(2) or "").replace(" ", "")
    return dt, (dt + args if args and dt in _SIZED else dt)


def base_type(full_type: str) -> str:
    return re.sub(r"\(.*\)", "", full_type or "").strip().lower()


def make_column(name: str, raw_type: str, nullable: bool = True, is_pk: bool = False, is_fk: bool = False,
                description: str | None = None) -> dict:
    dt, full = normalize_type(raw_type)
    return {"name": name, "data_type": dt, "full_type": full, "nullable": nullable and not is_pk, "is_pk": is_pk,
            "is_fk": is_fk, "description": description}


# ------------------------------------------------------------------------------------------------ catalog

def _mdb():
    return store.mongo_db()


def data(namespace: str, table: str):
    """The collection holding the rows of one table."""
    return _mdb()[f"{namespace}.{table}"]


def namespace_exists(namespace: str) -> bool:
    return _mdb()[CATALOG].count_documents({"namespace": namespace}, limit=1) > 0


def list_tables(namespace: str) -> list[dict]:
    """Tables with columns, sorted by table name. `is_key` is true for PK/FK columns and for *_id columns."""
    out = []
    for t in _mdb()[CATALOG].find({"namespace": namespace}).sort("table", 1):
        cols = []
        for i, c in enumerate(t.get("columns", []), 1):
            cols.append({**c, "position": i, "is_key": bool(c.get("is_pk") or c.get("is_fk") or c["name"].endswith("_id"))})
        out.append({"table": t["table"], "description": t.get("description"), "columns": cols})
    return out


def table_names(namespace: str) -> list[str]:
    return [t["table"] for t in _mdb()[CATALOG].find({"namespace": namespace}, {"table": 1}).sort("table", 1)]


def get_table(namespace: str, table: str) -> dict | None:
    return _mdb()[CATALOG].find_one({"_id": f"{namespace}.{table}"})


def save_table(namespace: str, table: str, columns: list[dict], description: str | None = None,
               keep_data: bool = False) -> None:
    """Create or replace a table definition. Unless keep_data, its rows are removed too."""
    _mdb()[CATALOG].replace_one({"_id": f"{namespace}.{table}"},
                                {"_id": f"{namespace}.{table}", "namespace": namespace, "table": table,
                                 "description": description, "columns": columns}, upsert=True)
    if not keep_data:
        data(namespace, table).drop()
    if namespace == GLOBAL_SCHEMA:
        data(namespace, table).create_index(LOAD_STEP_COLUMN)


def drop_table(namespace: str, table: str) -> None:
    _mdb()[CATALOG].delete_one({"_id": f"{namespace}.{table}"})
    data(namespace, table).drop()


def drop_namespace(namespace: str) -> None:
    for t in table_names(namespace):
        drop_table(namespace, t)


def set_description(namespace: str, table: str, column: str | None, text: str) -> bool:
    """Set a table description (column empty) or a column description. False if the table or column is unknown."""
    t = get_table(namespace, table)
    if t is None:
        return False
    if not column:
        _mdb()[CATALOG].update_one({"_id": t["_id"]}, {"$set": {"description": text}})
        return True
    if not any(c["name"] == column for c in t["columns"]):
        return False
    _mdb()[CATALOG].update_one({"_id": t["_id"], "columns.name": column}, {"$set": {"columns.$.description": text}})
    return True


def column_info(namespace: str, table: str) -> dict[str, tuple[str, bool]]:
    """column -> (full type, nullable)"""
    t = get_table(namespace, table)
    return {c["name"]: (c["full_type"], c["nullable"]) for c in (t or {}).get("columns", [])}


def count_rows(namespace: str, table: str) -> int:
    return data(namespace, table).count_documents({})


# ------------------------------------------------------------------------------------------------ values

_INT_RE = re.compile(r"^\s*-?\d+\s*$")
_NUM_RE = re.compile(r"^\s*-?\d+(\.\d+)?([eE][+-]?\d+)?\s*$|^\s*-?\.\d+\s*$")
_DATE_RE = re.compile(r"^\s*\d{4}-\d{2}-\d{2}\s*$")
_TS_RE = re.compile(r"^\s*\d{4}-\d{2}-\d{2}([ T]\d{2}:\d{2}(:\d{2}(\.\d+)?)?)?\s*(Z|[+-]\d{2}(:?\d{2})?)?\s*$")
_TRUE, _FALSE = {"true", "t", "yes", "y", "1", "on"}, {"false", "f", "no", "n", "0", "off"}


def parse_datetime(s: str) -> datetime:
    s = s.strip().replace(" ", "T", 1)
    if s.endswith("Z"):
        s = s[:-1] + "+00:00"
    if re.search(r"[+-]\d{2}$", s):
        s += ":00"
    d = datetime.fromisoformat(s)
    return d.replace(tzinfo=timezone.utc) if d.tzinfo is None else d.astimezone(timezone.utc)


def from_text(s: str | None, data_type: str):
    """A text value (CSV cell, SQL literal) as the stored value of a column of this type. Raises ValueError."""
    if s is None:
        return None
    dt = base_type(data_type)
    if dt in INT_TYPES:
        if not _INT_RE.match(s):
            raise ValueError(s)
        return int(s)
    if dt in NUM_TYPES:
        if not _NUM_RE.match(s):
            raise ValueError(s)
        return float(s)
    if dt == "date":
        if not _DATE_RE.match(s):
            raise ValueError(s)
        d = date.fromisoformat(s.strip())
        return datetime(d.year, d.month, d.day, tzinfo=timezone.utc)
    if dt in TS_TYPES:
        if not _TS_RE.match(s):
            raise ValueError(s)
        return parse_datetime(s)
    if dt == "boolean":
        low = s.strip().lower()
        if low in _TRUE:
            return True
        if low in _FALSE:
            return False
        raise ValueError(s)
    return s


def to_text(v, data_type: str) -> str | None:
    """A stored value as text, the way PostgreSQL's ::text writes it (used by profiles, samples and lengths)."""
    if v is None:
        return None
    dt = base_type(data_type)
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, datetime):
        if dt == "date":
            return v.date().isoformat()
        u = v.astimezone(timezone.utc) if v.tzinfo else v
        s = u.strftime("%Y-%m-%d %H:%M:%S") + (f".{u.microsecond:06d}".rstrip("0") if u.microsecond else "")
        return s + ("+00" if dt == "timestamp with time zone" else "")
    if isinstance(v, date):
        return v.isoformat()
    if isinstance(v, float):
        return str(int(v)) if v.is_integer() else repr(v)
    return str(v)
