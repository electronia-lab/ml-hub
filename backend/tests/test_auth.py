"""Clés d'API : interrupteur MLHUB_AUTH, en-tête X-API-Key, gestion des clés."""
import pytest

import auth


@pytest.fixture()
def secured(client, monkeypatch):
    monkeypatch.setenv("MLHUB_AUTH", "1")
    auth._touched.clear()     # « dernière utilisation » : les numéros de clé repartent de 1 à chaque test
    return client


def make_user(name="alice", role="admin"):
    user = auth.create_user(name, role)
    return user, auth.create_key(user["id"], "test")["key"]


def test_auth_off_by_default_everything_open(client, monkeypatch):
    monkeypatch.delenv("MLHUB_AUTH", raising=False)
    assert client.get("/auth/status").json() == {"enabled": False, "user": None}
    assert client.get("/models").status_code == 200


def test_auth_on_requires_key(secured):
    r = secured.get("/models")
    assert r.status_code == 401 and "X-API-Key" in r.json()["detail"]
    assert secured.get("/models", headers={"X-API-Key": "mlh_faux"}).status_code == 401
    # l'état de l'authentification reste lisible sans clé (écran de connexion du front)
    assert secured.get("/auth/status").json() == {"enabled": True, "user": None}


def test_valid_key_gives_access(secured):
    user, key = make_user()
    h = {"X-API-Key": key}
    assert secured.get("/models", headers=h).status_code == 200
    st = secured.get("/auth/status", headers=h).json()
    assert st["enabled"] and st["user"]["username"] == "alice"
    assert secured.get("/auth/me", headers=h).json()["id"] == user["id"]
    # la clé n'est stockée qu'en empreinte, et sa dernière utilisation est notée
    keys = auth.list_keys(user["id"])
    assert "key" not in keys[0] and keys[0]["last_used_at"] and key.startswith(keys[0]["prefix"])


def test_key_management_and_revocation(secured):
    _, key = make_user()
    h = {"X-API-Key": key}
    r = secured.post("/auth/keys", json={"name": "script"}, headers=h)
    assert r.status_code == 201
    new = r.json()
    assert new["key"].startswith("mlh_") and new["name"] == "script"
    assert len(secured.get("/auth/keys", headers=h).json()) == 2
    unnamed = secured.post("/auth/keys", json={}, headers=h).json()      # sans nom : générée et datée
    assert unnamed["key"].startswith("mlh_") and unnamed["name"].startswith("clé du ")
    secured.delete(f"/auth/keys/{unnamed['id']}", headers=h)
    h2 = {"X-API-Key": new["key"]}
    assert secured.get("/models", headers=h2).status_code == 200
    assert secured.delete(f"/auth/keys/{new['id']}", headers=h).json()["revoked"] is True
    assert secured.get("/models", headers=h2).status_code == 401
    assert secured.get("/models", headers=h).status_code == 200


def test_cannot_revoke_key_of_another_user(secured):
    _, key_a = make_user("alice")
    bob, _ = make_user("bob")
    bob_key = auth.list_keys(bob["id"])[0]
    r = secured.delete(f"/auth/keys/{bob_key['id']}", headers={"X-API-Key": key_a})
    assert r.status_code == 404


def test_keys_routes_without_auth_explain(client, monkeypatch):
    monkeypatch.delenv("MLHUB_AUTH", raising=False)
    r = client.get("/auth/keys")
    assert r.status_code == 400 and "MLHUB_AUTH" in r.json()["detail"]


def test_duplicate_user_and_bad_role_refused(client):
    auth.create_user("alice", "admin")
    with pytest.raises(ValueError):
        auth.create_user("alice", "lecteur")
    with pytest.raises(ValueError):
        auth.create_user("carol", "chef")


def test_manage_cli_creates_user_with_key(client, capsys):
    import manage
    assert manage.main(["create-user", "admin", "--role", "admin"]) == 0
    out = capsys.readouterr().out
    key = out.strip().split()[-1]
    assert key.startswith("mlh_") and auth.user_for_key(key)["username"] == "admin"
    assert manage.main(["create-user", "admin"]) == 1
    assert manage.main(["list"]) == 0
    assert "admin — admin" in capsys.readouterr().out
    assert manage.main(["set-password", "admin"]) == 1      # pas de terminal pendant les tests


# ---------- comptes, mots de passe, jetons et rôles ----------
def login(client, username, password):
    r = client.post("/auth/login", json={"username": username, "password": password})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


def test_login_with_password_gives_token(secured):
    auth.create_user("alice", "admin", "motdepasse1")
    r = secured.post("/auth/login", json={"username": "alice", "password": "motdepasse1"})
    assert r.status_code == 200
    body = r.json()
    assert body["token_type"] == "bearer" and body["user"]["role"] == "admin" and "password_hash" not in body["user"]
    h = {"Authorization": f"Bearer {body['access_token']}"}
    assert secured.get("/models", headers=h).status_code == 200
    assert secured.get("/auth/status", headers=h).json()["user"]["username"] == "alice"


