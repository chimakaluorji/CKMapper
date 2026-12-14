import mongomock
import pytest


@pytest.fixture()
def mdb(monkeypatch):
    """A fresh in-memory MongoDB for one test; everything that calls app.store.mongo_db() uses it."""
    db = mongomock.MongoClient(tz_aware=True)["ckmapper_test"]
    monkeypatch.setattr("app.store.mongo_db", lambda: db)
    return db
