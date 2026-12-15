"""Limitation du débit par clé d'API (MLHUB_RATE_LIMIT)."""
import pytest

import auth
import ratelimit


@pytest.fixture()
def secured(client, monkeypatch):
    monkeypatch.setenv("MLHUB_AUTH", "1")
    monkeypatch.setenv("MLHUB_RATE_LIMIT", "5")
    ratelimit.reset()
    yield client
    ratelimit.reset()


def key_for(name, role="admin"):
    user = auth.create_user(name, role)
    return {"X-API-Key": auth.create_key(user["id"], "test")["key"]}


def test_limit_per_key(secured):
    a, b = key_for("alice"), key_for("bob")
    for _ in range(5):
        assert secured.get("/models", headers=a).status_code == 200
    r = secured.get("/models", headers=a)
    assert r.status_code == 429 and 1 <= int(r.headers["Retry-After"]) <= 60
    assert r.headers["X-RateLimit-Limit"] == "5" and "5 par minute" in r.json()["detail"]
    assert secured.get("/models", headers=b).status_code == 200          # chaque clé a sa propre limite
    keys = secured.get("/auth/keys", headers=b).json()
    assert keys[0]["last_minute"] == 2 and keys[0]["rate_limit"] == 5
    # refus répétés : un seul noté dans le journal
    for _ in range(3):
        assert secured.post("/predict/inconnu", json={"rows": [{}]}, headers=a).status_code == 429
    log = secured.get("/audit", params={"refused": True}, headers=b).json()["items"]
    assert [i["status"] for i in log] == [429]


def test_window_slides_and_off(monkeypatch):
    monkeypatch.setenv("MLHUB_RATE_LIMIT", "2")
    ratelimit.reset()
    assert ratelimit.hit(1, now=0) is None and ratelimit.hit(1, now=10) is None
    assert ratelimit.hit(1, now=20) == (40, True)
    assert ratelimit.hit(1, now=30) == (30, False)
    assert ratelimit.hit(1, now=60.5) is None                           # la première requête est sortie
    monkeypatch.setenv("MLHUB_RATE_LIMIT", "0")
    assert all(ratelimit.hit(1, now=61) is None for _ in range(100))
    ratelimit.reset()


def test_web_session_not_limited(secured, monkeypatch):
    auth.create_user("carol", "admin", "motdepasse-carol-1")
    tok = secured.post("/auth/login", json={"username": "carol", "password": "motdepasse-carol-1"}).json()
    h = {"Authorization": "Bearer " + tok["access_token"]}
    assert all(secured.get("/models", headers=h).status_code == 200 for _ in range(8))
