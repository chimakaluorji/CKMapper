import pytest

from app.config import settings
from app.deferral import ACCEPT, ASK, REJECT
from app.llm.rerank import Reranker
from app.matchers import ColumnInfo
from app.matching import match_one
from app.revert.engine import RevertError, plan_revert
from app.rules.engine import RuleSet, rule_specs_from_feedback, rules_for
from app.settings_store import AppSettings


def S(no, deps=(), status="accepted"):
    return {"step_no": no, "status": status, "depends_on": list(deps)}


#   1 (key)
#   ├── 2
#   └── 3 ── 5
#   4 (independent of everything)
STEPS = [S(1), S(2, [1]), S(3, [1]), S(4), S(5, [3])]


def test_dependent_revert_rolls_back_only_dependants():
    assert plan_revert(STEPS, 3, "dependent") == ([3, 5], [1, 2, 4])
    assert plan_revert(STEPS, 1, "dependent") == ([1, 2, 3, 5], [4])      # key reverted: its whole subtree, not step 4
    assert plan_revert(STEPS, 4, "dependent") == ([4], [1, 2, 3, 5])
    assert plan_revert(STEPS, 5, "dependent") == ([5], [1, 2, 3, 4])      # a leaf affects nothing else


def test_full_rollback_takes_everything_after_the_step():
    assert plan_revert(STEPS, 3, "full") == ([3, 4, 5], [1, 2])           # independent step 4 goes too
    assert plan_revert(STEPS, 1, "full") == ([1, 2, 3, 4, 5], [])


def test_transitive_chain_and_already_reverted_steps():
    chain = [S(1), S(2, [1]), S(3, [2]), S(4, [3])]
    assert plan_revert(chain, 2, "dependent") == ([2, 3, 4], [1])
    partly = [S(1), S(2, [1], "reverted"), S(3, [1])]
    assert plan_revert(partly, 1, "dependent") == ([1, 3], [])            # step 2 was already reverted: left alone


def test_revert_errors():
    with pytest.raises(RevertError):
        plan_revert([S(1, status="reverted")], 1, "dependent")
    with pytest.raises(RevertError):
        plan_revert(STEPS, 99, "dependent")
    with pytest.raises(RevertError):
        plan_revert(STEPS, 1, "sideways")


# ----------------------------------------------------------------------------------------------- learned rules

COLS = [("patients", "bd"), ("patients", "adm_dt")]
PAYLOAD = {"source_id": 1, "global_table": "person", "global_column": "birth_date",
           "source_table": "patients", "source_column": "adm_dt", "rule_ids": [7]}


def test_wrong_match_with_instruction_makes_avoid_prefer_and_note():
    specs, off = rule_specs_from_feedback(PAYLOAD, "wrong_match", "that is the admission date", "use bd", COLS)
    kinds = {s["kind"]: s for s in specs}
    assert set(kinds) == {"avoid", "prefer", "note"} and off == []
    assert (kinds["avoid"]["source_table"], kinds["avoid"]["source_column"]) == ("patients", "adm_dt")
    assert kinds["prefer"]["source_column"] == "bd"
    assert all(s["global_column"] == "birth_date" and s["source_id"] == 1 for s in specs)


def test_reject_instruction_and_wrong_rule_deactivates_old_rules():
    specs, off = rule_specs_from_feedback(PAYLOAD, "wrong_rule", None, "reject; not collected here", COLS)
    assert [s["kind"] for s in specs] == ["forbid", "note"] and off == [7]


def test_free_text_instruction_is_only_a_note():
    specs, _ = rule_specs_from_feedback(PAYLOAD, "other", None, "dates before 1900 are errors", COLS)
    assert [s["kind"] for s in specs] == ["note"] and "1900" in specs[0]["text"]


