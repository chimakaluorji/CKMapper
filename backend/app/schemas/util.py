"""Identifier handling for table, column and source names."""
import re

GLOBAL_SCHEMA = "global_schema"   # namespace of the global (target) schema: collections global_schema.<table>
LOAD_STEP_COLUMN = "load_step_id"  # every loaded document carries the id of the load step that wrote it

_SOURCE_NAME = re.compile(r"^[a-z][a-z0-9_]{0,40}$")


def validate_source_name(raw: str) -> str:
    name = (raw or "").strip().lower()
    if not _SOURCE_NAME.match(name):
        raise ValueError(
            "Source name must start with a letter and use only lowercase letters, digits and underscores (max 41 chars)."
        )
    return name


def sanitize_identifier(raw: str, fallback: str = "col") -> str:
    """'Fiscal year' -> fiscal_year; camelCase keeps its word boundaries: 'MaxCIDAContr' -> max_cida_contr,
    'AgencyID' -> agency_id (ALLCAPS and lowercase names are unchanged)."""
    s = re.sub(r"([a-z0-9])([A-Z])", r"\1_\2", (raw or "").strip())
    s = re.sub(r"([A-Z]+)([A-Z][a-z])", r"\1_\2", s)
    s = re.sub(r"[^a-z0-9]+", "_", s.lower()).strip("_")
    if not s:
        s = fallback
    if s[0].isdigit():
        s = "c_" + s
    return s[:60]


def unique_names(raw_names: list[str]) -> list[str]:
    out, seen = [], set()
    for i, raw in enumerate(raw_names):
        base = sanitize_identifier(raw, f"col_{i + 1}")
        name, n = base, 2
        while name in seen:
            name = f"{base}_{n}"
            n += 1
        seen.add(name)
        out.append(name)
    return out
