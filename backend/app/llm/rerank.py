"""LLM reranking of a shortlist, with strict JSON validation, one retry and cost tracking.

Privacy: the prompt contains only table/column names, descriptions, data types, matcher scores and at most
min(`n_samples`, LLM_MAX_SAMPLES = 20) sample values per column. Whole tables are never sent.
"""
import json
from dataclasses import dataclass, field
from typing import Callable

from pydantic import BaseModel, Field, ValidationError

from app.llm.providers import Provider

SYSTEM_PROMPT = (
    "You are a data-integration expert mapping source database columns to a global schema (for example the OMOP "
    "Common Data Model). You receive one global target column and a shortlist of candidate source columns with "
    "matcher scores. Rank ALL candidates from best to worst match, judging meaning, data type and example values. "
    "Write a 1-2 sentence rationale for each. If the input has user_guidance, it comes from the human expert and "
    "takes priority over your own guesses. Reply with ONLY a JSON object of the form "
    '{"ranking":[{"id":<candidate id>,"rationale":"<1-2 sentences>"}]} and nothing else.'
)


class RankedItem(BaseModel):
    id: int
    rationale: str = Field(max_length=600)


class RerankResponse(BaseModel):
    ranking: list[RankedItem] = Field(min_length=1)


@dataclass
class RerankOutcome:
    order: list[int]                      # candidate ids, best first
    rationales: dict[int, str] = field(default_factory=dict)
    used_llm: bool = False
    note: str | None = None


LLM_MAX_SAMPLES = 20  # values per column in a prompt; profiling still uses all `sample_values` (keeps prompts small)


def _col(info, n_samples: int) -> dict:
    d = {"table": info.table, "column": info.name, "type": info.data_type}
    if info.description:
        d["description"] = info.description
    n = min(n_samples, LLM_MAX_SAMPLES)
    if info.samples and n > 0:
        d["sample_values"] = info.samples[:n]
    return d


def build_payload(target, candidates: list[dict], n_samples: int, guidance: list[str] | None = None) -> str:
    """candidates: [{'id', 'info', 'scores', 'combined'}]. `guidance` = the user's learned notes (their own words)."""
    body = {
        "target_global_column": _col(target, n_samples),
        "candidates": [
            {"id": c["id"], **_col(c["info"], n_samples), "scores": {k: round(v, 2) for k, v in c["scores"].items()},
             "combined_score": round(c["combined"], 2)}  # two decimals: enough for the model, stable for the cache
            for c in candidates
        ],
    }
    if guidance:
        body["user_guidance"] = guidance
    return json.dumps(body, ensure_ascii=False)


def parse_response(text: str, valid_ids: set[int]) -> RerankResponse:
    start, end = text.find("{"), text.rfind("}")
    if start < 0 or end <= start:
        raise ValueError("no JSON object found in the reply")
    data = RerankResponse.model_validate(json.loads(text[start : end + 1]))
    seen: set[int] = set()
    for item in data.ranking:
        if item.id not in valid_ids:
            raise ValueError(f"unknown candidate id {item.id}")
        if item.id in seen:
            raise ValueError(f"candidate id {item.id} listed twice")
        seen.add(item.id)
    return data


def call_cost(tokens_in: int, tokens_out: int, price_in: float, price_out: float) -> float:
    return round(tokens_in / 1e6 * price_in + tokens_out / 1e6 * price_out, 6)


class Reranker:
    """`log` receives one dict per LLM call (provider, model, purpose, tokens, cost, ok, error)."""

    def __init__(self, provider: Provider | None, model: str, temperature: float, n_samples: int,
                 price_in: float, price_out: float, log: Callable[[dict], None], unavailable_note: str | None = None):
        self.provider, self.model, self.temperature = provider, model, temperature
        self.n_samples, self.price_in, self.price_out = n_samples, price_in, price_out
        self.log, self.unavailable_note = log, unavailable_note

    def _fallback(self, candidates: list[dict], note: str) -> RerankOutcome:
        order = [c["id"] for c in sorted(candidates, key=lambda c: -c["combined"])]
        return RerankOutcome(order=order, used_llm=False, note=note)

    def rerank(self, target, candidates: list[dict], purpose: str = "rerank",
               guidance: list[str] | None = None) -> RerankOutcome:
        if len(candidates) == 0:
            return RerankOutcome(order=[], note="no candidates")
        if self.provider is None:
            return self._fallback(candidates, self.unavailable_note or "no LLM available; kept score order")
        valid = {c["id"] for c in candidates}
        user = build_payload(target, candidates, self.n_samples, guidance)
        last_error = ""
        for attempt in range(2):
            prompt = user if attempt == 0 else (
                user + f"\n\nYour previous reply was invalid ({last_error}). Reply with ONLY the JSON object, "
                "listing each candidate id once."
            )
            try:
                res = self.provider.complete(SYSTEM_PROMPT, prompt, self.model, self.temperature, 2000)
            except Exception as e:  # network, auth, rate limit...
                msg = str(e).splitlines()[0][:300]
                self.log({"provider": self.provider.name, "model": self.model, "purpose": purpose, "tokens_in": 0,
                          "tokens_out": 0, "cost_usd": 0.0, "ok": False, "error": msg})
                return self._fallback(candidates, f"LLM call failed ({msg}); kept score order")
            cost = call_cost(res.tokens_in, res.tokens_out, self.price_in, self.price_out)
            purpose_logged = f"{purpose} (cached)" if res.cached else purpose
            try:
                parsed = parse_response(res.text, valid)
            except (ValueError, ValidationError, json.JSONDecodeError) as e:
                last_error = str(e).splitlines()[0][:200]
                self.log({"provider": self.provider.name, "model": self.model, "purpose": purpose_logged,
                          "tokens_in": res.tokens_in, "tokens_out": res.tokens_out, "cost_usd": cost,
                          "ok": False, "error": f"invalid JSON: {last_error}"})
                continue
            self.log({"provider": self.provider.name, "model": self.model, "purpose": purpose_logged,
                      "tokens_in": res.tokens_in, "tokens_out": res.tokens_out, "cost_usd": cost, "ok": True, "error": None})
            order = [i.id for i in parsed.ranking]
            order += [c["id"] for c in sorted(candidates, key=lambda c: -c["combined"]) if c["id"] not in order]
            return RerankOutcome(order=order, rationales={i.id: i.rationale for i in parsed.ranking}, used_llm=True)
        return self._fallback(candidates, f"LLM returned invalid JSON twice ({last_error}); kept score order")
