"""Column profiling: type, null rate, distinct ratio, range, format shape, sample values.

Reads the documents of a table once and computes every column's statistics in Python. Values are compared and
sampled in their text form (as PostgreSQL's ::text writes them), so dates look like 1985-03-12.
"""
from collections import Counter

from app.config import settings
from app.models import Profile, Source
from app.schemas import catalog
from app.schemas.catalog import INT_TYPES, NUM_TYPES, TS_TYPES, to_text
from app.store import Session

_RANGE_TYPES = set(INT_TYPES) | set(NUM_TYPES) | {"date"} | set(TS_TYPES)
_SHAPE_MAX = 40


def column_shape(value: str) -> str:
    """Format shape of a value: digits -> 9, letters -> A, everything else kept ('1985-03-12' -> '9999-99-99')."""
    out = []
    for ch in value[:_SHAPE_MAX]:
        out.append("9" if ch.isdigit() else "A" if ch.isalpha() else ch)
    return "".join(out)


def _format_summary(samples: list[str]) -> dict | None:
    if not samples:
        return None
    counts = Counter(column_shape(s) for s in samples)
    shape, n = counts.most_common(1)[0]
    return {"pattern": shape, "coverage": round(n / len(samples), 3)}


def profile_table(namespace: str, table: str, columns: list[dict], n_samples: int) -> dict[str, dict]:
    stats = {c["name"]: {"non_null": 0, "distinct": set(), "samples": [], "min": None, "max": None} for c in columns}
    types = {c["name"]: c["data_type"] for c in columns}
    total = 0
    for doc in catalog.data(namespace, table).find({}, {c["name"]: 1 for c in columns}):
        total += 1
        for name, st in stats.items():
            v = doc.get(name)
            if v is None:
                continue
            st["non_null"] += 1
            t = to_text(v, types[name])
            if t not in st["distinct"]:
                st["distinct"].add(t)
                if len(st["samples"]) < n_samples:
                    st["samples"].append(t)
            if types[name] in _RANGE_TYPES and not isinstance(v, (str, bool)):
                if st["min"] is None or v < st["min"]:
                    st["min"] = v
                if st["max"] is None or v > st["max"]:
                    st["max"] = v

    result: dict[str, dict] = {}
    for c in columns:
        st, name = stats[c["name"]], c["name"]
        non_null, distinct = st["non_null"], len(st["distinct"])
        result[name] = {
            "data_type": c["data_type"],
            "row_count": total,
            "null_count": total - non_null,
            "null_rate": round((total - non_null) / total, 4) if total else 0.0,
            "distinct_count": distinct,
            "distinct_ratio": round(distinct / non_null, 4) if non_null else 0.0,
            "min": to_text(st["min"], types[name]),
            "max": to_text(st["max"], types[name]),
            "samples": st["samples"],
            "format": _format_summary(st["samples"]),
        }
    return result


def profile_source(db: Session, source: Source, n_samples: int | None = None) -> int:
    """(Re)profile every column of a source and store the result. Returns the number of columns."""
    n_samples = n_samples or settings.default_sample_values
    profiles: list[Profile] = []
    for t in catalog.list_tables(source.schema_name):
        for col, prof in profile_table(source.schema_name, t["table"], t["columns"], n_samples).items():
            profiles.append(Profile(source_id=source.id, table_name=t["table"], column_name=col, profile=prof))
    db.delete_many(Profile, {"source_id": source.id})
    db.add_all(profiles)
    db.commit()
    return len(profiles)
