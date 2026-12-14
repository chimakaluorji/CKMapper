"""Copy the old PostgreSQL (Supabase) database of CKMapper into MongoDB.

    python scripts/migrate_to_mongo.py            # refuses if MongoDB already holds CKMapper data
    python scripts/migrate_to_mongo.py --replace  # empties the CKMapper collections first

Reads DATABASE_URL from backend/.env (the old PostgreSQL connection string) and copies
  1. the app records in schema `app` (users, projects, runs, steps, decisions, ...), one collection per table. Ids are
     kept (they become `_id`; settings and llm_cache use their text key), so every link, URL and load_step_id stays
     valid; the `counters` collection continues the numbering;
  2. the data being mapped: schema `global_schema` and every `src_<name>` schema. Each table's columns, types, keys
     and descriptions go to the catalog (collection `catalog_tables`) and its rows to `<schema>.<table>`. Rows already
     loaded into global tables keep their load_step_id, so those loads can still be reverted.
PostgreSQL is only read, never changed. Needs sqlalchemy and psycopg (in requirements.txt).
"""
import argparse
import sys
from datetime import date, datetime, timezone
from decimal import Decimal
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sqlalchemy import create_engine, text  # noqa: E402

from app.config import settings  # noqa: E402
from app.schemas import catalog  # noqa: E402
from app.schemas.util import LOAD_STEP_COLUMN  # noqa: E402
from app.store import ensure_indexes, mongo_db  # noqa: E402

TABLES = ["users", "settings", "sources", "profiles", "projects", "match_results", "candidates",
          "llm_cache", "llm_calls", "runs", "steps", "questions", "decisions", "events", "revert_events", "rules",
          "mapping_rules", "loads"]
TEXT_KEYS = {"settings": "key", "llm_cache": "key"}

_COLUMNS = text("""
    SELECT c.table_name, c.column_name, format_type(a.atttypid, a.atttypmod) AS full_type, c.is_nullable,
           col_description(a.attrelid, a.attnum) AS description
    FROM information_schema.columns c
    JOIN pg_class k ON k.relname = c.table_name
    JOIN pg_namespace n ON n.oid = k.relnamespace AND n.nspname = c.table_schema
    JOIN pg_attribute a ON a.attrelid = k.oid AND a.attname = c.column_name
    JOIN information_schema.tables t ON t.table_schema = c.table_schema AND t.table_name = c.table_name
    WHERE c.table_schema = :s AND t.table_type = 'BASE TABLE'
    ORDER BY c.table_name, c.ordinal_position""")
_KEYS = text("""
    SELECT kcu.table_name, kcu.column_name, tc.constraint_type
    FROM information_schema.table_constraints tc
    JOIN information_schema.key_column_usage kcu
      ON tc.constraint_name = kcu.constraint_name AND tc.table_schema = kcu.table_schema
    WHERE tc.table_schema = :s AND tc.constraint_type IN ('PRIMARY KEY', 'FOREIGN KEY')""")
_TABLE_DESC = text("""
    SELECT c.relname, obj_description(c.oid, 'pg_class') FROM pg_class c
    JOIN pg_namespace n ON n.oid = c.relnamespace WHERE n.nspname = :s AND c.relkind = 'r'""")


def plain(v):
    """A PostgreSQL value as a BSON-friendly value (dates become UTC datetimes, decimals floats)."""
    if isinstance(v, Decimal):
        return float(v)
    if isinstance(v, datetime):
        return v.replace(tzinfo=timezone.utc) if v.tzinfo is None else v.astimezone(timezone.utc)
    if isinstance(v, date):
        return datetime(v.year, v.month, v.day, tzinfo=timezone.utc)
    if isinstance(v, dict):
        return {str(k): plain(x) for k, x in v.items()}
    if isinstance(v, (list, tuple)):
        return [plain(x) for x in v]
    return v


