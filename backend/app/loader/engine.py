"""Loading mapped data into the global collections, all-or-nothing.

A load first converts every mapped value of every source document and counts the ones that cannot be loaded (a value
that does not convert to the global type, NULL in a NOT NULL column). If there are any, nothing is written. Then it
checks what the database used to enforce (NOT NULL global columns left unmapped, duplicate primary keys) and inserts the
documents, each tagged with load_step_id. If an insert fails halfway, the documents already written by this load are
deleted again, so a load is never partly applied. Deleting a load removes exactly the documents with its load_step_id.
"""
from app.loadgen import ColMap, Unconvertible, convert
from app.schemas import catalog
from app.schemas.util import LOAD_STEP_COLUMN

BATCH = 1000


class LoadError(Exception):
    def __init__(self, message: str, violations: list[dict] | None = None):
        super().__init__(message)
        self.violations = violations or []


def column_info(namespace: str, table: str) -> dict[str, tuple[str, bool]]:
    """column -> (type as declared, nullable)"""
    return catalog.column_info(namespace, table)


def _convert_all(source_ns: str, source_table: str, cols: list[ColMap]) -> tuple[list[dict], list[dict]]:
    """(converted documents, violations per column and problem)."""
    counts: dict[tuple[str, str], int] = {}
    docs = []
    proj = {c.source_column: 1 for c in cols}
    for src in catalog.data(source_ns, source_table).find({}, proj):
        out = {}
        for cm in cols:
            v = src.get(cm.source_column)
            try:
                out[cm.global_column] = convert(v, cm)
            except Unconvertible:
                key = (cm.global_column, f"value cannot be converted to {cm.global_type}")
                counts[key] = counts.get(key, 0) + 1
                continue
            if v is None and not cm.nullable:
                key = (cm.global_column, "NULL in a NOT NULL column")
                counts[key] = counts.get(key, 0) + 1
        docs.append({k: v for k, v in out.items() if v is not None})
    by_col = {c.global_column: c for c in cols}
    found = [{"global_column": g, "source_column": by_col[g].source_column, "problem": p, "rows": n}
             for (g, p), n in counts.items()]
    return docs, found


def count_violations(source_ns: str, source_table: str, cols: list[ColMap]) -> list[dict]:
    """Rows of the source that would fail to load, per column. Empty list = everything loads."""
    return _convert_all(source_ns, source_table, cols)[1]


def _key_problem(global_ns: str, global_table: str, docs: list[dict]) -> str | None:
    """What PostgreSQL's NOT NULL and PRIMARY KEY constraints would have refused."""
    t = catalog.get_table(global_ns, global_table) or {"columns": []}
    if docs:
        for c in t["columns"]:
            if not c["nullable"] and any(c["name"] not in d for d in docs):
                return f'null value in column "{c["name"]}" of relation "{global_table}" violates not-null constraint'
    pk = [c["name"] for c in t["columns"] if c.get("is_pk")]
    if pk and docs:
        seen = set()
        for d in docs:
            k = tuple(d.get(c) for c in pk)
            if k in seen:
                return f'duplicate key value violates unique constraint "{global_table}_pkey" ({", ".join(pk)})={k}'
            seen.add(k)
        coll = catalog.data(global_ns, global_table)
        keys = list(seen)
        for i in range(0, len(keys), BATCH):
            chunk = keys[i:i + BATCH]
            filt = {pk[0]: {"$in": [k[0] for k in chunk]}} if len(pk) == 1 else \
                {"$or": [dict(zip(pk, k)) for k in chunk]}
            hit = coll.find_one(filt)
            if hit is not None:
                k = tuple(hit.get(c) for c in pk)
                return f'duplicate key value violates unique constraint "{global_table}_pkey" ({", ".join(pk)})={k}'
    return None


def run_load(global_ns: str, global_table: str, source_ns: str, source_table: str, cols: list[ColMap],
             load_step_id: int) -> int:
    """Execute one load. Returns the number of documents inserted."""
    docs, bad = _convert_all(source_ns, source_table, cols)
    if bad:
        total = sum(b["rows"] for b in bad)
        first = bad[0]
        raise LoadError(
            f"{total} value(s) cannot be loaded; e.g. {first['rows']} row(s) in {first['source_column']}: "
            f"{first['problem']} ({first['global_column']}). Nothing was written.", bad)
    problem = _key_problem(global_ns, global_table, docs)
    if problem:
        raise LoadError(f"The database rejected the load: {problem}. Nothing was written.")
    coll = catalog.data(global_ns, global_table)
    lsid = int(load_step_id)
    try:
        for i in range(0, len(docs), BATCH):
            coll.insert_many([{**d, LOAD_STEP_COLUMN: lsid} for d in docs[i:i + BATCH]], ordered=True)
    except Exception as e:  # network, write error, ...: undo what this load wrote so far
        coll.delete_many({LOAD_STEP_COLUMN: lsid})
        raise LoadError(f"The database rejected the load: {str(e).splitlines()[0]}. Nothing was written.") from e
    return len(docs)


def delete_load_rows(global_ns: str, global_table: str, load_step_id: int) -> int:
    """Remove exactly the documents written by one load."""
    return catalog.data(global_ns, global_table).delete_many({LOAD_STEP_COLUMN: int(load_step_id)}).deleted_count
