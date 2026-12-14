import pytest

from app.combiner import combine, shortlist
from app.matchers import ColumnInfo
from app.matchers.name import name_score
from app.matchers.values import jaccard, type_compat, values_score
from app.settings_store import AppSettings, effective_settings


def col(name, dtype="text", table="t", **kw):
    return ColumnInfo(table=table, name=name, data_type=dtype, **kw)


def prof(distinct_ratio=1.0, null_rate=0.0, **kw):
    return {"distinct_ratio": distinct_ratio, "null_rate": null_rate, "row_count": 10, **kw}


def test_name_matcher_handles_cryptic_names():
    target = col("birth_date", "date")
    assert name_score(col("bd"), target) >= 0.8                    # initials
    assert name_score(col("birth_date"), target) == 1.0
    assert name_score(col("birthDate"), target) == 1.0             # camelCase
    assert name_score(col("gndr"), col("gender")) > 0.7            # dropped vowels
    assert name_score(col("adm_dt"), target) < 0.5


def test_type_compat_and_jaccard():
    assert type_compat("date", "date") == 1.0
    assert type_compat("date", "integer") == 0.0
    assert type_compat("integer", "bigint") == 1.0
    assert jaccard(["a", "b"], ["b", "c"]) == pytest.approx(1 / 3)


def test_values_score_without_target_data_is_damped_and_incompatible_is_zero():
    target = col("birth_date", "date")
    s = col("bd", "date", profile=prof())
    assert 0 < values_score(s, target) < 0.8
    assert values_score(col("x", "integer", profile=prof()), target) == 0.0


def test_values_score_prefers_unique_columns_for_keys():
    target = col("person_id", "integer", is_key=True)
    unique = col("pt_no", "integer", profile=prof(distinct_ratio=1.0))
    repeated = col("ward", "integer", profile=prof(distinct_ratio=0.05))
    assert values_score(unique, target) > values_score(repeated, target)


def test_combine_weights_and_ablation():
    scores = {"name": 0.9, "meaning": 0.3, "values": 0.6}
    assert combine(scores, {"name": 1, "meaning": 1, "values": 1}) == pytest.approx(0.6)
    assert combine(scores, {"name": 1, "meaning": 0, "values": 1}) == pytest.approx(0.75)  # meaning dropped
    assert combine(scores, {"name": 0, "meaning": 0, "values": 0}) == 0.0


def test_shortlist_top_k():
    per = [{"name": 0.1}, {"name": 0.9}, {"name": 0.5}]
    assert shortlist(per, {"name": 1}, 2) == [1, 2]


def test_settings_validation_and_project_overrides():
    with pytest.raises(ValueError):
        AppSettings(tau_low=0.9, tau_high=0.5)
    with pytest.raises(ValueError):
        AppSettings(weights={"name": 1})
    assert AppSettings().tau_high == 0.70 and AppSettings().question_budget is None  # no limit by default
    assert AppSettings(question_budget=25).question_budget == 25
