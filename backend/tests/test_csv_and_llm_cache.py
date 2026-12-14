import pytest

from app.llm.providers import CachedProvider, LlmResult, cache_key
from app.schemas.importer import read_rows

# ------------------------------------------------------------------------------------------ descriptions / schema CSV


def test_read_rows_requires_columns_and_ignores_case():
    rows = read_rows(b"Table,COLUMN,Description\nperson,person_id,Unique id\n", ("table", "column", "description"))
    assert rows == [{"table": "person", "column": "person_id", "description": "Unique id"}]
    with pytest.raises(ValueError, match="Missing: description"):
        read_rows(b"table,column\na,b\n", ("table", "column", "description"))


# ----------------------------------------------------------------------------------------------------- LLM cache

def test_cache_key_depends_on_every_part_of_the_request():
    base = cache_key("m", 0.0, 100, "sys", "user")
    assert base == cache_key("m", 0.0, 100, "sys", "user")
    assert len({base, cache_key("m2", 0.0, 100, "sys", "user"), cache_key("m", 0.5, 100, "sys", "user"),
                cache_key("m", 0.0, 100, "sys2", "user"), cache_key("m", 0.0, 100, "sys", "user2")}) == 5


def test_cached_provider_asks_the_model_once(monkeypatch):
    store = {}

    class FakeSession:
        def __enter__(self): return self
        def __exit__(self, *a): return False
        def get(self, model, key): return store.get(key)
        def add(self, row): store[row.key] = row
        def update_many(self, *_): pass
        def commit(self): pass

    monkeypatch.setattr("app.db.SessionLocal", lambda: FakeSession())

    class Inner:
        name, calls = "fake", 0

        def complete(self, *a):
            Inner.calls += 1
            return LlmResult("reply", 10, 5)

    p = CachedProvider(Inner())
    first = p.complete("s", "u", "m", 0.0, 50)
    second = p.complete("s", "u", "m", 0.0, 50)
    assert (first.cached, second.cached, second.text, second.tokens_in) == (False, True, "reply", 0) and Inner.calls == 1
