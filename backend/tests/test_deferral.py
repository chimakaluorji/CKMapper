from app.deferral import (
    ACCEPT, ASK, AUTO_ACCEPT, AUTO_REJECT, REJECT,
    Decision, apply_budget, decide, matchers_agree_on, matchers_disagree, question_priority,
)

M = ["name", "meaning", "values"]
HI, LO = 0.85, 0.30


def cands(*rows):
    return [dict(zip(M, r)) for r in rows]


AGREE_STRONG = cands((0.95, 0.9, 0.9), (0.2, 0.3, 0.1))     # all matchers prefer candidate 0
SPLIT = cands((0.9, 0.2, 0.5), (0.2, 0.9, 0.5))              # name prefers 0, meaning prefers 1
WEAK = cands((0.1, 0.1, 0.1), (0.05, 0.1, 0.1))


def test_accept_when_high_and_matchers_agree():
    d = decide(0, 0.92, AGREE_STRONG, M, HI, LO)
    assert d.action == ACCEPT and not d.disagreement


def test_reject_below_tau_low():
    assert decide(0, 0.12, WEAK, M, HI, LO).action == REJECT


def test_ask_in_the_middle():
    assert decide(0, 0.55, AGREE_STRONG, M, HI, LO).action == ASK


def test_disagreement_always_asks_even_with_high_score():
    d = decide(0, 0.95, SPLIT, M, HI, LO)
    assert d.action == ASK and d.disagreement


def test_disagreement_rule_can_be_switched_off():
    d = decide(0, 0.95, SPLIT, M, HI, LO, disagreement_rule=False)
    assert d.action == ASK            # high score but matchers still do not agree on the top candidate
    d = decide(0, 0.2, SPLIT, M, HI, LO, disagreement_rule=False)
    assert d.action == REJECT         # with the rule off, a low score is rejected instead of asked


def test_no_candidates_rejects():
    assert decide(None, 0.0, [], M, HI, LO).action == REJECT


def test_ties_do_not_count_as_disagreement():
    tied = cands((0.9, 0.6, 0.5), (0.2, 0.5, 0.5))   # values matcher cannot tell them apart
    assert not matchers_disagree(tied, M)
    assert matchers_agree_on(0, tied, M)


def test_single_matcher_never_disagrees():
    assert not matchers_disagree(SPLIT, ["name"])


def test_key_questions_come_first():
    assert question_priority(True, 0.5, False) > question_priority(False, 0.5, True)
    assert question_priority(False, 0.5, True) > question_priority(False, 0.5, False)


def _item(source_id, score, key=False):
    return {"decision": Decision(ASK, "x"), "priority": question_priority(key, score, False),
            "top_score": score, "source_id": source_id}


def test_budget_keeps_highest_priority_questions_per_source():
    items = [_item(1, 0.5, key=True), _item(1, 0.55), _item(1, 0.2), _item(2, 0.5)]
    apply_budget(items, budget=1, tau_low=LO)
    assert [i["decision"].action for i in items] == [ASK, AUTO_ACCEPT, AUTO_REJECT, ASK]


def test_budget_zero_and_unlimited():
    items = [_item(1, 0.5), _item(1, 0.4)]
    apply_budget(items, budget=0, tau_low=LO)
    assert all(i["decision"].action == AUTO_ACCEPT for i in items)
    items = [_item(1, 0.5), _item(1, 0.4)]
    apply_budget(items, budget=None, tau_low=LO)
    assert all(i["decision"].action == ASK for i in items)
