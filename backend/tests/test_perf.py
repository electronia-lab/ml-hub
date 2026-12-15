"""Performances et robustesse : limites, caches et index (voir docs/architecture.md, « Performances »)."""
import numpy as np
import pandas as pd
import sqlalchemy as sa

import auth
import db
import jobs
import storage
from test_api import messy_df, train_ok, upload

ROW = {"age": 40, "income": 30000, "city": "Lyon", "flag": "True"}


# ---------- échecs de connexion ----------
def test_login_failures_are_rate_limited(client, monkeypatch):
    monkeypatch.setenv("MLHUB_AUTH", "1")
    monkeypatch.setenv("MLHUB_LOGIN_RATE_LIMIT", "3")
    auth.create_user("alice", "admin", "motdepasse1")
    for _ in range(3):
        assert client.post("/auth/login", json={"username": "alice", "password": "faux"}).status_code == 401
    r = client.post("/auth/login", json={"username": "alice", "password": "motdepasse1"})
    assert r.status_code == 429 and 1 <= int(r.headers["Retry-After"]) <= 60   # même le bon mot de passe attend
    assert client.post("/auth/login", json={"username": "ALICE ", "password": "x"}).status_code == 429
    # l'adresse aussi est bloquée : un autre compte depuis la même adresse attend
    auth.create_user("bob", "admin", "motdepasse1")
    assert client.post("/auth/login", json={"username": "bob", "password": "motdepasse1"}).status_code == 429
    # les refus répétés ne remplissent pas le journal : seuls les échecs sont notés
    with storage._db().connect() as c:
        rows = list(c.execute(sa.select(db.audit_log.c.action, db.audit_log.c.status)))
    assert sum(1 for a, s in rows if a == "login_failed") == 3 and not any(s == 429 for _, s in rows)


def test_unknown_api_keys_are_rate_limited(client, monkeypatch):
    monkeypatch.setenv("MLHUB_AUTH", "1")
    monkeypatch.setenv("MLHUB_LOGIN_RATE_LIMIT", "2")
    user = auth.create_user("prog", "lecteur")
    good = {"X-API-Key": auth.create_key(user["id"])["key"]}
    for i in range(2):
        assert client.get("/models", headers={"X-API-Key": f"mlh_faux{i}"}).status_code == 401
    assert client.get("/models", headers={"X-API-Key": "mlh_faux9"}).status_code == 429
    assert client.get("/models", headers=good).status_code == 429   # même adresse : on attend
    monkeypatch.setenv("MLHUB_LOGIN_RATE_LIMIT", "0")                 # 0 : sans limite
    assert client.get("/models", headers=good).status_code == 200


# ---------- tailles et nombres de lignes ----------
def test_upload_too_large_refused(client, monkeypatch):
    monkeypatch.setenv("MLHUB_MAX_UPLOAD_MB", "1")
    big = b"a,b\n" + b"1,2\n" * 300_000                      # ~1,2 Mo
    r = client.post("/datasets", files={"file": ("gros.csv", big)})
    assert r.status_code == 413 and "1 Mo" in r.json()["detail"]
    assert client.get("/datasets").json() == []             # rien n'est resté sur le disque
    small = client.post("/datasets", files={"file": ("petit.csv", b"a,b\n1,2\n3,4\n")})
    assert small.status_code == 200


def test_predict_row_limits(client, monkeypatch):
    ds = upload(client)
    train_ok(client, ds, name="lim")
    import main
    monkeypatch.setattr(main, "API_MAX_ROWS", 3)
    r = client.post("/predict/lim/1", json={"rows": [ROW] * 4})
    assert r.status_code == 400 and "3 au plus" in r.json()["detail"]
    assert client.post("/predict/lim/1", json={"rows": [ROW] * 3}).status_code == 200
    assert client.post("/predict/lim", json={"rows": [ROW] * 4}).status_code == 400
    monkeypatch.setenv("MLHUB_MAX_PREDICT_ROWS", "5")
    csv = pd.DataFrame([ROW] * 6).to_csv(index=False).encode()
    r = client.post("/predict-csv/lim/1", files={"file": ("p.csv", csv)})
    assert r.status_code == 400 and "5 au plus" in r.json()["detail"]