def copy_app_records(conn, mdb, have: set[str]) -> None:
    for t in TABLES:
        if t not in have:
            print(f"  app.{t:16} (no such table, skipped)")
            continue
        key = TEXT_KEYS.get(t, "id")
        docs, top = [], 0
        for r in conn.execute(text(f'SELECT * FROM app."{t}"')).mappings():
            d = {k: plain(v) for k, v in r.items()}
            d["_id"] = d.pop(key)
            docs.append(d)
            if key == "id":
                top = max(top, d["_id"])
        for i in range(0, len(docs), 1000):
            mdb[t].insert_many(docs[i:i + 1000], ordered=False)
        if key == "id":
            mdb["counters"].update_one({"_id": t}, {"$set": {"seq": top}}, upsert=True)
        print(f"  app.{t:16} {len(docs):7} rows -> {mdb[t].count_documents({}):7} documents")


def copy_schema(conn, schema: str) -> None:
    """One PostgreSQL schema (global_schema or src_*) -> catalog entries + one collection per table."""
    keys = {(r[0], r[1]): r[2] for r in conn.execute(_KEYS, {"s": schema})}
    tdesc = dict(conn.execute(_TABLE_DESC, {"s": schema}).all())
    tables: dict[str, list] = {}
    for r in conn.execute(_COLUMNS, {"s": schema}):
        if r.column_name == LOAD_STEP_COLUMN:
            continue
        kind = keys.get((r.table_name, r.column_name))
        try:
            col = catalog.make_column(r.column_name, r.full_type, r.is_nullable == "YES", kind == "PRIMARY KEY",
                                      kind == "FOREIGN KEY", r.description)
        except ValueError:  # a type CKMapper does not model (uuid, json, ...): keep it as text
            col = catalog.make_column(r.column_name, "text", r.is_nullable == "YES", kind == "PRIMARY KEY",
                                      kind == "FOREIGN KEY", r.description)
        tables.setdefault(r.table_name, []).append(col)
    for table, cols in tables.items():
        catalog.save_table(schema, table, cols, tdesc.get(table))
        coll, batch, n = catalog.data(schema, table), [], 0
        result = conn.execution_options(stream_results=True).execute(text(f'SELECT * FROM "{schema}"."{table}"'))
        for row in result.mappings():
            batch.append({k: plain(v) for k, v in row.items() if v is not None})
            if len(batch) == 1000:
                coll.insert_many(batch)
                n, batch = n + len(batch), []
        if batch:
            coll.insert_many(batch)
            n += len(batch)
        print(f"  {schema}.{table:30} {len(cols):3} columns, {n:7} rows")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--replace", action="store_true")
    args = ap.parse_args()
    if not settings.database_url:
        sys.exit("Set DATABASE_URL in backend/.env to the old PostgreSQL connection string first.")
    mdb = mongo_db()
    filled = [t for t in TABLES + ["counters", catalog.CATALOG] if mdb[t].estimated_document_count()]
    if filled and not args.replace:
        sys.exit(f"MongoDB already has data in: {', '.join(filled)}. Run with --replace to overwrite it.")
    engine = create_engine(settings.database_url, pool_pre_ping=True)
    with engine.connect() as conn:
        for t in TABLES + ["counters"]:
            mdb[t].delete_many({})
        for ns in {d["namespace"] for d in mdb[catalog.CATALOG].find({}, {"namespace": 1})}:
            catalog.drop_namespace(ns)
        schemas = [r[0] for r in conn.execute(text("SELECT schema_name FROM information_schema.schemata"))]
        app_tables = {r[0] for r in conn.execute(text("SELECT table_name FROM information_schema.tables "
                                                      "WHERE table_schema = 'app'"))}
        print("App records:")
        copy_app_records(conn, mdb, app_tables)
        print("Schemas and data being mapped:")
        for s in sorted(s for s in schemas if s == "global_schema" or s.startswith("src_")):
            copy_schema(conn, s)
    ensure_indexes(mdb)
    print("Indexes created; done. PostgreSQL was not changed.")


if __name__ == "__main__":
    main()
