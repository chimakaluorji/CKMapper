"""Import a DDL file into the global schema; load CSV / .sql files into a source. Everything is stored in MongoDB:
table definitions in the catalog, rows in one collection per table (see schemas/catalog.py)."""
import csv
import io
import re
from datetime import date

from app.schemas import catalog
from app.schemas.catalog import GLOBAL_SCHEMA, from_text, make_column
from app.schemas.sqlparse import parse_inserts, parse_schema
from app.schemas.util import sanitize_identifier, unique_names

BATCH = 10000  # rows per insert: large unordered batches are several times faster against a hosted cluster

# ---------------------------------------------------------------- SQL files


def prepare_global_ddl(sql: str) -> str:
    """OHDSI DDL uses @cdmDatabaseSchema as a template placeholder."""
    return re.sub(r"@cdmDatabaseSchema", GLOBAL_SCHEMA, sql, flags=re.IGNORECASE)


def _define(namespace: str, parsed: dict[str, dict], keep_data: bool = False) -> list[str]:
    """Write the parsed CREATE TABLE definitions to the catalog. Returns the table names."""
    names = []
    for name, t in parsed.items():
        if not t["columns"]:
            continue
        table = sanitize_identifier(name, "table")
        cols = []
        for c in t["columns"]:
            try:
                cols.append(make_column(sanitize_identifier(c["name"]), c["type"], c["nullable"], c["name"] in t["pk"],
                                        c["name"] in t["fk"], t["comments"].get(c["name"])))
            except ValueError as e:
                raise ValueError(f"{name}.{c['name']}: {e}") from e
        catalog.save_table(namespace, table, cols, t["description"], keep_data=keep_data)
        names.append(table)
    return names


def import_global_ddl(sql: str, replace: bool) -> list[str]:
    """Add the file's tables to the global schema (so several DDL files can be imported one after the other), or with
    `replace` drop the whole global schema first. A table that already exists is refused unless `replace`.
    Returns the names of the tables this file defined."""
    parsed = parse_schema(prepare_global_ddl(sql))
    if not any(t["columns"] for t in parsed.values()):
        raise ValueError("No CREATE TABLE statement found in the file.")
    if replace:
        catalog.drop_namespace(GLOBAL_SCHEMA)
    else:
        new = {sanitize_identifier(n, "table") for n, t in parsed.items() if t["columns"]}
        clash = sorted(new & set(catalog.table_names(GLOBAL_SCHEMA)))
        if clash:
            raise FileExistsError(f"The global schema already has {', '.join(clash)}. Tick 'Replace existing' to start "
                                  "over, or import a file with other tables.")
    return sorted(_define(GLOBAL_SCHEMA, parsed))


def run_script(namespace: str, sql: str) -> dict:
    """A .sql dump for a source: CREATE TABLE statements define tables, INSERT statements add rows (converted to the
    declared types). Inserts into a table that is neither created here nor already known are refused."""
    created = _define(namespace, parse_schema(sql))
    rows = 0
    for name, ins in parse_inserts(sql).items():
        table = sanitize_identifier(name, "table")
        t = catalog.get_table(namespace, table)
        if t is None:
            raise ValueError(f"INSERT into {name}, but the file does not create that table.")
        types = {c["name"]: c["data_type"] for c in t["columns"]}
        names = [sanitize_identifier(c) for c in ins["columns"]] if ins["columns"] else [c["name"] for c in t["columns"]]
        unknown = [n for n in names if n not in types]
        if unknown:
            raise ValueError(f"INSERT into {name} names unknown column(s): {', '.join(unknown)}.")
        docs = []
        for r in ins["rows"]:
            try:
                docs.append({n: from_text(v, types[n]) for n, v in zip(names, r) if v is not None})
            except ValueError as e:
                raise ValueError(f"INSERT into {name}: value '{e}' does not fit its column type.") from e
        coll = catalog.data(namespace, table)
        for i in range(0, len(docs), BATCH):
            coll.insert_many(docs[i:i + BATCH], ordered=False)
        rows += len(docs)
    if not created and not rows:
        raise ValueError("No CREATE TABLE or INSERT statement found in the file.")
    return {"tables": len(created), "rows": rows}


# ------------------------------------------------------------- descriptions / schema-only


def read_rows(raw: bytes, required: tuple[str, ...]) -> list[dict]:
    """Read a CSV with the given header columns (case-insensitive; extra columns are ignored)."""
    reader = csv.DictReader(io.StringIO(raw.decode("utf-8-sig", errors="replace")))
    heads = {(h or "").strip().lower(): h for h in (reader.fieldnames or [])}
    missing = [h for h in required if h not in heads]
    if missing:
        raise ValueError(f"The CSV needs the columns {', '.join(required)}. Missing: {', '.join(missing)}.")
    return [{h: (row.get(heads[h]) or "").strip() for h in heads} for row in reader]


