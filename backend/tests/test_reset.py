"""Settings > Reset everything: back to a fresh install, keeping only the login accounts."""
import pytest
from fastapi import HTTPException

from app.api.settings import reset_everything
from app.models import Run
from app.store import Session


def _fill(mdb):
    mdb["users"].insert_one({"_id": 1, "email": "admin@admin.ca"})
    mdb["counters"].insert_many([{"_id": "users", "seq": 1}, {"_id": "projects", "seq": 4}, {"_id": "runs", "seq": 3}])
    mdb["projects"].insert_one({"_id": 4, "name": "p"})
    mdb["settings"].insert_one({"_id": 1, "tau_high": 0.5})
    mdb["catalog_tables"].insert_one({"_id": "global_schema.person", "namespace": "global_schema", "table": "person"})
    mdb["global_schema.person"].insert_one({"person_id": 1})
    mdb["src_mimic.patients"].insert_one({"subject_id": 7})


def test_reset_drops_everything_but_users(mdb):
    _fill(mdb)
    with Session() as db:
        out = reset_everything({"confirm": "RESET"}, db)
    assert out["ok"]
    assert "global_schema.person" in out["collections"] and "src_mimic.patients" in out["collections"]
    assert mdb["users"].count_documents({}) == 1
    assert list(mdb["counters"].find()) == [{"_id": "users", "seq": 1}]
    for name in ("projects", "settings", "catalog_tables", "global_schema.person", "src_mimic.patients"):
        assert mdb[name].count_documents({}) == 0
    with Session() as db:                       # new ids start from 1 again
        db.add(run := Run(project_id=1, status="done", use_llm=False))
        db.commit()
        assert run.id == 1


def test_reset_needs_the_confirmation_word(mdb):
    _fill(mdb)
    with Session() as db, pytest.raises(HTTPException) as e:
        reset_everything({"confirm": "yes"}, db)
    assert e.value.status_code == 400 and mdb["projects"].count_documents({}) == 1


def test_reset_refuses_while_a_run_is_active(mdb):
    _fill(mdb)
    mdb["runs"].insert_one({"_id": 3, "project_id": 4, "status": "running", "use_llm": False})
    with Session() as db, pytest.raises(HTTPException) as e:
        reset_everything({"confirm": "RESET"}, db)
    assert e.value.status_code == 409 and mdb["projects"].count_documents({}) == 1
