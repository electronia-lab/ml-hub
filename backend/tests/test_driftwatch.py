"""Alertes de dérive : lots, flux de petites prédictions, déduplication, journal d'activité, routes."""
import json

import pytest

import driftwatch
from test_api import messy_df, train_ok, upload


@pytest.fixture(autouse=True)
def fresh_windows():
    driftwatch._windows.clear()
    yield
    driftwatch._windows.clear()


def rows_of(df):
    return json.loads(df.drop(columns=["churn"]).to_json(orient="records"))


def shifted(n=400, seed=7):
    df = messy_df(n, seed)
    df["age"] = df["age"] + 45            # population bien plus âgée qu'à l'entraînement
    return df


def test_csv_batch_alert_dedup_ack(client):
    ds = upload(client)
    train_ok(client, ds, name="churn")
    # données semblables : pas d'alerte
    same = messy_df(400, seed=3).drop(columns=["churn"]).to_csv(index=False).encode()
    r = client.post("/predict-csv/churn/1", files={"file": ("ok.csv", same)})
    assert r.status_code == 200 and r.json()["drift_alert"] is None
    assert client.get("/models/churn/drift-alerts").json() == []
    # données décalées : alerte, avec la colonne en cause
    data = shifted().drop(columns=["churn"]).to_csv(index=False).encode()
    r = client.post("/predict-csv/churn/1", files={"file": ("new.csv", data)})
    assert r.status_code == 200 and r.json()["drift_alert"]
    alerts = client.get("/models/churn/drift-alerts").json()
    assert len(alerts) == 1
    a = alerts[0]
    assert a["level"] == "forte" and a["source"] == "csv" and a["n_rows"] == 400 and a["version"] == 1
    assert a["columns"][0]["name"] == "age" and a["columns"][0]["psi"] > 0.25
    # même alerte dans les 24 h : pas de doublon
    assert client.post("/predict-csv/churn/1", files={"file": ("new.csv", data)}).json()["drift_alert"] is None
    # journal d'activité
    log = client.get("/audit", params={"action": "drift_alert"}).json()["items"]
    assert len(log) == 1 and log[0]["target"] == "churn v1" and log[0]["details"]["columns"][0] == "age"
    # marquer comme vues : plus affichées, mais gardées
    assert client.post("/models/churn/drift-alerts/ack").json() == {"acknowledged": 1}
    assert client.get("/models/churn/drift-alerts").json() == []
    assert client.get("/drift-alerts", params={"all": True}).json()[0]["acknowledged_at"]
    # vue : une nouvelle dérive est de nouveau signalée
    assert client.post("/predict-csv/churn/1", files={"file": ("new.csv", data)}).json()["drift_alert"]


def test_stream_of_small_predictions(client):
    ds = upload(client)
    train_ok(client, ds, name="churn")
    rows = rows_of(shifted(200))
    for i in range(0, 190, 10):                    # 190 lignes : pas encore jugé
        assert client.post("/predict/churn", json={"rows": rows[i:i + 10]}).status_code == 200
    assert client.get("/drift-alerts").json() == []
    for row in rows[190:200]:                      # une ligne à la fois : 200 lignes atteintes
        assert client.post("/predict/churn", json={"row": row}).status_code == 200
    alerts = client.get("/drift-alerts").json()
    assert len(alerts) == 1 and alerts[0]["source"] == "flux" and alerts[0]["n_rows"] == 200
    # un lot de l'API (≥ 30 lignes) est jugé à lui seul
    client.post("/models/churn/drift-alerts/ack")
    assert client.post("/predict/churn/1", json={"rows": rows[:40]}).status_code == 200
    assert client.get("/drift-alerts").json()[0]["source"] == "lot"


def test_alert_levels_and_cleanup(client, monkeypatch):
    ds = upload(client)
    train_ok(client, ds, name="churn")
    data = shifted().drop(columns=["churn"]).to_csv(index=False).encode()
    monkeypatch.setenv("MLHUB_DRIFT_ALERT", "off")
    assert client.post("/predict-csv/churn/1", files={"file": ("new.csv", data)}).json()["drift_alert"] is None
    monkeypatch.setenv("MLHUB_DRIFT_ALERT", "forte")
    assert client.post("/predict-csv/churn/1", files={"file": ("new.csv", data)}).json()["drift_alert"]
    # renommage puis suppression du modèle : les alertes suivent puis disparaissent
    client.patch("/models/churn", json={"new_name": "churn2"})
    assert len(client.get("/models/churn2/drift-alerts").json()) == 1
    client.delete("/models/churn2")
    assert client.get("/drift-alerts", params={"all": True}).json() == []


def test_watch_never_breaks_prediction(client, monkeypatch):
    ds = upload(client)
    train_ok(client, ds, name="churn")
    monkeypatch.setattr(driftwatch.drift, "compare", lambda *a: 1 / 0)
    r = client.post("/predict/churn/1", json={"rows": rows_of(shifted(40))})
    assert r.status_code == 200