def apply_descriptions(namespace: str, rows: list[dict]) -> dict:
    """Set table / column descriptions from rows of table, column, description. A row with an empty column describes
    the table. Unknown tables or columns are counted, not fatal."""
    applied = skipped = 0
    for r in rows:
        t, c, d = r["table"].lower(), r["column"].lower(), r["description"]
        if not t or not d:
            continue
        if catalog.set_description(namespace, t, c or None, d):
            applied += 1
        else:
            skipped += 1
    return {"applied": applied, "skipped": skipped}


def create_schema_only_tables(namespace: str, rows: list[dict]) -> dict:
    """Create empty tables from rows of table, column, type (for sources whose data cannot be shared)."""
    tables: dict[str, list[dict]] = {}
    for r in rows:
        t, c = sanitize_identifier(r["table"], "table"), sanitize_identifier(r["column"], "col")
        try:
            tables.setdefault(t, []).append(make_column(c, r["type"] or "text"))
        except ValueError:
            raise ValueError(f"Unsupported column type '{r['type']}' for {r['table']}.{r['column']}.")
    for t, cols in tables.items():
        catalog.save_table(namespace, t, cols)
    return {"tables": len(tables), "columns": sum(len(c) for c in tables.values())}


# ------------------------------------------------------------------ CSV files

_NULLS = {"", "null", "NULL", "NaN", "nan"}
_INT = re.compile(r"^-?(0|[1-9]\d*)$")
_NUM = re.compile(r"^-?\d+\.\d+$|^-?\d+(\.\d+)?[eE][+-]?\d+$")
_DATE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_TS = re.compile(r"^\d{4}-\d{2}-\d{2}[ T]\d{2}:\d{2}(:\d{2}(\.\d+)?)?(Z|[+-]\d{2}(:?\d{2})?)?$")


def is_null(v: str) -> bool:
    return v in _NULLS


def _valid_date(v: str) -> bool:
    try:
        date.fromisoformat(v[:10])
        return True
    except ValueError:
        return False


class TypeInferer:
    """Narrowest column type that holds every value seen (leading-zero numbers stay text)."""

    def __init__(self) -> None:
        self.seen = False
        self.is_int = self.is_num = self.is_bool = self.is_date = self.is_ts = True
        self.big = False

    def add(self, v: str) -> None:
        if is_null(v):
            return
        self.seen = True
        if self.is_int:
            if _INT.match(v) and len(v.lstrip("-")) <= 18:
                if abs(int(v)) > 2_147_483_647:
                    self.big = True
            else:
                self.is_int = False
        if self.is_num and not (_INT.match(v) or _NUM.match(v)):
            self.is_num = False
        if self.is_bool and v.lower() not in ("true", "false"):
            self.is_bool = False
        if self.is_date and not (_DATE.match(v) and _valid_date(v)):
            self.is_date = False
        if self.is_ts and not (_TS.match(v) and _valid_date(v)):
            self.is_ts = False

    def result(self) -> str:
        if not self.seen:
            return "text"
        if self.is_bool:
            return "boolean"
        if self.is_date:
            return "date"
        if self.is_ts:
            return "timestamp"
        if self.is_int:
            return "bigint" if self.big else "integer"
        if self.is_num:
            return "numeric"
        return "text"


def _open_csv(binary_file):
    binary_file.seek(0)
    text_io = io.TextIOWrapper(binary_file, encoding="utf-8-sig", errors="replace", newline="")
    sample = text_io.read(8192)
    text_io.seek(0)
    try:
        delim = csv.Sniffer().sniff(sample, delimiters=",;\t|").delimiter
    except csv.Error:
        delim = ","
    return text_io, csv.reader(text_io, delimiter=delim)


def load_csv(namespace: str, filename: str, binary_file) -> dict:
    """A table named after the file: types inferred in a first pass, then the rows stored as documents (empty cells
    are left out of the document, like NULL)."""
    stem = re.sub(r"\.csv$", "", filename, flags=re.IGNORECASE)
    table = sanitize_identifier(stem, "table")

    text_io, reader = _open_csv(binary_file)
    header = next(reader, None)
    if not header:
        raise ValueError("The CSV file is empty.")
    cols = unique_names(header)
    inferers = [TypeInferer() for _ in cols]
    for row in reader:
        for i, inf in enumerate(inferers):
            if i < len(row):
                inf.add(row[i])
    types = [inf.result() for inf in inferers]
    text_io.detach()

    catalog.save_table(namespace, table, [make_column(c, t) for c, t in zip(cols, types)])
    coll = catalog.data(namespace, table)
    text_io, reader = _open_csv(binary_file)
    next(reader, None)
    n, rows, batch = len(cols), 0, []
    for row in reader:
        if not any(row):
            continue
        row = (row + [""] * n)[:n]
        batch.append({c: from_text(v, t) for c, t, v in zip(cols, types, row) if not is_null(v)})
        if len(batch) == BATCH:
            coll.insert_many(batch, ordered=False)
            rows, batch = rows + len(batch), []
    if batch:
        coll.insert_many(batch, ordered=False)
        rows += len(batch)
    text_io.detach()
    return {"table": table, "rows": rows, "columns": len(cols)}