def test_predict_csv_empty_and_infinite_values(client):
    ds = upload(client)
    train_ok(client, ds, name="vals")
    df = messy_df(n=40, seed=3).drop(columns=["churn"])
    df.loc[0, "income"] = np.inf          # lu comme l'infini par pandas : renvoyé vide, jamais « Infinity »
    df.loc[1, "city"] = None
    r = client.post("/predict-csv/vals/1", files={"file": ("p.csv", df.to_csv(index=False).encode())})
    assert r.status_code == 200, r.text
    body = r.json()
    assert len(body["rows"]) == 40 and body["columns"][-1] == "prediction_churn"
    assert body["rows"][0]["income"] is None and body["rows"][1]["city"] is None
    assert all(row["prediction_churn"] in ("oui", "non") for row in body["rows"])
    assert body["rows"][2]["client_id"] == df.loc[2, "client_id"]


# ---------- file d'attente ----------
def test_queue_limit(client, monkeypatch):
    ds = upload(client)
    monkeypatch.setenv("MLHUB_MAX_QUEUED", "1")
    monkeypatch.setattr(jobs, "queue_full", lambda: True)
    r = client.post("/train", json={"dataset_id": ds, "target": "churn", "algorithm": "random_forest",
                                    "task": "classification", "model_name": "q"})
    assert r.status_code == 429 and r.headers["Retry-After"] == "30"
    monkeypatch.undo()
    assert jobs.max_queued() == 20


# ---------- caches ----------
def test_card_cache_follows_writes(client):
    ds = upload(client)
    train_ok(client, ds, name="fc")
    train_ok(client, ds, name="fc")
    card = storage.load_card("fc", 1)
    card["features"].clear()                                   # une copie : le cache n'est pas touché
    assert storage.load_card("fc", 1)["features"]
    assert client.post("/predict/fc", json={"row": ROW}).json()["version"] == 2
    client.post("/models/fc/1/promote")
    assert client.post("/predict/fc", json={"row": ROW}).json()["version"] == 1
    assert client.get("/models/fc/1").json()["promoted"] is True
    client.post("/models/fc/unpromote")
    assert client.post("/predict/fc", json={"row": ROW}).json()["version"] == 2
    client.delete("/models/fc/2")
    assert client.post("/predict/fc", json={"row": ROW}).json()["version"] == 1
    assert client.post("/predict/fc/2", json={"rows": [ROW]}).status_code == 404
    client.patch("/models/fc", json={"new_name": "fc2"})
    assert client.get("/models/fc/1").status_code == 404 and client.get("/models/fc2/1").json()["name"] == "fc2"


def test_dataset_cache(client):
    ds = upload(client)
    path = storage.DATASETS / f"{ds}.csv"
    a = storage.load_dataset(ds)
    a["age"] = -1                                              # modifier la copie ne change pas le cache
    assert (storage.load_dataset(ds)["age"] != -1).all()
    # fichier remplacé : relu
    path.write_bytes(b"x,y\n1,2\n3,4\n5,6\n")
    assert list(storage.load_dataset(ds).columns) == ["x", "y"]
    client.delete(f"/datasets/{ds}")
    try:
        storage.load_dataset(ds)
        raise AssertionError("dataset supprimé encore lu")
    except FileNotFoundError:
        pass


# ---------- base ----------
def test_indexes_added_to_existing_database(client):
    eng = storage._db()
    with eng.begin() as c:
        c.execute(sa.text("DROP INDEX ix_ab_tests_model_status"))
    assert "ix_ab_tests_model_status" not in {i["name"] for i in sa.inspect(eng).get_indexes("ab_tests")}
    db.ensure_indexes(eng)
    assert "ix_ab_tests_model_status" in {i["name"] for i in sa.inspect(eng).get_indexes("ab_tests")}
    with eng.connect() as c:
        assert c.execute(sa.select(db.schema_info.c.version)).scalar_one() == db.SCHEMA_VERSION


def test_history_and_users_lists(client, monkeypatch):
    ds = upload(client)
    train_ok(client, ds, name="h1")
    train_ok(client, ds, name="h2")
    assert [v["version"] for v in client.get("/models/h1/history").json()["versions"]] == [1]
    monkeypatch.setenv("MLHUB_AUTH", "1")
    adm = auth.create_user("adm", "admin", "motdepasse1")
    other = auth.create_user("leo", "lecteur")
    auth.create_key(adm["id"])
    k = auth.create_key(other["id"])
    auth.create_key(other["id"])
    auth.revoke_key(k["id"])
    tok = client.post("/auth/login", json={"username": "adm", "password": "motdepasse1"}).json()["access_token"]
    users = client.get("/auth/users", headers={"Authorization": f"Bearer {tok}"}).json()
    assert {u["username"]: u["keys"] for u in users} == {"adm": 1, "leo": 1}
