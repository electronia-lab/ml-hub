"""Processus de calcul séparés (worker.py) : annulation immédiate, plantage, erreurs, remplacement.

Les autres tests calculent dans leur propre processus (MLHUB_INPROCESS=1) ; ceux-ci démarrent de vrais
processus, comme le serveur.
"""
import time

import numpy as np
import pandas as pd
import pytest

import jobs
import storage
import worker
from conftest import wait_job
from test_api import messy_df, upload


@pytest.fixture()
def procs(monkeypatch):
    monkeypatch.setattr(worker, "INPROCESS", False)
    yield
    monkeypatch.setattr(worker, "TEST_HOOK", None)
    worker.shutdown()


def big_df(n=6000):
    rng = np.random.default_rng(1)
    df = pd.DataFrame({f"x{i}": rng.normal(size=n) for i in range(10)})
    df["y"] = np.where(df.x0 + df.x1 * df.x2 + rng.normal(0, 1, n) > 0, "oui", "non")
    return df


def start(client, ds, target, name, **extra):
    body = {"dataset_id": ds, "target": target, "algorithm": "random_forest", "task": "classification",
            "model_name": name, "params": {}, **extra}
    r = client.post("/train", json=body)
    assert r.status_code == 202, r.text
    return r.json()["job_id"]


def test_training_in_separate_process(client, procs):
    ds = upload(client, messy_df(), sep=";", decimal=",")
    j = wait_job(client, start(client, ds, "churn", "proc"), timeout=120)
    assert j["status"] == "done", j["error"]
    assert storage.load_pipeline("proc", 1).predict(messy_df().drop(columns="churn").head(3)).shape == (3,)



def test_value_error_in_process_keeps_message(client, procs, monkeypatch):
    ds = upload(client, messy_df(), sep=";", decimal=",")
    monkeypatch.setattr(worker, "TEST_HOOK", ("json:loads", "{"))   # JSONDecodeError, une ValueError
    j = wait_job(client, start(client, ds, "churn", "proc"), timeout=120)
    assert j["status"] == "error" and "Erreur interne" not in j["error"] and "line 1" in j["error"]


def test_cancel_stops_long_search_immediately(client, procs):
    ds = upload(client, big_df(), name="gros.csv")
    job_id = start(client, ds, "y", "long", params={"n_estimators": "1000"},
                   search={"n_iter": 50, "cv": 5})
    t0 = time.time()
    while client.get(f"/jobs/{job_id}").json()["status"] != "running":
        assert time.time() - t0 < 60
        time.sleep(0.1)
    time.sleep(3)                                     # en pleine recherche
    t0 = time.time()
    assert client.post(f"/jobs/{job_id}/cancel").status_code == 200
    j = wait_job(client, job_id, timeout=30)
    assert j["status"] == "cancelled" and time.time() - t0 < 10
    assert not (storage.MODELS / "long").exists()
    # le processus tué est remplacé : un nouveau job aboutit
    ds2 = upload(client, messy_df(), name="petit.csv", sep=";", decimal=",")
    j = wait_job(client, start(client, ds2, "churn", "apres"), timeout=120)
    assert j["status"] == "done", j["error"]


def test_optuna_progress_reaches_job_then_cancel_stops_it(client, procs):
    """Les essais Optuna remontent du processus de calcul jusqu'au job (GET /jobs/{id}), et l'annulation
    coupe la recherche en cours."""
    ds = upload(client, big_df(), name="gros.csv")
    job_id = start(client, ds, "y", "optuna", search={"method": "optuna", "n_iter": 200, "cv": 5})
    t0 = time.time()
    seen = []
    while len({p["trial"] for p in seen}) < 3:        # plusieurs essais terminés, vus pendant le calcul
        assert time.time() - t0 < 120
        j = client.get(f"/jobs/{job_id}").json()
        assert j["status"] in ("queued", "running"), j.get("error")
        if j.get("progress"):
            seen.append(j["progress"])
        time.sleep(0.2)
    p = seen[-1]
    assert p["phase"] == "search" and p["method"] == "optuna" and p["n_trials"] == 200
    assert p["scoring"] == "f1_weighted" and p["best"] >= p["baseline"] and p["gain"] >= 0
    assert set(p["best_params"]) <= {"n_estimators", "max_depth", "min_samples_split", "min_samples_leaf"}
    assert client.post(f"/jobs/{job_id}/cancel").status_code == 200
    t0 = time.time()
    j = wait_job(client, job_id, timeout=30)
    assert j["status"] == "cancelled" and time.time() - t0 < 10
    assert not (storage.MODELS / "optuna").exists()


def test_crash_of_process_gives_clear_error(client, procs, monkeypatch):
    ds = upload(client, messy_df(), sep=";", decimal=",")
    monkeypatch.setattr(worker, "TEST_HOOK", ("os:_exit", 3))     # le processus meurt sans répondre
    j = wait_job(client, start(client, ds, "churn", "plante"), timeout=120)
    assert j["status"] == "error" and j["error"] == jobs.CRASHED
    assert not (storage.MODELS / "plante").exists()
    monkeypatch.setattr(worker, "TEST_HOOK", None)
    j = wait_job(client, start(client, ds, "churn", "repart"), timeout=120)
    assert j["status"] == "done", j["error"]


def test_unexpected_error_in_process(client, procs, monkeypatch):
    ds = upload(client, messy_df(), sep=";", decimal=",")
    monkeypatch.setattr(worker, "TEST_HOOK", ("math:sqrt", "pas un nombre"))   # TypeError dans le processus
    j = wait_job(client, start(client, ds, "churn", "bug"), timeout=120)
    assert j["status"] == "error" and j["error"].startswith("Erreur interne (RuntimeError)")
    assert "TypeError" in j["error"]


def test_cross_validation_cancel_in_process(client, procs):
    ds = upload(client, big_df(), name="gros.csv")
    j = wait_job(client, start(client, ds, "y", "base", params={"n_estimators": "20"}), timeout=120)
    assert j["status"] == "done", j["error"]
    j = wait_job(client, start(client, ds, "y", "base", params={"n_estimators": "600"}), timeout=180)
    r = client.post("/compare/cv", json={"models": ["base/1", "base/2"], "cv": 10})
    job_id = r.json()["job_id"]
    while client.get(f"/jobs/{job_id}").json()["status"] != "running":
        time.sleep(0.1)
    time.sleep(2)
    t0 = time.time()
    assert client.post(f"/jobs/{job_id}/cancel").status_code == 200
    assert wait_job(client, job_id, timeout=30)["status"] == "cancelled" and time.time() - t0 < 10