class FakeRule:
    def __init__(self, id, kind, gt="person", gc="birth_date", st=None, sc=None, source_id=1, text="t"):
        self.id, self.kind, self.global_table, self.global_column = id, kind, gt, gc
        self.source_table, self.source_column, self.source_id, self.text = st, sc, source_id, text


def test_rules_for_scopes_by_source_and_column():
    rules = [FakeRule(1, "avoid", st="patients", sc="adm_dt"), FakeRule(2, "prefer", st="patients", sc="bd"),
             FakeRule(3, "avoid", gc="gender", st="patients", sc="bd"), FakeRule(4, "note", text="hint", source_id=2)]
    rs = rules_for(rules, 1, "person", "birth_date")
    assert rs.avoid == {("patients", "adm_dt")} and rs.prefer == ("patients", "bd") and rs.ids == [1, 2] and rs.notes == []


# ------------------------------------------------------- the rules change what the agent does (no LLM, no embeddings)

class FixedMatcher:
    def __init__(self, scores):
        self.scores = scores

    def score(self, target, sources):
        return [self.scores[s.name] for s in sources]


def cfg(**kw):
    return AppSettings(llm_provider="stub", **kw)


def src(name):
    return ColumnInfo(table="patients", name=name, data_type="date")


def run(rs=None):
    sources = [src("adm_dt"), src("bd")]
    matchers = {m: FixedMatcher({"adm_dt": 0.6, "bd": 0.5}) for m in ("name", "meaning", "values")}  # below tau_high
    reranker = Reranker(None, "m", 0.0, 5, 0, 0, lambda row: None)
    return sources, match_one(ColumnInfo("person", "birth_date", "date"), sources, cfg(), matchers, reranker, rs)


def test_without_rules_the_wrong_column_wins_and_asks():
    sources, r = run()
    assert sources[r["top_idx"]].name == "adm_dt" and r["decision"].action == ASK


def test_avoid_plus_prefer_rule_accepts_the_right_column_without_asking():
    rs = RuleSet(avoid={("patients", "adm_dt")}, prefer=("patients", "bd"), ids=[1, 2], prefer_id=2)
    sources, r = run(rs)
    assert sources[r["top_idx"]].name == "bd"
    assert r["decision"].action == ACCEPT and "learned rule #2" in r["decision"].reason and r["by_rule"]


def test_avoid_alone_drops_the_candidate():
    rs = RuleSet(avoid={("patients", "adm_dt")}, ids=[1])
    sources, r = run(rs)
    assert [sources[i].name for i in r["short"]] == ["bd"]


class CountingReranker(Reranker):
    def __init__(self):
        super().__init__(None, "m", 0.0, 5, 0, 0, lambda row: None)
        self.calls = 0

    def rerank(self, target, candidates, purpose="rerank", guidance=None):
        self.calls += 1
        return super().rerank(target, candidates, purpose, guidance)


def run_with(scores):
    sources = [src("adm_dt"), src("bd")]
    matchers = {m: FixedMatcher(scores) for m in ("name", "meaning", "values")}
    rr = CountingReranker()
    return sources, match_one(ColumnInfo("person", "birth_date", "date"), sources, cfg(), matchers, rr), rr


def test_clear_match_skips_the_llm_and_accepts():
    sources, r, rr = run_with({"adm_dt": 0.2, "bd": 0.95})       # high score, all matchers agree on bd
    assert rr.calls == 0 and sources[r["top_idx"]].name == "bd" and r["decision"].action == ACCEPT
    assert "LLM skipped" in r["outcome"].note and not r["outcome"].used_llm


def test_uncertain_match_still_goes_to_the_llm():
    _, r, rr = run_with({"adm_dt": 0.6, "bd": 0.5})               # between tau_low and tau_high
    assert rr.calls == 1 and r["decision"].action == ASK


def test_forbid_rule_rejects():
    sources, r = run(RuleSet(forbid=True, forbid_id=3, ids=[3]))
    assert r["decision"].action == REJECT and "learned rule #3" in r["decision"].reason
