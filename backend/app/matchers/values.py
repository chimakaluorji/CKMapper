"""Values matcher: type compatibility, key-likeness, value shape and (when the target holds data) value overlap.

Target tables are usually empty before loading, so the score has two modes:
- target has no profile: type compatibility, plus whether a key column looks like a key (unique, no nulls);
- target has a profile (already loaded data): adds format-shape agreement, range overlap and Jaccard of sample values.
"""
from app.matchers.base import ColumnInfo, type_family

NAME = "values"

# (target family, source family) -> compatibility. Same family = 1; castable = partial; else 0.
_COMPAT = {
    ("int", "num"): 0.4, ("num", "int"): 0.8, ("date", "ts"): 0.8, ("ts", "date"): 0.7,
    ("text", "int"): 0.3, ("text", "num"): 0.3, ("text", "date"): 0.3, ("text", "ts"): 0.3, ("text", "bool"): 0.3,
    ("int", "text"): 0.2, ("num", "text"): 0.2, ("date", "text"): 0.3, ("ts", "text"): 0.3, ("bool", "text"): 0.3,
    ("bool", "int"): 0.3,
}


def type_compat(target: str, source: str) -> float:
    a, b = type_family(target), type_family(source)
    if a == b:
        return 1.0 if a != "other" else (1.0 if target.lower() == source.lower() else 0.2)
    return _COMPAT.get((a, b), 0.0)


def jaccard(a: list[str], b: list[str]) -> float:
    sa, sb = set(a), set(b)
    return len(sa & sb) / len(sa | sb) if sa and sb else 0.0


def _ranges_overlap(t: dict, s: dict) -> float | None:
    if t.get("min") is None or s.get("min") is None:
        return None
    try:
        lo, hi = max(float(t["min"]), float(s["min"])), min(float(t["max"]), float(s["max"]))
        span = max(float(t["max"]), float(s["max"])) - min(float(t["min"]), float(s["min"]))
        return 1.0 if span == 0 else max(0.0, (hi - lo) / span)
    except ValueError:
        # dates / timestamps compare lexicographically in ISO format
        lo, hi = max(t["min"], s["min"]), min(t["max"], s["max"])
        return 1.0 if lo <= hi else 0.0


def values_score(source: ColumnInfo, target: ColumnInfo) -> float:
    compat = type_compat(target.data_type, source.data_type)
    if compat == 0:
        return 0.0
    sp, tp = source.profile, target.profile
    target_has_data = bool(tp and tp.get("row_count"))
    if not target_has_data:
        compat *= 0.7  # type agreement alone is weak evidence when the target holds no data to compare
    if sp is None:
        return round(compat * 0.7, 4)

    parts = [compat]
    if target.is_key:
        parts.append(max(0.0, sp["distinct_ratio"] - sp["null_rate"]))  # a key should be unique and complete
    if tp and tp.get("row_count"):
        sf, tf = sp.get("format"), tp.get("format")
        if sf and tf:
            parts.append(1.0 if sf["pattern"] == tf["pattern"] else 0.0)
        ov = _ranges_overlap(tp, sp)
        if ov is not None:
            parts.append(ov)
        parts.append(jaccard(sp.get("samples", []), tp.get("samples", [])))
    return round(sum(parts) / len(parts), 4)


class ValuesMatcher:
    name = NAME

    def score(self, target: ColumnInfo, sources: list[ColumnInfo]) -> list[float]:
        return [values_score(src, target) for src in sources]
