import json

from app.llm.providers import LlmResult
from app.llm.rerank import Reranker, build_payload, call_cost, parse_response
from app.matchers import ColumnInfo


def info(name, samples=None):
    return ColumnInfo(table="patients", name=name, data_type="date", samples=samples or [])


CANDS = [
    {"id": 0, "info": info("bd", ["1990-01-01", "1985-05-05", "1970-02-02"]), "scores": {"name": 0.85}, "combined": 0.6},
    {"id": 1, "info": info("adm_dt", ["2022-01-01"]), "scores": {"name": 0.2}, "combined": 0.5},
]
TARGET = info("birth_date")


class FakeProvider:
    name = "fake"

    def __init__(self, *replies):
        self.replies, self.prompts = list(replies), []

    def complete(self, system, user, model, temperature, max_tokens):
        self.prompts.append(user)
        r = self.replies.pop(0)
        if isinstance(r, Exception):
            raise r
        return LlmResult(r, 100, 20)


def make(provider):
    logs = []
    return Reranker(provider, "m", 0.0, 2, 3.0, 15.0, logs.append), logs


def test_prompt_sends_at_most_20_sample_values_per_column():
    many = [{"id": 0, "info": info("bd", [f"v{i}" for i in range(100)]), "scores": {"name": 0.5}, "combined": 0.5}]
    body = json.loads(build_payload(info("birth_date", [f"t{i}" for i in range(100)]), many, n_samples=100))
    assert len(body["target_global_column"]["sample_values"]) == 20
    assert len(body["candidates"][0]["sample_values"]) == 20
    assert len(json.loads(build_payload(TARGET, many, n_samples=3))["candidates"][0]["sample_values"]) == 3


GOOD = json.dumps({"ranking": [{"id": 1, "rationale": "Admission."}, {"id": 0, "rationale": "Birth."}]})


def test_valid_reply_is_used_and_cost_logged():
    r, logs = make(FakeProvider("Here you go: " + GOOD))
    out = r.rerank(TARGET, CANDS)
    assert out.used_llm and out.order == [1, 0] and out.rationales[0] == "Birth."
    assert logs[0]["ok"] and logs[0]["cost_usd"] == call_cost(100, 20, 3.0, 15.0) == 0.0006


def test_bad_json_is_retried_once_then_succeeds():
    p = FakeProvider("not json at all", GOOD)
    r, logs = make(p)
    assert r.rerank(TARGET, CANDS).used_llm
    assert [l["ok"] for l in logs] == [False, True]
    assert "invalid" in p.prompts[1]


def test_unknown_id_twice_falls_back_to_score_order():
    bad = json.dumps({"ranking": [{"id": 9, "rationale": "?"}]})
    r, logs = make(FakeProvider(bad, bad))
    out = r.rerank(TARGET, CANDS)
    assert not out.used_llm and out.order == [0, 1] and "invalid JSON" in out.note


def test_missing_candidates_are_appended():
    part = json.dumps({"ranking": [{"id": 1, "rationale": "x"}]})
    r, _ = make(FakeProvider(part))
    assert r.rerank(TARGET, CANDS).order == [1, 0]


def test_provider_error_falls_back_and_is_logged():
    r, logs = make(FakeProvider(RuntimeError("401 invalid x-api-key")))
    out = r.rerank(TARGET, CANDS)
    assert not out.used_llm and out.order == [0, 1] and logs[0]["ok"] is False


def test_no_provider_keeps_score_order():
    r, _ = make(None)
    assert r.rerank(TARGET, CANDS).order == [0, 1]


def test_payload_respects_sample_limit_and_contains_no_extra_data():
    payload = json.loads(build_payload(TARGET, CANDS, n_samples=2))
    first = payload["candidates"][0]
    assert first["sample_values"] == ["1990-01-01", "1985-05-05"]
    assert set(first) == {"id", "table", "column", "type", "sample_values", "scores", "combined_score"}
    assert "sample_values" not in json.loads(build_payload(TARGET, CANDS, n_samples=0))["candidates"][0]
