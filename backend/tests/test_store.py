"""The MongoDB unit of work (app/store.py), run against an in-memory MongoDB (mongomock): no network, no Atlas."""
import mongomock
import pytest

from app.cascade import delete_project
from app.matching import delete_results
from app.models import Candidate, LlmCache, MatchResult, Project, Run, SettingRow, Step, candidate_order
from app.store import Session


@pytest.fixture()
def mdb():
    return mongomock.MongoClient(tz_aware=True)["ckmapper_test"]


def test_ids_are_given_on_flush_and_continue_from_the_counter(mdb):
    db = Session(mdb)
    a, b = Project(name="a"), Project(name="b")
    db.add_all([a, b])
    assert a.id is None
    db.commit()
    assert (a.id, b.id) == (1, 2)
    db.add(Project(name="c"))
    db.commit()
    assert mdb["counters"].find_one({"_id": "projects"})["seq"] == 3
    assert [p.name for p in Session(mdb).find(Project, sort=[("id", 1)])] == ["a", "b", "c"]


def test_only_changed_fields_are_written(mdb):
    db = Session(mdb)
    r = Run(project_id=1, status="running")
    db.add(r)
    db.commit()
    other = Session(mdb)                     # another request changes a different field meanwhile
    o = other.get(Run, r.id)
    o.error = "set elsewhere"
    other.commit()
    r.status = "paused"                      # this session only changed status
    db.commit()
    doc = mdb["runs"].find_one({"_id": r.id})
    assert (doc["status"], doc["error"]) == ("paused", "set elsewhere")


def test_identity_map_and_rollback(mdb):
    db = Session(mdb)
    s = Step(project_id=1, step_no=1, type="map_column", status="asked", payload={"a": 1})
    db.add(s)
    db.commit()
    assert db.get(Step, s.id) is s and db.first(Step, {"step_no": 1}) is s
    s.status = "accepted"
    db.add(Step(project_id=1, step_no=2, status="asked"))
    db.rollback()
    assert s.status == "asked" and db.count(Step) == 1
    s.status = "rejected"                    # still tracked after the rollback
    db.commit()
    assert Session(mdb).get(Step, s.id).status == "rejected"


def test_text_keys_filters_sort_max_and_aggregate(mdb):
    db = Session(mdb)
    db.add(SettingRow(key="tau_high", value=0.85))
    db.add(LlmCache(key="abc", response="r"))
    for n in (3, 1, 2):
        db.add(Step(project_id=7, step_no=n, status="accepted" if n != 2 else "reverted"))
    db.commit()
    assert db.get(SettingRow, "tau_high").value == 0.85 and db.get(LlmCache, "abc").response == "r"
    assert [x.step_no for x in db.find(Step, {"project_id": 7, "status": {"$ne": "reverted"}}, sort=[("step_no", 1)])] == [1, 3]
    assert db.max(Step, "step_no", {"project_id": 7}) == 3
    db.update_many(LlmCache, {"key": "abc"}, {"$inc": {"hits": 1}})
    assert mdb["llm_cache"].find_one({"_id": "abc"})["hits"] == 1
    agg = db.aggregate(Step, [{"$match": {"project_id": 7}}, {"$group": {"_id": None, "n": {"$sum": 1}}}])
    assert agg[0]["n"] == 3


def test_candidates_are_deleted_with_their_results_and_projects_cascade(mdb):
    db = Session(mdb)
    p = Project(name="p")
    db.add(p)
    db.commit()
    res = MatchResult(project_id=p.id, source_id=1, global_table="person", global_column="birth_date", action="ask")
    db.add(res)
    db.flush()
    db.add_all([Candidate(result_id=res.id, source_table="patients", source_column=c, rank=i, llm_rank=lr)
                for i, (c, lr) in enumerate([("bd", None), ("adm_dt", 1)], 1)])
    db.add(Step(project_id=p.id, step_no=1, status="asked"))
    db.commit()
    assert [c.source_column for c in sorted(db.find(Candidate, {"result_id": res.id}), key=candidate_order)] == ["adm_dt", "bd"]
    assert delete_results(db, {"project_id": p.id, "id": {"$ne": -1}}) == 1 and db.count(Candidate) == 0
    delete_project(db, p)
    assert db.count(Project) == 0 and db.count(Step) == 0
