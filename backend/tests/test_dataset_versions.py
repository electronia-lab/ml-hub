"""Versions des datasets : fichier exact gardé pour chaque version, téléchargement, réimport, ménage."""
import hashlib

import storage
from test_api import messy_df, train_ok, upload


def test_snapshot_kept_after_dataset_deleted(client):
    ds = upload(client)
    raw = (storage.DATASETS / f"{ds}.csv").read_bytes()
    train_ok(client, ds, name="churn")
    card = client.get("/models/churn/1").json()
    assert card["dataset_sha256"] == hashlib.sha256(raw).hexdigest() and card["dataset_bytes"] == len(raw)
    # le dataset disparaît de la liste : la version garde ses données
    assert client.delete(f"/datasets/{ds}").status_code in (200, 204)
    assert ds not in client.get("/datasets").json()
    r = client.get("/models/churn/1/dataset")
    assert r.status_code == 200 and r.content == raw
    assert "attachment" in r.headers["content-disposition"]
    # réimport : nouveau dataset au contenu identique, utilisable pour réentraîner
    new = client.post("/models/churn/1/dataset/restore").json()["dataset_id"]
    assert (storage.DATASETS / f"{new}.csv").read_bytes() == raw
    train_ok(client, new, name="churn")
    assert client.get("/models/churn/2").json()["dataset_sha256"] == card["dataset_sha256"]
    # un seul fichier figé pour un même contenu
    assert len(list(storage.SNAPSHOTS.glob("*.csv"))) == 1
    # téléchargement noté dans le journal
    assert client.get("/audit", params={"action": "model_dataset"}).json()["items"]


def test_prune_when_no_version_uses_it(client):
    a = upload(client)
    b = upload(client, messy_df(300, seed=5))
    train_ok(client, a, name="m1")
    train_ok(client, b, name="m2")
    assert len(list(storage.SNAPSHOTS.glob("*.csv"))) == 2
    client.delete("/models/m2/1")
    left = list(storage.SNAPSHOTS.glob("*.csv"))
    assert [p.stem for p in left] == [client.get("/models/m1/1").json()["dataset_sha256"]]
    client.delete("/models/m1")
    assert list(storage.SNAPSHOTS.glob("*.csv")) == []
    # les datasets eux-mêmes ne sont pas touchés
    assert {a, b} <= set(client.get("/datasets").json())


def test_old_or_unknown_versions(client):
    ds = upload(client)
    train_ok(client, ds, name="churn")
    card = storage.load_card("churn", 1)
    card.pop("dataset_sha256")
    storage.replace_card("churn", 1, card)
    r = client.get("/models/churn/1/dataset")
    assert r.status_code == 404 and "avant cette fonction" in r.json()["detail"]
    assert client.post("/models/churn/1/dataset/restore").status_code == 404
    assert client.get("/models/churn/7/dataset").status_code == 404
