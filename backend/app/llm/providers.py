"""Thin adapters over the Anthropic and OpenAI SDKs and the OpenRouter HTTP API. API keys come only from backend/.env."""
import hashlib
import json
from dataclasses import dataclass
from typing import Protocol

from app.config import settings as env


@dataclass
class LlmResult:
    text: str
    tokens_in: int
    tokens_out: int
    cached: bool = False  # served from the response cache: nothing was sent and nothing is billed


class Provider(Protocol):
    name: str

    def complete(self, system: str, user: str, model: str, temperature: float, max_tokens: int) -> LlmResult: ...


class ProviderUnavailable(Exception):
    """No usable provider (missing key, unknown provider)."""


def _is_temperature_error(e: Exception) -> bool:
    return "temperature" in str(e).lower()


class AnthropicProvider:
    name = "anthropic"

    def __init__(self, api_key: str):
        import anthropic

        self._client = anthropic.Anthropic(api_key=api_key, timeout=120.0)

    def complete(self, system, user, model, temperature, max_tokens) -> LlmResult:
        kwargs = dict(model=model, max_tokens=max_tokens, system=system, messages=[{"role": "user", "content": user}])
        try:
            r = self._client.messages.create(temperature=temperature, **kwargs)
        except Exception as e:  # some newer models reject an explicit temperature
            if not _is_temperature_error(e):
                raise
            r = self._client.messages.create(**kwargs)
        text = "".join(b.text for b in r.content if getattr(b, "type", "") == "text")
        return LlmResult(text, r.usage.input_tokens, r.usage.output_tokens)


class OpenAIProvider:
    name = "openai"

    def __init__(self, api_key: str):
        import openai

        self._client = openai.OpenAI(api_key=api_key, timeout=120.0)

    def complete(self, system, user, model, temperature, max_tokens) -> LlmResult:
        kwargs = dict(
            model=model,
            messages=[{"role": "system", "content": system}, {"role": "user", "content": user}],
            response_format={"type": "json_object"},
        )
        try:
            r = self._client.chat.completions.create(temperature=temperature, max_completion_tokens=max_tokens, **kwargs)
        except Exception as e:
            if not _is_temperature_error(e):
                raise
            r = self._client.chat.completions.create(max_completion_tokens=max_tokens, **kwargs)
        u = r.usage
        return LlmResult(r.choices[0].message.content or "", u.prompt_tokens, u.completion_tokens)


class OpenRouterProvider:
    """OpenRouter's OpenAI-compatible chat endpoint (e.g. nvidia/nemotron-3-ultra-550b-a55b:free) with reasoning on.

    Each rerank is a single question, so the model's reasoning_details never need to be passed back. Reasoning tokens
    count towards the completion limit, so the limit is raised to leave room for the JSON answer after the thinking."""

    name = "openrouter"
    URL = "https://openrouter.ai/api/v1/chat/completions"

    def __init__(self, api_key: str):
        import httpx

        self._http = httpx.Client(timeout=300.0, headers={
            "Authorization": f"Bearer {api_key}", "Content-Type": "application/json",
            "HTTP-Referer": "http://localhost:5173", "X-Title": "CKMapper"})

    def complete(self, system, user, model, temperature, max_tokens) -> LlmResult:
        body = {"model": model, "temperature": temperature, "max_tokens": max(max_tokens, 16000),
                "reasoning": {"enabled": True},
                "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}]}
        r = self._http.post(self.URL, json=body)
        data = r.json() if r.headers.get("content-type", "").startswith("application/json") else {}
        if r.status_code >= 400 or "error" in data:
            err = data.get("error", {}) if isinstance(data.get("error"), dict) else {}
            raise RuntimeError(f"OpenRouter {r.status_code}: {err.get('message') or r.text[:300]}")
        msg = data["choices"][0]["message"]
        u = data.get("usage") or {}
        return LlmResult(msg.get("content") or "", int(u.get("prompt_tokens", 0)), int(u.get("completion_tokens", 0)))


def cache_key(model: str, temperature: float, max_tokens: int, system: str, user: str) -> str:
    raw = json.dumps([model, temperature, max_tokens, system, user], ensure_ascii=False)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


class CachedProvider:
    """Wraps a provider with a MongoDB cache of replies (collection `llm_cache`). Identical requests (same model, temperature and prompts)
    are answered from the cache, so repeated experiment runs are reproducible and cost nothing the second time."""

    def __init__(self, inner: Provider):
        self.inner = inner
        self.name = inner.name

    def complete(self, system, user, model, temperature, max_tokens) -> LlmResult:
        from app import db as app_db
        from app.models import LlmCache

        SessionLocal = app_db.SessionLocal
        key = cache_key(model, temperature, max_tokens, system, user)
        with SessionLocal() as db:
            row = db.get(LlmCache, key)
            if row is not None:
                db.update_many(LlmCache, {"key": key}, {"$inc": {"hits": 1}})
                return LlmResult(row.response, 0, 0, cached=True)
        res = self.inner.complete(system, user, model, temperature, max_tokens)
        with SessionLocal() as db:  # only valid-looking replies are worth keeping; the caller validates the JSON
            if db.get(LlmCache, key) is None:
                db.add(LlmCache(key=key, provider=self.inner.name, model=model, response=res.text,
                                tokens_in=res.tokens_in, tokens_out=res.tokens_out))
                db.commit()
        return res


def key_status() -> dict[str, bool]:
    """Whether keys are configured. The keys themselves are never exposed."""
    return {"anthropic": bool(env.anthropic_api_key), "openai": bool(env.openai_api_key),
            "openrouter": bool(env.openrouter_api_key)}


def get_provider(name: str) -> Provider:
    if name == "anthropic" and env.anthropic_api_key:
        return AnthropicProvider(env.anthropic_api_key)
    if name == "openai" and env.openai_api_key:
        return OpenAIProvider(env.openai_api_key)
    if name == "openrouter" and env.openrouter_api_key:
        return OpenRouterProvider(env.openrouter_api_key)
    if name in ("anthropic", "openai", "openrouter"):
        raise ProviderUnavailable(f"No API key for {name}. Add it to backend/.env and restart the backend.")
    raise ProviderUnavailable("LLM provider is set to 'stub': scores are used without an LLM.")
