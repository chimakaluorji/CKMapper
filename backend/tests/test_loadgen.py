import json
from datetime import datetime, timezone

import pytest

from app.loadgen import ColMap, Unconvertible, build_pipeline, convert


def cm(g, s, gt, st, nullable=True):
    return ColMap(g, s, gt, st, nullable)


def test_pipeline_projects_converts_tags_and_merges():
    code = build_pipeline("global_schema", "person", "src_clinic_b", "patients", [
        cm("person_id", "pt_no", "integer", "integer"),
        cm("birth_date", "bd", "date", "text"),
        cm("gender", "gndr", "character varying(10)", "character varying(1)"),
    ])
    assert code.startswith('db.getCollection("src_clinic_b.patients").aggregate(')
    body = json.loads(code[code.index("aggregate(") + len("aggregate("):-1].replace("<load_step_id>", "0"))
    proj = body[0]["$project"]
    assert proj["person_id"] == "$pt_no"                                   # same type: no conversion
    assert proj["birth_date"] == {"$convert": {"input": "$bd", "to": "date"}}
    assert proj["gender"] == {"$convert": {"input": "$gndr", "to": "string"}}
    assert proj["load_step_id"] == 0 and proj["_id"] == 0
    assert body[1] == {"$merge": {"into": "global_schema.person", "whenMatched": "fail"}}
    with pytest.raises(ValueError):
        build_pipeline("g", "t", "s", "t", [])


def test_conversion_rules_match_the_old_cast_checks():
    d = datetime(1985, 3, 12, tzinfo=timezone.utc)
    assert convert("42", cm("a", "x", "integer", "text")) == 42
    assert convert("1985-03-12", cm("a", "x", "date", "character varying(20)")) == d
    assert convert("yes", cm("a", "x", "boolean", "text")) is True
    assert convert(7, cm("a", "x", "text", "integer")) == "7"
    assert convert(d, cm("a", "x", "character varying(10)", "date")) == "1985-03-12"
    assert convert(datetime(1985, 3, 12, 8, 30, tzinfo=timezone.utc), cm("a", "x", "date", "timestamp")) == d
    assert convert(None, cm("a", "x", "integer", "text")) is None
    for bad in [("4x", cm("a", "x", "integer", "text")), ("13/45/2020", cm("a", "x", "date", "text")),
                ("maybe", cm("a", "x", "boolean", "text")), ("toolongvalue", cm("a", "x", "character varying(10)", "text")),
                (d, cm("a", "x", "integer", "date")), (12, cm("a", "x", "date", "integer"))]:
        with pytest.raises(Unconvertible):
            convert(*bad)
