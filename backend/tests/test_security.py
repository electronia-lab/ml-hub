"""Mode public (MLHUB_PUBLIC, security.py) et protections pour un serveur exposé sur Internet."""
import pytest
from fastapi.testclient import TestClient

import auth
import notify
import security
from conftest import BASE_URL
from main import app

SECRET = "s" * 40


@pytest.fixture()
def public(client, monkeypatch):
    monkeypatch.setenv("MLHUB_PUBLIC", "1")
    monkeypatch.setenv("MLHUB_AUTH", "1")
    monkeypatch.setenv("MLHUB_JWT_SECRET", SECRET)
    auth.create_user("root", "admin", "motdepasse-root")
    tok = client.post("/auth/login", json={"username": "root", "password": "motdepasse-root"}).json()
    client.headers["Authorization"] = f"Bearer {tok['access_token']}"
    return client


# ---------- démarrage ----------
def test_local_mode_unchanged(monkeypatch):
    for k in ("MLHUB_PUBLIC", "MLHUB_ALLOW_IMPORT", "MLHUB_DOCS", "MLHUB_WEBHOOK_ALLOW_PRIVATE", "MLHUB_CORS_ORIGINS"):
        monkeypatch.delenv(k, raising=False)
    assert security.startup_problems() == []
    assert security.imports_allowed() and security.docs_enabled() and security.webhook_private_allowed()
    assert security.cors_origins() == ["http://localhost:5173"]


def test_public_mode_refuses_to_start_without_auth_or_secret(monkeypatch):
    monkeypatch.setenv("MLHUB_PUBLIC", "1")
    monkeypatch.delenv("MLHUB_AUTH", raising=False)
    monkeypatch.setenv("MLHUB_JWT_SECRET", "court")
    problems = security.startup_problems()
    assert len(problems) == 2 and "MLHUB_AUTH" in problems[0] and "MLHUB_JWT_SECRET" in problems[1]
    with pytest.raises(RuntimeError, match="Démarrage refusé"):
        security.check_startup()
    monkeypatch.setenv("MLHUB_AUTH", "1")
    monkeypatch.setenv("MLHUB_JWT_SECRET", SECRET)
    security.check_startup()
    assert security.cors_origins() == []
    monkeypatch.setenv("MLHUB_CORS_ORIGINS", "https://a.test, https://b.test")
    assert security.cors_origins() == ["https://a.test", "https://b.test"]


# ---------- import de modèles (pickle) ----------
def test_public_mode_closes_model_imports(public, monkeypatch):
    r = public.post("/models/import", files={"file": ("m.zip", b"x")}, data={"trusted": "true"})
    assert r.status_code == 403 and "MLHUB_ALLOW_IMPORT" in r.json()["detail"]
    r = public.post("/models/import-external", files={"file": ("m.pkl", b"x")},
                    data={"trusted": "true", "name": "m", "dataset_id": "d", "target": "y"})
    assert r.status_code == 403
    monkeypatch.setenv("MLHUB_ALLOW_IMPORT", "1")     # rouvert à la main : l'archive est de nouveau examinée
    r = public.post("/models/import", files={"file": ("m.zip", b"x")}, data={"trusted": "true"})
    assert r.status_code == 400


def test_imports_can_be_closed_in_local_mode(client, monkeypatch):
    monkeypatch.setenv("MLHUB_ALLOW_IMPORT", "0")
    assert client.post("/models/import", files={"file": ("m.zip", b"x")},
                       data={"trusted": "true"}).status_code == 403


# ---------- documentation interactive ----------
def test_public_mode_hides_docs(public, monkeypatch):
    for path in ("/docs", "/redoc", "/openapi.json", "/docs/oauth2-redirect"):
        assert public.get(path).status_code == 404, path
    monkeypatch.setenv("MLHUB_DOCS", "1")
    assert public.get("/openapi.json").status_code == 200
    assert public.get("/models").status_code == 200    # le reste de l'API n'est pas touché


def test_docs_served_in_local_mode(client, monkeypatch):
    monkeypatch.delenv("MLHUB_PUBLIC", raising=False)
    monkeypatch.delenv("MLHUB_DOCS", raising=False)
    assert client.get("/docs").status_code == 200 and client.get("/openapi.json").status_code == 200


# ---------- webhooks vers des adresses internes ----------
@pytest.mark.parametrize("url", ["http://127.0.0.1:8000/x", "http://localhost/x", "http://169.254.169.254/latest",
                                 "http://10.0.0.5/", "http://192.168.1.20:5432/", "http://[::1]/",
                                 "http://[::ffff:127.0.0.1]/", "http://0.0.0.0/", "http://db.internal/"])
def test_public_mode_refuses_internal_webhooks(public, url):
    r = public.post("/webhooks", json={"name": "x", "url": url, "events": ["train.failed"]})
    assert r.status_code == 400 and "refusée" in r.json()["detail"], url


