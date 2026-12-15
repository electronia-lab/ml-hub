"""Réentraînements planifiés : calcul des dates, passages, données « le plus récent import », routes."""
import os
import time
from datetime import datetime
from zoneinfo import ZoneInfo

import main
import schedules
from conftest import wait_job
from test_api import messy_df, train_ok, upload

PARIS = "Europe/Paris"


def ts(*a):
    return datetime(*a, tzinfo=ZoneInfo(PARIS)).timestamp()


def test_next_run_dates():
    # première date : la prochaine fois qu'il est 3 h à Paris
    assert schedules.next_run(7, 3, PARIS, ts(2026, 3, 10, 10, 0)) == ts(2026, 3, 11, 3)
    assert schedules.next_run(7, 3, PARIS, ts(2026, 3, 10, 2, 0)) == ts(2026, 3, 10, 3)
    # passage suivant : N jours plus tard à la même heure locale, changement d'heure compris (29 mars 2026)
    assert schedules.next_run(7, 3, PARIS, ts(2026, 3, 25, 3, 0, 5), planned=ts(2026, 3, 25, 3)) == ts(2026, 4, 1, 3)
    # serveur arrêté longtemps : pas de rattrapage, prochaine heure prévue
    assert schedules.next_run(1, 3, PARIS, ts(2026, 5, 1, 12), planned=ts(2026, 4, 1, 3)) == ts(2026, 5, 2, 3)
    assert schedules.next_run(1, 0, "Inconnu/Nulle-part", 0) == 86400   # fuseau inconnu : UTC


def test_schedule_routes_and_runs(client):
    ds = upload(client)
    res = train_ok(client, ds, name="churn", params={"n_estimators": 20})
    r = client.post("/models/churn/schedules", json={"dataset_id": ds, "source": "latest", "every_days": 7,
                                                     "hour": 3, "tz": PARIS})
    assert r.status_code == 201, r.text
    s = r.json()
    assert s["enabled"] and s["only_new"] and s["next_run_at"] > time.time()
    assert [x["id"] for x in client.get("/models/churn/schedules").json()] == [s["id"]]

    # échéance passée : le fil des planifications lancerait le réentraînement
    with schedules._db().begin() as c:
        c.execute(schedules.db.schedules.update().values(next_run_at=time.time() - 10))
    assert schedules.run_due(main.scheduled_retrain) == 1
    assert schedules.run_due(main.scheduled_retrain) == 0          # déjà réservé : pas deux fois
    s = client.get("/schedules").json()[0]
    assert s["last_status"] == "launched" and s["last_dataset"] == ds and s["next_run_at"] > time.time()
    job = wait_job(client, s["last_job_id"], timeout=120)
    assert job["status"] == "done", job["error"]
    assert job["meta"]["schedule"] == s["id"]
    v2 = client.get(f"/models/churn/{job['result']['version']}").json()
    assert v2["version"] == res["version"] + 1 and v2["retrained_from"]["schedule"] == s["id"]

    # pas de nouvel import : passage sauté ; nouvel import du même fichier : il est pris
    r = client.post(f"/schedules/{s['id']}/run").json()
    assert r["last_status"] == "skipped" and "Pas de nouvelles données" in r["last_message"]
    time.sleep(0.05)
    ds2 = upload(client, messy_df(seed=5))          # même nom de fichier : « clients-2 »
    os.utime(schedules.storage.DATASETS / f"{ds2}.csv")
    r = client.post(f"/schedules/{s['id']}/run").json()
    assert r["last_status"] == "launched" and r["last_dataset"] == ds2
    assert wait_job(client, r["last_job_id"], timeout=120)["status"] == "done"

    # dataset sans la cible : erreur notée, sans arrêter les planifications
    bad = upload(client, messy_df().drop(columns=["churn"]), name="autre.csv")
    r = client.patch(f"/schedules/{s['id']}", json={"source": "dataset", "dataset_id": bad}).json()
    assert r["source"] == "dataset"
    r = client.post(f"/schedules/{s['id']}/run").json()
    assert r["last_status"] == "error" and "churn" in r["last_message"]

    # désactivation, renommage du modèle, suppression
    assert client.patch(f"/schedules/{s['id']}", json={"enabled": False}).json()["enabled"] is False
    assert client.patch("/models/churn", json={"new_name": "churn2"}).status_code == 200
    assert client.get("/models/churn2/schedules").json()[0]["id"] == s["id"]
    assert client.delete(f"/schedules/{s['id']}").status_code == 204
    assert client.get("/schedules").json() == []
    assert client.delete(f"/schedules/{s['id']}").status_code == 404


def test_schedule_refused(client):
    ds = upload(client)
    train_ok(client, ds, name="churn")
    cases = [({"dataset_id": ds, "every_days": 0}, 400), ({"dataset_id": ds, "hour": 24}, 400),
             ({"dataset_id": ds, "source": "ftp"}, 400), ({"dataset_id": ds, "tz": "Mars/Olympus"}, 400),
             ({"dataset_id": "absent"}, 404), ({}, 400)]
    for body, code in cases:
        r = client.post("/models/churn/schedules", json=body)
        assert r.status_code == code, (body, r.text)
    assert client.post("/models/inconnu/schedules", json={"dataset_id": ds}).status_code == 404
    # suppression de toutes les versions : la planification part avec
    assert client.post("/models/churn/schedules", json={"dataset_id": ds}).status_code == 201
    client.delete("/models/churn")
    assert client.get("/schedules").json() == []
