"""Evaluation sandbox: re-deciding with other thresholds / matchers writes nothing and leaves the live match alone."""
import pytest

from app.experiments import sandbox
from app.experiments.sandbox import MATCHERS, Item
from app.models import Candidate, MatchResult, Project, Source
from app.store import Session


def item(gc, cands, scores):
    return Item(source_id=1, gt="person", gc=gc, is_key=False, g_type="text", cands=[("t", c) for c in cands],
                cand_types=["text"] * len(cands), scored=[dict(zip(MATCHERS, s)) for s in scores])


@pytest.fixture()
def setup(mdb, monkeypatch):
    sandbox._cache.clear()
    items = [
        item("name", ["nm", "x"], [(0.9, 0.8, 0.7), (0.1, 0.1, 0.1)]),        # clear: combined 0.80
        item("city", ["ci", "y"], [(0.9, 0.2, 0.5), (0.2, 0.7, 0.5)]),         # name and meaning disagree
    ]
    monkeypatch.setattr(sandbox, "precompute", lambda db, p: (items, None))
    with Session() as db:
        db.add(Source(name="src", schema_name="src_1"))
        p = Project(name="P", source_ids=[1], global_tables=["person"], params={})
        db.add(p)
        db.commit()
        r = MatchResult(project_id=p.id, source_id=1, global_table="person", global_column="name", is_key=False,
                        action="ask", reason="live", disagreement=False, priority=0.0, llm_used=True)
        db.add(r)
        db.flush()
        db.add(Candidate(result_id=r.id, source_table="t", source_column="nm", scores={}, combined=0.8, rank=1,
                         llm_rank=1, rationale=None, is_top=True))
        db.commit()
        return p.id


def test_lower_tau_high_accepts_and_is_compared_with_the_live_match(setup, mdb):
    before = {c: mdb[c].count_documents({}) for c in mdb.list_collection_names()}
    with Session() as db:
        p = db.get(Project, setup)
        strict = sandbox.run_sandbox(db, p, 0.85, 0.30, {})
        loose = sandbox.run_sandbox(db, p, 0.75, 0.30, {})
    assert strict["summary"]["accept"] == 0 and strict["summary"]["ask"] == 2
    row = {r["global"]: r for r in loose["rows"]}
    assert row["person.name"]["decision"] == "accept" and row["person.name"]["best"] == "t.nm"
    assert row["person.name"]["live"] == {"decision": "ask", "column": "t.nm"} and row["person.name"]["differs"]
    assert row["person.city"]["decision"] == "ask" and row["person.city"]["disagreement"]
    assert loose["summary"]["differs_from_live"] == 1
    assert before == {c: mdb[c].count_documents({}) for c in mdb.list_collection_names()}   # nothing written


def test_switching_matchers_off_changes_the_decision(setup):
    with Session() as db:
        p = db.get(Project, setup)
        only_name = sandbox.run_sandbox(db, p, 0.85, 0.30, {"meaning": False, "values": False})
    row = {r["global"]: r for r in only_name["rows"]}
    assert only_name["params"]["matchers"] == ["name"]
    assert row["person.city"]["decision"] == "accept"      # one matcher cannot disagree with itself


def test_bad_settings_are_refused(setup):
    with Session() as db:
        p = db.get(Project, setup)
        with pytest.raises(ValueError, match="tau_low must be smaller"):
            sandbox.run_sandbox(db, p, 0.5, 0.6, {})
        with pytest.raises(ValueError, match="at least one matcher"):
            sandbox.run_sandbox(db, p, 0.85, 0.3, {m: False for m in MATCHERS})
