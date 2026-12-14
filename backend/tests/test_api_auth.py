"""API-level checks that need no database: every route except login/health/refresh must refuse anonymous callers."""
import pytest
from fastapi.testclient import TestClient

from app.auth.security import create_access_token, create_refresh_token
from app.auth.throttle import LoginThrottle
from app.main import app

client = TestClient(app)  # no `with`: the startup hook (database seeding) is not run

PROTECTED = [
    ("get", "/api/auth/me"), ("get", "/api/schemas/global"), ("post", "/api/schemas/demo"), ("get", "/api/sources"),
    ("get", "/api/settings"), ("put", "/api/settings"), ("get", "/api/projects"), ("post", "/api/projects"),
    ("post", "/api/runs"), ("get", "/api/questions"), ("get", "/api/projects/1/steps"), ("get", "/api/projects/1/decisions"),
    ("get", "/api/projects/1/mappings"), ("post", "/api/projects/1/loads"),
    ("post", "/api/projects/1/evaluation/sandbox"), ("get", "/api/llm/usage"),
    ("delete", "/api/rules/1"), ("post", "/api/reverts/1/feedback"), ("post", "/api/settings/reset"),
]


@pytest.mark.parametrize("method,path", PROTECTED)
def test_protected_routes_reject_anonymous_callers(method, path):
    assert getattr(client, method)(path).status_code == 401


def test_a_refresh_token_is_not_accepted_as_an_access_token():
    bad = {"Authorization": f"Bearer {create_refresh_token('admin@admin.ca')}"}
    assert client.get("/api/auth/me", headers=bad).status_code == 401
    assert client.get("/api/auth/me", headers={"Authorization": "Bearer nonsense"}).status_code == 401


def test_health_is_public():
    assert client.get("/api/health").json() == {"status": "ok"}


def test_websocket_rejects_missing_and_bad_tokens():
    from starlette.websockets import WebSocketDisconnect
    for url in ("/ws/runs/1", "/ws/runs/1?token=bad", f"/ws/runs/1?token={create_refresh_token('a@b.ca')}"):
        with pytest.raises(WebSocketDisconnect) as e:
            with client.websocket_connect(url):
                pass
        assert e.value.code == 4401


def test_database_trouble_is_a_503_not_a_bare_500():
    from pymongo.errors import ServerSelectionTimeoutError

    def boom():
        raise ServerSelectionTimeoutError("cluster0: timed out")

    app.add_api_route("/api/_test_boom", boom)
    r = client.get("/api/_test_boom")
    assert r.status_code == 503 and "database" in r.json()["detail"].lower()


def test_login_throttle_locks_out_after_repeated_failures_and_recovers():
    now = [0.0]
    t = LoginThrottle(max_failures=3, window_seconds=60, clock=lambda: now[0])
    key = "1.2.3.4|a@b.ca"
    for _ in range(3):
        assert t.retry_after(key) == 0
        t.failure(key)
    assert 0 < t.retry_after(key) <= 60
    assert t.retry_after("1.2.3.4|other@b.ca") == 0     # other accounts are unaffected
    now[0] = 61
    assert t.retry_after(key) == 0                        # the window has passed
    t.failure(key)
    t.success(key)
    assert t.retry_after(key) == 0