def test_bad_login_and_bad_tokens_refused(secured):
    auth.create_user("alice", "admin", "motdepasse1")
    for name, pw in (("alice", "mauvais"), ("inconnu", "motdepasse1")):
        r = secured.post("/auth/login", json={"username": name, "password": pw})
        assert r.status_code == 401 and "incorrect" in r.json()["detail"]
    good = login(secured, "alice", "motdepasse1")["Authorization"]
    header, payload, sig = good[7:].split(".")
    forged = auth._b64(auth.json.dumps({"sub": "1", "role": "admin", "exp": 9999999999}).encode())
    for bad in (f"{header}.{forged}.{sig}", "pas.un.jeton", good[:-3] + "abc"):
        assert secured.get("/models", headers={"Authorization": f"Bearer {bad}"}).status_code == 401


def test_token_expires(secured, monkeypatch):
    auth.create_user("alice", "admin", "motdepasse1")
    h = login(secured, "alice", "motdepasse1")
    import time
    real = time.time
    monkeypatch.setattr(auth.time, "time", lambda: real() + 13 * 3600)
    assert secured.get("/models", headers=h).status_code == 401


def test_password_change_invalidates_tokens(secured):
    u = auth.create_user("alice", "admin", "motdepasse1")
    h = login(secured, "alice", "motdepasse1")
    r = secured.post("/auth/password", json={"current_password": "faux", "new_password": "nouveau-mdp"}, headers=h)
    assert r.status_code == 403
    r = secured.post("/auth/password", json={"current_password": "motdepasse1", "new_password": "court"}, headers=h)
    assert r.status_code == 400
    r = secured.post("/auth/password", json={"current_password": "motdepasse1", "new_password": "nouveau-mdp"}, headers=h)
    assert r.status_code == 200
    assert secured.get("/models", headers=h).status_code == 401      # ancien jeton refusé
    assert secured.get("/models", headers=login(secured, "alice", "nouveau-mdp")).status_code == 200
    assert auth.get_user(u["id"])["has_password"]


def test_roles_permissions(secured):
    for name, role in (("ana", "data_analyst"), ("leo", "lecteur"), ("adm", "admin")):
        auth.create_user(name, role, "motdepasse1")
    ana, leo, adm = (login(secured, n, "motdepasse1") for n in ("ana", "leo", "adm"))
    # lecteur : consulter et prédire, rien d'autre
    assert secured.get("/models", headers=leo).status_code == 200
    r = secured.get("/datasets", headers=leo)
    assert r.status_code == 403 and "lecteur" in r.json()["detail"]
    assert secured.post("/train", json={}, headers=leo).status_code == 403
    assert secured.get("/jobs", headers=leo).status_code == 403
    assert secured.get("/auth/users", headers=leo).status_code == 403
    # data analyst : données et entraînement, pas les comptes ni l'import de modèles (code exécuté)
    assert secured.get("/datasets", headers=ana).status_code == 200
    assert secured.get("/jobs", headers=ana).status_code == 200
    assert secured.get("/auth/users", headers=ana).status_code == 403
    assert secured.post("/models/import", files={"file": ("m.zip", b"x")}, data={"trusted": "true"},
                        headers=ana).status_code == 403
    # admin : tout
    assert secured.get("/auth/users", headers=adm).status_code == 200
    assert secured.get("/datasets", headers=adm).status_code == 200


def test_role_change_applies_immediately(secured):
    u = auth.create_user("ana", "data_analyst", "motdepasse1")
    auth.create_user("adm", "admin", "motdepasse1")
    h, adm = login(secured, "ana", "motdepasse1"), login(secured, "adm", "motdepasse1")
    assert secured.get("/datasets", headers=h).status_code == 200
    assert secured.patch(f"/auth/users/{u['id']}", json={"role": "lecteur"}, headers=adm).status_code == 200
    assert secured.get("/datasets", headers=h).status_code == 403       # même jeton, nouveau rôle
    assert secured.patch(f"/auth/users/{u['id']}", json={"active": False}, headers=adm).status_code == 200
    assert secured.get("/models", headers=h).status_code == 401