def test_public_mode_accepts_public_webhook_and_checks_again_on_send(public, monkeypatch):
    h = public.post("/webhooks", json={"name": "ok", "url": "https://93.184.216.34/hook",
                                       "events": ["train.failed"]})
    assert h.status_code == 201
    # adresse enregistrée avant le passage en mode public, ou nom qui pointe maintenant vers le réseau interne
    hook = {**h.json(), "url": "http://127.0.0.1:9/rien"}
    status, err = notify._post(hook, "ping", b"{}")
    assert status is None and "refusée" in err


def test_private_webhooks_allowed_in_local_mode(monkeypatch):
    monkeypatch.delenv("MLHUB_PUBLIC", raising=False)
    monkeypatch.delenv("MLHUB_WEBHOOK_ALLOW_PRIVATE", raising=False)
    security.check_webhook_url("http://192.168.1.20/hook")     # réseau local : permis hors mode public


# ---------- connexion : une adresse ne peut pas bloquer le compte de quelqu'un d'autre ----------
def test_one_address_cannot_lock_out_an_account(client, monkeypatch):
    monkeypatch.setenv("MLHUB_AUTH", "1")
    monkeypatch.setenv("MLHUB_LOGIN_RATE_LIMIT", "3")
    auth.create_user("alice", "admin", "motdepasse1")
    attacker = TestClient(app, base_url=BASE_URL, client=("203.0.113.9", 4000))
    owner = TestClient(app, base_url=BASE_URL, client=("198.51.100.7", 4000))
    for _ in range(3):
        assert attacker.post("/auth/login", json={"username": "alice", "password": "faux"}).status_code == 401
    assert attacker.post("/auth/login", json={"username": "alice", "password": "faux"}).status_code == 429
    # la propriétaire du compte, depuis une autre adresse, se connecte toujours
    assert owner.post("/auth/login", json={"username": "alice", "password": "motdepasse1"}).status_code == 200


def test_account_limit_across_many_addresses(client, monkeypatch):
    monkeypatch.setenv("MLHUB_AUTH", "1")
    monkeypatch.setenv("MLHUB_LOGIN_RATE_LIMIT", "2")
    monkeypatch.setenv("MLHUB_LOGIN_USER_RATE_LIMIT", "4")
    auth.create_user("alice", "admin", "motdepasse1")
    for i in range(4):     # recherche répartie : 4 adresses, 1 essai chacune
        c = TestClient(app, base_url=BASE_URL, client=(f"203.0.113.{i}", 4000))
        assert c.post("/auth/login", json={"username": "alice", "password": "faux"}).status_code == 401
    c = TestClient(app, base_url=BASE_URL, client=("203.0.113.99", 4000))
    assert c.post("/auth/login", json={"username": "alice", "password": "faux"}).status_code == 429


def test_first_admin_name_from_env(client, monkeypatch):
    monkeypatch.setenv("MLHUB_AUTH", "1")
    monkeypatch.setenv("MLHUB_ADMIN_USER", "chef-ml")
    monkeypatch.setenv("MLHUB_ADMIN_PASSWORD", "premier-mdp")
    auth.bootstrap()
    assert auth.find_user("chef-ml")["role"] == "admin" and auth.find_user("admin") is None


# ---------- adresse du client derrière nginx (X-Forwarded-For) ----------
ROOT = __import__("pathlib").Path(__file__).resolve().parents[2]


def test_client_cannot_choose_its_address():
    """nginx remplace X-Forwarded-For (au lieu d'y ajouter l'adresse réelle après celle du client), et uvicorn ne
    croit cet en-tête que venant des réseaux privés (FORWARDED_ALLOW_IPS), jamais de « * »."""
    import asyncio
    from uvicorn.middleware.proxy_headers import ProxyHeadersMiddleware
    nginx = (ROOT / "frontend" / "nginx" / "default.conf.template").read_text(encoding="utf-8")
    assert "$proxy_add_x_forwarded_for" not in nginx and "X-Forwarded-For $remote_addr" in nginx
    dockerfile = (ROOT / "backend" / "Dockerfile").read_text(encoding="utf-8")
    assert '"*"' not in dockerfile
    trusted = next(l.split("=", 1)[1].strip() for l in dockerfile.splitlines()
                   if "FORWARDED_ALLOW_IPS=" in l)

    seen = {}

    async def inner(scope, receive, send):
        seen["client"] = scope["client"][0]

    mw = ProxyHeadersMiddleware(inner, trusted_hosts=trusted)

    def ip(peer, xff):
        scope = {"type": "http", "client": (peer, 1), "headers": [(b"x-forwarded-for", xff.encode())],
                 "scheme": "http"}
        asyncio.run(mw(scope, None, None))
        return seen["client"]

    assert ip("172.18.0.3", "198.51.100.7") == "198.51.100.7"      # nginx, dans le réseau des conteneurs
    assert ip("203.0.113.9", "1.2.3.4") == "203.0.113.9"           # en direct depuis Internet : ignoré
