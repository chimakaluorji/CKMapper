"""Tiny built-in demo: global person table + source clinic_b.patients (50 synthetic rows).

Default settings should make `bd` vs `adm_dt` (both dates) an ambiguous match, so the decision dialog appears.
"""
import random
from datetime import date, datetime, timedelta, timezone

from app.models import Source
from app.profiler import profile_source
from app.schemas import catalog
from app.schemas.catalog import make_column
from app.schemas.util import GLOBAL_SCHEMA
from app.store import Session

DEMO_SOURCE = "clinic_b"
PERSON = [
    make_column("person_id", "integer", is_pk=True, description="Unique identifier of the person."),
    make_column("birth_date", "date", description="Date of birth of the person."),
    make_column("gender", "varchar(10)", description="Sex of the person: M or F."),
]


def _day(d: date) -> datetime:
    return datetime(d.year, d.month, d.day, tzinfo=timezone.utc)


def _patients(n: int = 50) -> list[dict]:
    rng = random.Random(764)
    rows = []
    for i in range(n):
        born = date(1940, 1, 1) + timedelta(days=rng.randint(0, 365 * 65))
        admitted = date(2021, 1, 1) + timedelta(days=rng.randint(0, 365 * 3))
        rows.append({"pt_no": 1001 + i, "bd": _day(born), "gndr": rng.choice(["M", "F"]), "adm_dt": _day(admitted)})
    return rows


def seed_demo(db: Session) -> dict:
    """Idempotent: resets the demo tables each time."""
    existing = catalog.get_table(GLOBAL_SCHEMA, "person")
    if existing and {c["name"] for c in existing["columns"]} != {"person_id", "birth_date", "gender"}:
        raise FileExistsError(
            "global_schema.person already exists with different columns (for example from an OMOP import). "
            "The demo needs its own simple person table, so it cannot be loaded on top of it."
        )
    if existing is None:
        catalog.save_table(GLOBAL_SCHEMA, "person", PERSON, "A person who is a patient in the data set.")

    namespace = f"src_{DEMO_SOURCE}"
    catalog.save_table(namespace, "patients", [make_column("pt_no", "integer"), make_column("bd", "date"),
                                               make_column("gndr", "varchar(1)"), make_column("adm_dt", "date")])
    catalog.data(namespace, "patients").insert_many(_patients())

    source = db.first(Source, {"name": DEMO_SOURCE})
    if source is None:
        source = Source(name=DEMO_SOURCE, schema_name=namespace, description="Demo clinic source (synthetic data)")
        db.add(source)
        db.commit()
    columns = profile_source(db, source)
    return {"source_id": source.id, "source": DEMO_SOURCE, "profiled_columns": columns, "rows": 50}
