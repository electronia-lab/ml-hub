"""Webhooks : configuration, signature, fin d'entraînement (réussi ou en échec), alerte de dérive, essai."""
import hashlib
import hmac
import json
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest

import notify
from test_api import messy_df, train_ok, upload, wait_job


@pytest.fixture
def receiver():
    """Petit serveur HTTP local qui garde ce qu'il reçoit ; `codes` : réponses à renvoyer, dans l'ordre."""
    got, codes = [], []

    class H(BaseHTTPRequestHandler):
        def do_POST(self):
            body = self.rfile.read(int(self.headers["Content-Length"]))
            got.append({"headers": self.headers, "body": body, "path": self.path})
            self.send_response(codes.pop(0) if codes else 200)
            self.end_headers()

        def log_message(self, *a):
            pass

    srv = HTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{srv.server_port}", got, codes
    srv.shutdown()


def events(got):
    return [json.loads(g["body"])["event"] for g in got]


def test_webhook_crud_and_validation(client):
    r = client.get("/webhooks").json()
    assert r["items"] == [] and "train.succeeded" in r["events"]
    for bad in ({"name": "", "url": "http://x", "events": ["ping"]},
                {"name": "a", "url": "ftp://x", "events": ["train.failed"]},
                {"name": "a", "url": "http://x", "events": []},
                {"name": "a", "url": "http://x", "events": ["inconnu"]}):
        assert client.post("/webhooks", json=bad).status_code == 400
    h = client.post("/webhooks", json={"name": "Équipe", "url": "https://exemple.test/hook",
                                       "events": ["train.succeeded", "train.failed"]}).json()
    assert h["enabled"] and h["secret"].startswith("whsec_")
    h2 = client.patch(f"/webhooks/{h['id']}", json={"enabled": False, "new_secret": True}).json()
    assert not h2["enabled"] and h2["secret"] != h["secret"] and h2["url"] == h["url"]
    assert client.patch("/webhooks/999", json={"enabled": True}).status_code == 404
    assert client.delete(f"/webhooks/{h['id']}").status_code == 204
    assert client.delete(f"/webhooks/{h['id']}").status_code == 404
    assert client.get("/webhooks").json()["items"] == []


def test_train_events_signed(client, receiver):
    url, got, _ = receiver
    h = client.post("/webhooks", json={"name": "ci", "url": url + "/hook",
                                       "events": ["train.succeeded", "train.failed"]}).json()
    client.post("/webhooks", json={"name": "off", "url": url + "/off", "events": ["train.succeeded"],
                                   "enabled": False})
    ds = upload(client)
    train_ok(client, ds, name="churn")
    notify.flush()
    assert events(got) == ["train.succeeded"] and got[0]["path"] == "/hook"
    g = got[0]
    assert g["headers"]["X-MLHub-Event"] == "train.succeeded"
    expected = "sha256=" + hmac.new(h["secret"].encode(), g["body"], hashlib.sha256).hexdigest()
    assert g["headers"]["X-MLHub-Signature"] == expected
    data = json.loads(g["body"])["data"]
    assert data["model_name"] == "churn" and data["status"] == "done" and data["result"]["version"] == 1
    # entraînement en échec (paramètre refusé dans le calcul) : train.failed avec l'erreur
    r = client.post("/train", json={"dataset_id": ds, "target": "churn", "algorithm": "random_forest",
                                    "params": {"n_estimators": 0}, "model_name": "churn"})
    if r.status_code == 202:
        wait_job(client, r.json()["job_id"])
        notify.flush()
        assert events(got)[-1] == "train.failed"
        assert json.loads(got[-1]["body"])["data"]["error"]
    notify.job_finished({"id": "j1", "status": "cancelled", "error": "Annulé", "meta": {"kind": "train",
                                                                                     "model_name": "m"}})
    notify.job_finished({"id": "j2", "status": "done", "meta": {"kind": "cv"}})   # pas un entraînement
    notify.flush()
    assert events(got)[-1] == "train.failed" and json.loads(got[-1]["body"])["data"]["error"] == "Annulé"
    assert events(got).count("train.succeeded") == 1
    hooks = {x["name"]: x for x in client.get("/webhooks").json()["items"]}
    assert hooks["ci"]["last_status"] == 200 and hooks["ci"]["last_error"] is None
    assert hooks["off"]["last_at"] is None


def test_failures_retry_and_test_button(client, receiver, monkeypatch):
    url, got, codes = receiver
    monkeypatch.setattr(notify, "RETRY_DELAY", 0)
    h = client.post("/webhooks", json={"name": "ci", "url": url, "events": ["train.succeeded"]}).json()
    # essai : pas de second envoi, résultat renvoyé
    codes.append(404)
    assert client.post(f"/webhooks/{h['id']}/test").json() == {"status": 404, "error": "réponse 404 Not Found"}
    assert events(got) == ["ping"]
    assert client.post(f"/webhooks/{h['id']}/test").json() == {"status": 200, "error": None}
    # 500 puis 200 : second essai réussi
    codes.extend([500, 200])
    notify.emit("train.succeeded", {"model_name": "x"})
    notify.flush()
    assert events(got)[-2:] == ["train.succeeded", "train.succeeded"]
    assert client.get("/webhooks").json()["items"][0]["last_status"] == 200
    # destinataire injoignable : noté dans la fiche du webhook et dans le journal d'activité
    client.patch(f"/webhooks/{h['id']}", json={"url": "http://127.0.0.1:9/rien"})
    notify.emit("train.succeeded", {"model_name": "x"})
    notify.flush()
    hook = client.get("/webhooks").json()["items"][0]
    assert hook["last_status"] is None and hook["last_error"].startswith("pas de réponse")
    log = client.get("/audit", params={"action": "webhook_failed"}).json()["items"]
    assert len(log) == 1 and log[0]["target"] == "ci"


def test_drift_alert_event(client, receiver):
    url, got, _ = receiver
    client.post("/webhooks", json={"name": "dérive", "url": url, "events": ["drift.alert"]})
    ds = upload(client)
    train_ok(client, ds, name="churn")
    df = messy_df(400, seed=7).drop(columns=["churn"])
    df["age"] = df["age"] + 45
    r = client.post("/predict-csv/churn/1", files={"file": ("new.csv", df.to_csv(index=False).encode())})
    assert r.json()["drift_alert"]
    notify.flush()
    assert events(got) == ["drift.alert"]      # pas d'envoi pour l'entraînement (non choisi)
    data = json.loads(got[0]["body"])["data"]
    assert data["model_name"] == "churn" and data["columns"][0]["name"] == "age"
