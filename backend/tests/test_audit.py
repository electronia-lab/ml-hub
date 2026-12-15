"""Journal d'activité : qui a fait quoi, quand."""
import pytest

import audit
import auth
from conftest import wait_job
from test_api import messy_df, upload


def actions(client, **params):
    return client.get("/audit", params=params).json()


def test_actions_are_logged_without_auth(client, monkeypatch):
    monkeypatch.delenv("MLHUB_AUTH", raising=False)
    ds = upload(client)
    r = client.post("/train", json={"dataset_id": ds, "target": "churn", "algorithm": "random_forest",
                                    "task": "classification", "model_name": "journal"})
    assert wait_job(client, r.json()["job_id"])["status"] == "done"
    client.post("/predict/journal/1", json={"rows": [{"age": 30, "income": 1, "city": "Paris", "flag": "True"}] * 3})
    client.get("/models")                                    # lecture : non notée
    client.post(f"/datasets/{ds}/leak-check", json={"target": "churn", "task": "classification"})   # calcul : non noté
    log = actions(client)
    names = [i["action"] for i in log["items"]]
    assert names == ["predict", "model_saved", "train", "upload_dataset"]   # le plus récent d'abord
    pred = log["items"][0]
    assert pred["target"] == "journal v1" and pred["details"] == {"rows": 3} and pred["status"] == 200
    assert pred["user"] is None
    assert log["items"][1]["details"]["algorithm"] == "random_forest"


def test_users_logins_and_refusals_logged(client, monkeypatch):
    monkeypatch.setenv("MLHUB_AUTH", "1")
    auth.create_user("adm", "admin", "motdepasse1")
    auth.create_user("leo", "lecteur", "motdepasse1")
    assert client.post("/auth/login", json={"username": "leo", "password": "faux"}).status_code == 401
    tok = client.post("/auth/login", json={"username": "leo", "password": "motdepasse1"}).json()["access_token"]
    leo = {"Authorization": f"Bearer {tok}"}
    assert client.get("/datasets", headers=leo).status_code == 403
    tok = client.post("/auth/login", json={"username": "adm", "password": "motdepasse1"}).json()["access_token"]
    adm = {"Authorization": f"Bearer {tok}"}
    client.post("/auth/users/2/keys", json={}, headers=adm)
    assert client.get("/audit", headers=leo).status_code == 403     # réservé aux administrateurs
    log = client.get("/audit", headers=adm).json()
    seen = [(i["action"], i["user"], i["status"]) for i in log["items"]]
    assert ("login_failed", None, 401) in seen and ("login", "leo", 200) in seen
    assert ("datasets", "leo", 403) in seen and ("new_user_key", "adm", 201) in seen
    failed = next(i for i in log["items"] if i["action"] == "login_failed")
    assert failed["target"] == "leo"
    # rien de secret dans le journal
    text = str(log)
    assert "motdepasse1" not in text and "mlh_" not in text and "Bearer" not in text
    # filtres
    only = client.get("/audit", params={"user": "leo"}, headers=adm).json()["items"]
    assert only and all(i["user"] == "leo" for i in only)
    refused = client.get("/audit", params={"refused": True}, headers=adm).json()["items"]
    assert refused and all(i["status"] in (401, 403) for i in refused)
    assert "leo" in log["users"] and "login" in log["actions"]


def test_pagination_and_pruning(client, monkeypatch):
    for i in range(7):
        audit.record("essai", "x", str(i), 200)
    page = actions(client, action="essai", limit=3)
    assert [i["target"] for i in page["items"]] == ["6", "5", "4"] and page["more"]
    page2 = actions(client, action="essai", limit=3, before=page["items"][-1]["id"])
    assert [i["target"] for i in page2["items"]] == ["3", "2", "1"]
    import db, sqlalchemy as sa
    with audit._db().begin() as c:
        c.execute(db.audit_log.update().where(db.audit_log.c.target == "0").values(at="2000-01-01T00:00:00"))
    assert audit.prune() == 1
    monkeypatch.setenv("MLHUB_AUDIT_DAYS", "0")
    assert audit.prune() == 0


def test_audit_failure_never_breaks_request(client, monkeypatch):
    monkeypatch.setattr(audit, "_db", lambda: (_ for _ in ()).throw(RuntimeError("base en panne")))
    assert client.post("/datasets", files={"file": ("a.csv", b"a,b\n1,2\n3,4\n")}).status_code == 200
