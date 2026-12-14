"""Read (not run) the SQL that CKMapper accepts: table definitions and data dumps.

Understood: CREATE TABLE (columns, NOT NULL, inline or table-level PRIMARY KEY / FOREIGN KEY), ALTER TABLE ... ADD
[CONSTRAINT n] PRIMARY KEY / FOREIGN KEY, COMMENT ON TABLE / COLUMN, and INSERT INTO ... [(columns)] VALUES (...), ...
as written by `pg_dump --inserts`. Everything else (SET, indexes, sequences, owners, ...) is ignored, so nothing in an
uploaded file is ever executed.
"""
import re

_IDENT = r'(?:"[^"]+"|[A-Za-z_][\w$]*)'
_QNAME = rf"(?:{_IDENT}\s*\.\s*)?({_IDENT})"   # optional schema, captures the table


def ident(s: str) -> str:
    s = s.strip()
    return s[1:-1] if s.startswith('"') else s.lower()


def split_statements(sql: str) -> list[str]:
    """Split on semicolons outside quotes and comments."""
    out, buf, i, n = [], [], 0, len(sql)
    while i < n:
        ch = sql[i]
        if ch == "-" and sql.startswith("--", i):
            j = sql.find("\n", i)
            i = n if j < 0 else j + 1
            continue
        if ch == "/" and sql.startswith("/*", i):
            j = sql.find("*/", i + 2)
            i = n if j < 0 else j + 2
            continue
        if ch in "'\"":
            j = i + 1
            while j < n:
                if sql[j] == ch:
                    if j + 1 < n and sql[j + 1] == ch:  # doubled quote inside the literal
                        j += 2
                        continue
                    break
                j += 1
            buf.append(sql[i:j + 1])
            i = j + 1
            continue
        if ch == ";":
            stmt = "".join(buf).strip()
            if stmt:
                out.append(stmt)
            buf = []
        else:
            buf.append(ch)
        i += 1
    stmt = "".join(buf).strip()
    if stmt:
        out.append(stmt)
    return out


def _split_top(s: str, sep: str = ",") -> list[str]:
    """Split at commas that are not inside parentheses or quotes."""
    parts, depth, buf, q = [], 0, [], None
    for ch in s:
        if q:
            buf.append(ch)
            if ch == q:
                q = None
            continue
        if ch in "'\"":
            q = ch
        elif ch == "(":
            depth += 1
        elif ch == ")":
            depth -= 1
        if ch == sep and depth == 0:
            parts.append("".join(buf).strip())
            buf = []
        else:
            buf.append(ch)
    if "".join(buf).strip():
        parts.append("".join(buf).strip())
    return parts


def _cols(s: str) -> list[str]:
    return [ident(c) for c in _split_top(s)]


_TYPE_RE = re.compile(r"^((?:double precision|character varying|timestamp (?:with|without) time zone|[a-z][a-z0-9_]*)"
                      r"(?:\s*\(\s*\d+\s*(?:,\s*\d+\s*)?\))?)", re.I)


def parse_schema(sql: str) -> dict[str, dict]:
    """table -> {columns: [{name, type, nullable, pk, fk}], pk: set, fk: set, description, comments: {col: text}}"""
    tables: dict[str, dict] = {}
    for st in split_statements(sql):
        m = re.match(rf"create\s+(?:unlogged\s+)?table\s+(?:if\s+not\s+exists\s+)?{_QNAME}\s*\((.*)\)\s*[^)]*$", st, re.I | re.S)
        if m:
            name = ident(m.group(1))
            t = tables.setdefault(name, {"columns": [], "pk": set(), "fk": set(), "description": None, "comments": {}})
            for part in _split_top(m.group(2)):
                low = part.lower()
                k = re.match(r"(?:constraint\s+\S+\s+)?(primary\s+key|foreign\s+key|unique|check)\s*\(([^)]*)\)", low)
                if k:
                    if k.group(1).startswith("primary"):
                        t["pk"].update(_cols(part[part.index("(") + 1:part.index(")")]))
                    elif k.group(1).startswith("foreign"):
                        t["fk"].update(_cols(part[part.index("(") + 1:part.index(")")]))
                    continue
                cm = re.match(rf"({_IDENT})\s+(.*)$", part, re.S)
                if not cm or low.startswith(("constraint", "like ", "exclude")):
                    continue
                rest = cm.group(2).strip()
                tm = _TYPE_RE.match(rest)
                if not tm:
                    continue
                col = ident(cm.group(1))
                tail = rest[tm.end():].lower()
                t["columns"].append({"name": col, "type": tm.group(1), "nullable": "not null" not in tail
                                     and "primary key" not in tail})
                if "primary key" in tail:
                    t["pk"].add(col)
                if "references" in tail:
                    t["fk"].add(col)
            continue
        m = re.match(rf"alter\s+table\s+(?:only\s+)?(?:if\s+exists\s+)?{_QNAME}\s+add\s+(?:constraint\s+\S+\s+)?"
                     r"(primary\s+key|foreign\s+key)\s*\(([^)]*)\)", st, re.I | re.S)
        if m and ident(m.group(1)) in tables:
            key = "pk" if m.group(2).lower().startswith("primary") else "fk"
            tables[ident(m.group(1))][key].update(_cols(m.group(3)))
            continue
        m = re.match(rf"comment\s+on\s+(table|column)\s+((?:{_IDENT}\s*\.\s*)*{_IDENT})\s+is\s+'(.*)'\s*$", st, re.I | re.S)
        if m:
            parts = [ident(p) for p in re.findall(_IDENT, m.group(2))]
            text = m.group(3).replace("''", "'")
            if m.group(1).lower() == "table" and parts[-1] in tables:
                tables[parts[-1]]["description"] = text
            elif m.group(1).lower() == "column" and len(parts) >= 2 and parts[-2] in tables:
                tables[parts[-2]]["comments"][parts[-1]] = text
    return tables


# --------------------------------------------------------------------------------------------- INSERT dumps

def _literal(tok: str):
    """One SQL literal as text (None for NULL). Casts such as '2020-01-01'::date are dropped."""
    tok = re.sub(r"::[\w ]+(\(\d+(,\d+)?\))?$", "", tok.strip())
    if tok.upper() == "NULL":
        return None
    if tok.upper() in ("TRUE", "FALSE"):
        return tok.lower()
    m = re.match(r"^[Ee]?'(.*)'$", tok, re.S)
    if m:
        return m.group(1).replace("''", "'")
    return tok


def parse_inserts(sql: str) -> dict[str, dict]:
    """table -> {columns: [names] or None, rows: [[text or None, ...]]}"""
    out: dict[str, dict] = {}
    for st in split_statements(sql):
        m = re.match(rf"insert\s+into\s+{_QNAME}\s*(\(([^)]*)\))?\s*values\s*(.*)$", st, re.I | re.S)
        if not m:
            continue
        t = out.setdefault(ident(m.group(1)), {"columns": _cols(m.group(3)) if m.group(3) else None, "rows": []})
        for tup in _split_top(m.group(4)):
            tup = tup.strip()
            if tup.startswith("(") and tup.endswith(")"):
                t["rows"].append([_literal(x) for x in _split_top(tup[1:-1])])
    return out
