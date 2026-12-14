import re
from dataclasses import dataclass, field


@dataclass
class ColumnInfo:
    """A column on either side of a mapping (global target or source)."""

    table: str
    name: str
    data_type: str
    description: str | None = None
    is_key: bool = False
    profile: dict | None = None  # source profile (or None for empty global tables)
    samples: list[str] = field(default_factory=list)

    @property
    def ref(self) -> str:
        return f"{self.table}.{self.name}"


def words(identifier: str) -> list[str]:
    """'birthDate' / 'birth_date' / 'BIRTH-DATE' -> ['birth', 'date']"""
    spaced = re.sub(r"([a-z0-9])([A-Z])", r"\1 \2", identifier)
    return [w for w in re.split(r"[^A-Za-z0-9]+", spaced.lower()) if w]


# Type families used to compare a global type with a source type
_FAMILIES = {
    "int": {"smallint", "integer", "bigint", "int", "serial"},
    "num": {"numeric", "decimal", "real", "double precision", "float"},
    "text": {"text", "character varying", "character", "varchar", "char", "string"},
    "date": {"date"},
    "ts": {"timestamp without time zone", "timestamp with time zone", "timestamp", "timestamptz"},
    "bool": {"boolean", "bool"},
}


def type_family(data_type: str) -> str:
    t = (data_type or "").lower().strip()
    for fam, members in _FAMILIES.items():
        if t in members:
            return fam
    return "other"
