"""The loader on an in-memory MongoDB: tagged inserts, exact undo, all-or-nothing on bad values and key clashes."""
from datetime import datetime, timezone

import pytest

from app.loader import engine as loader
from app.loader.engine import LoadError, column_info, count_violations, delete_load_rows, run_load
from app.loadgen import ColMap
from app.schemas import catalog
from app.schemas.catalog import make_column

G, S = "global_schema", "src_test"


@pytest.fixture()
def tables(mdb):
    catalog.save_table(G, "person", [make_column("person_id", "integer", is_pk=True), make_column("birth_date", "date"),
                                     make_column("gender", "varchar(1)", nullable=False)])
    catalog.save_table(S, "patients", [make_column("pt_no", "integer"), make_column("bd", "text"),
                                       make_column("gndr", "text")])
    catalog.data(S, "patients").insert_many([{"pt_no": 1, "bd": "1990-01-02", "gndr": "M"},
                                             {"pt_no": 2, "bd": "1985-05-06", "gndr": "F"},
                                             {"pt_no": 3, "gndr": "F"}])
    return mdb


def cols():
    gi, si = column_info(G, "person"), column_info(S, "patients")
    pairs = [("person_id", "pt_no"), ("birth_date", "bd"), ("gender", "gndr")]
    return [ColMap(gc, sc, gi[gc][0], si[sc][0], gi[gc][1]) for gc, sc in pairs]


def person(filt=None):
    return list(catalog.data(G, "person").find(filt or {}))


def test_load_tags_rows_converts_values_and_revert_deletes_exactly_one_load(tables):
    assert run_load(G, "person", S, "patients", cols(), load_step_id=101) == 3
    first = next(d for d in person() if d["person_id"] == 1)
    assert first["birth_date"] == datetime(1990, 1, 2, tzinfo=timezone.utc) and first["load_step_id"] == 101
    assert "birth_date" not in next(d for d in person() if d["person_id"] == 3)  # NULL stays absent
    catalog.data(S, "patients").update_many({}, {"$inc": {"pt_no": 10}})  # another batch with other keys
    assert run_load(G, "person", S, "patients", cols(), load_step_id=102) == 3
    assert len(person()) == 6 and len(person({"load_step_id": 101})) == 3
    assert delete_load_rows(G, "person", 101) == 3
    assert len(person()) == 3 and not person({"load_step_id": 101}) and len(person({"load_step_id": 102})) == 3


def test_violations_are_found_and_nothing_is_written(tables):
    catalog.data(S, "patients").insert_many([{"pt_no": 4, "bd": "not a date", "gndr": "M"},
                                             {"pt_no": 5, "bd": "1999-01-01"}])
    bad = count_violations(S, "patients", cols())
    assert {(b["source_column"], b["rows"]) for b in bad} == {("bd", 1), ("gndr", 1)}
    with pytest.raises(LoadError) as e:
        run_load(G, "person", S, "patients", cols(), 7)
    assert "Nothing was written" in str(e.value) and e.value.violations
    assert person() == []


def test_duplicate_primary_keys_are_refused_like_the_database_did(tables):
    catalog.data(S, "patients").update_many({}, {"$set": {"pt_no": 1}})
    with pytest.raises(LoadError, match="duplicate key.*Nothing was written"):
        run_load(G, "person", S, "patients", cols(), 9)
    assert person() == []
    catalog.data(S, "patients").update_many({}, {"$inc": {"pt_no": 0}})


def test_unmapped_not_null_column_is_refused(tables):
    only_id = [c for c in cols() if c.global_column == "person_id"]
    with pytest.raises(LoadError, match='"gender".*not-null'):
        run_load(G, "person", S, "patients", only_id, 11)
    assert person() == []


def test_a_write_that_fails_halfway_is_undone(tables, monkeypatch):
    real = catalog.data

    class Flaky:
        def __init__(self, coll):
            self.coll, self.calls = coll, 0

        def insert_many(self, docs, **kw):
            self.calls += 1
            if self.calls == 2:
                raise RuntimeError("connection reset")
            return self.coll.insert_many(docs, **kw)

        def __getattr__(self, name):
            return getattr(self.coll, name)

    flaky = Flaky(real(G, "person"))
    monkeypatch.setattr(loader, "BATCH", 1)
    monkeypatch.setattr(catalog, "data", lambda ns, t: flaky if (ns, t) == (G, "person") else real(ns, t))
    with pytest.raises(LoadError, match="connection reset.*Nothing was written"):
        run_load(G, "person", S, "patients", cols(), 13)
    assert real(G, "person").count_documents({}) == 0