def test_admin_manages_users_and_keys(secured):
    auth.create_user("adm", "admin", "motdepasse1")
    adm = login(secured, "adm", "motdepasse1")
    r = secured.post("/auth/users", json={"username": "leo", "role": "lecteur", "password": "motdepasse1"}, headers=adm)
    assert r.status_code == 201
    leo_id = r.json()["id"]
    assert secured.post("/auth/users", json={"username": "leo", "role": "lecteur"}, headers=adm).status_code == 400
    assert secured.post("/auth/users", json={"username": "x", "role": "chef"}, headers=adm).status_code == 400
    names = [u["username"] for u in secured.get("/auth/users", headers=adm).json()]
    assert names == ["adm", "leo"]
    key = secured.post(f"/auth/users/{leo_id}/keys", json={"name": "script"}, headers=adm).json()
    assert secured.get("/models", headers={"X-API-Key": key["key"]}).status_code == 200
    assert [k["name"] for k in secured.get(f"/auth/users/{leo_id}/keys", headers=adm).json()] == ["script"]
    assert secured.delete(f"/auth/users/{leo_id}/keys/{key['id']}", headers=adm).json()["revoked"]
    assert secured.get("/models", headers={"X-API-Key": key["key"]}).status_code == 401
    # mot de passe remis à zéro par l'administrateur
    assert secured.patch(f"/auth/users/{leo_id}", json={"password": "remis-a-zero"}, headers=adm).status_code == 200
    login(secured, "leo", "remis-a-zero")
    assert secured.delete(f"/auth/users/{leo_id}", headers=adm).status_code == 204
    assert secured.get(f"/auth/users/{leo_id}/keys", headers=adm).status_code == 404
    assert auth.list_keys(leo_id) == []


def test_last_admin_is_protected(secured):
    me = auth.create_user("adm", "admin", "motdepasse1")
    adm = login(secured, "adm", "motdepasse1")
    for body in ({"role": "lecteur"}, {"active": False}):
        r = secured.patch(f"/auth/users/{me['id']}", json=body, headers=adm)
        assert r.status_code == 400 and "dernier administrateur" in r.json()["detail"]
    assert secured.delete(f"/auth/users/{me['id']}", headers=adm).status_code == 400
    other = auth.create_user("adm2", "admin", "motdepasse1")
    assert secured.patch(f"/auth/users/{me['id']}", json={"role": "lecteur"}, headers=adm).status_code == 200
    assert auth.get_user(other["id"])["role"] == "admin"


def test_every_route_declares_a_permission():
    """Chaque route protégée dit quel droit elle exige : aucune n'est seulement « connecté »,
    sauf celles du compte connecté (ses clés, son mot de passe)."""
    import main
    self_routes = {"/auth/me", "/auth/keys", "/auth/keys/{key_id}", "/auth/password"}
    missing = []
    for route in main.router.routes:
        perms = [getattr(d.dependency, "permission", None) for d in route.dependencies]
        if route.path not in self_routes and not any(perms):
            missing.append(f"{route.methods} {route.path}")
    assert not missing, missing
    assert {r.path for r in main.public.routes} == {"/auth/status", "/auth/login"}


def test_auth_off_ignores_roles(client, monkeypatch):
    monkeypatch.delenv("MLHUB_AUTH", raising=False)
    assert client.get("/datasets").status_code == 200
    assert client.get("/auth/users").status_code == 200   # rien à protéger : usage local, comme avant


def test_bootstrap_generates_admin_password(client, monkeypatch, caplog):
    monkeypatch.setenv("MLHUB_AUTH", "1")
    monkeypatch.delenv("MLHUB_ADMIN_PASSWORD", raising=False)
    pw = auth.bootstrap()
    assert pw and len(pw) >= 20 and pw in caplog.text
    assert auth.login("admin", pw)["user"]["role"] == "admin"
    assert auth.bootstrap() is None                   # une seule fois : des comptes existent


def test_bootstrap_admin_from_env(client, monkeypatch):
    monkeypatch.setenv("MLHUB_AUTH", "1")
    monkeypatch.setenv("MLHUB_ADMIN_PASSWORD", "premier-mdp")
    auth.bootstrap()
    assert auth.find_user("admin")["role"] == "admin"
    monkeypatch.setenv("MLHUB_ADMIN_PASSWORD", "autre-mdp")
    auth.bootstrap()                      # des comptes existent : rien ne change
    assert auth.login("admin", "premier-mdp")["user"]["username"] == "admin"


def test_author_recorded_on_jobs_and_cards(secured):
    from test_api import messy_df, upload
    from conftest import wait_job
    auth.create_user("ana", "data_analyst", "motdepasse1")
    h = login(secured, "ana", "motdepasse1")
    data = messy_df().to_csv(index=False).encode()
    ds = secured.post("/datasets", files={"file": ("c.csv", data)}, headers=h).json()["id"]
    r = secured.post("/train", json={"dataset_id": ds, "target": "churn", "algorithm": "random_forest",
                                     "task": "classification", "model_name": "signe"}, headers=h)
    job = secured.get(f"/jobs/{r.json()['job_id']}", headers=h).json()
    assert job["meta"]["user"] == "ana"
    t0 = __import__("time").time()
    while job["status"] not in ("done", "error"):
        job = secured.get(f"/jobs/{job['id']}", headers=h).json()
        assert __import__("time").time() - t0 < 60
    assert job["status"] == "done", job["error"]
    card = secured.get("/models/signe/1", headers=h).json()
    assert card["created_by"] == "ana"


def test_no_author_without_auth(client, monkeypatch):
    monkeypatch.delenv("MLHUB_AUTH", raising=False)
    from test_api import upload, train_ok
    res = train_ok(client, upload(client), name="anonyme")
    assert "created_by" not in client.get(f"/models/{res['name']}/{res['version']}").json()
