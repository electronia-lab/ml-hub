"""Modèles ensemblistes : création à partir de versions ou d'algorithmes, prédiction, export, réentraînement."""
import io
import zipfile

import numpy as np
import pandas as pd

from conftest import wait_job
from test_api import messy_df, train_ok, upload


def card_of(client, result):
    return client.get(f"/models/{result['name']}/{result['version']}").json()


def create(client, body, ok=True):
    r = client.post("/ensembles", json=body)
    if not ok:
        return r
    assert r.status_code == 202, r.text
    job = wait_job(client, r.json()["job_id"], timeout=120)
    assert job["status"] == "done", job["error"]
    return job["result"]


def test_ensemble_from_versions_and_algorithm(client):
    ds = upload(client)
    rf = train_ok(client, ds, name="rf", params={"n_estimators": 30})
    lr = train_ok(client, ds, name="lr", algo="logistic_regression")
    res = create(client, {"model_name": "ens", "reference": {"name": "rf", "version": rf["version"]},
                          "members": [{"name": "rf", "version": rf["version"]},
                                      {"name": "lr", "version": lr["version"]},
                                      {"algorithm": "decision_tree", "params": {"max_depth": 4}}]})
    assert res["algorithm"] == "ensemble"
    card = card_of(client, res)
    ref = card_of(client, rf)
    # mêmes lignes d'entraînement et de test que la référence
    assert (card["n_train"], card["n_test"], card["dataset"]) == (ref["n_train"], ref["n_test"], ds)
    assert [m["algorithm"] for m in card["params"]["members"]] == ["random_forest", "logistic_regression",
                                                                   "decision_tree"]
    assert card["params"]["members"][0]["params"]["n_estimators"] == 30
    ens = card["ensemble"]
    assert ens["voting"] == "soft" and len(ens["members"]) == 3
    assert all(0 <= m["accuracy"] <= 1 and "f1" in m for m in ens["members"])
    assert card["metrics"]["roc_auc"] > 0.5 and card["plots"]["roc"]
    assert card["feature_importance"]["items"]

    # prédiction avec probabilités, explication, export
    row = {"age": 70, "income": 30000, "city": "Lyon", "flag": True}
    p = client.post(f"/predict/ens/{res['version']}", json={"rows": [row]}).json()
    assert p["predictions"][0] in ("oui", "non") and abs(sum(p["probabilities"][0].values()) - 1) < 1e-6
    assert client.post(f"/explain/ens/{res['version']}", json={"row": row}).status_code == 200
    z = client.get(f"/models/ens/{res['version']}/export")
    assert z.status_code == 200 and "model.joblib" in zipfile.ZipFile(io.BytesIO(z.content)).namelist()
    assert client.get(f"/models/ens/{res['version']}/report").status_code == 200

    # réentraînement : même composition, nouvelle version
    r = client.post(f"/models/ens/{res['version']}/retrain", json={"dataset_id": ds})
    job = wait_job(client, r.json()["job_id"], timeout=120)
    assert job["status"] == "done", job["error"]
    again = card_of(client, job["result"])
    assert again["params"]["members"] == card["params"]["members"]

    # comparaison en validation croisée avec un modèle simple
    r = client.post("/compare/cv", json={"models": [f"ens/{res['version']}", f"rf/{rf['version']}"], "cv": 3})
    assert r.status_code == 202, r.text
    job = wait_job(client, r.json()["job_id"], timeout=120)
    assert job["status"] == "done", job["error"]


def test_ensemble_regression_average(client):
    rng = np.random.default_rng(1)
    n = 300
    x1, x2 = rng.normal(size=n), rng.normal(size=n)
    df = pd.DataFrame({"x1": x1, "x2": x2, "zone": rng.choice(["a", "b"], n),
                       "prix": 3 * x1 - 2 * x2 + rng.normal(0, 0.3, n)})
    ds = upload(client, df, name="prix.csv")
    res = create(client, {"model_name": "ensr", "reference": None, "members": []}, ok=False)
    assert res.status_code == 422
    lin = train_ok(client, ds, target="prix", algo="ridge", task="regression", name="lin")
    res = create(client, {"model_name": "ensr", "reference": {"name": "lin", "version": lin["version"]},
                          "members": [{"name": "lin", "version": lin["version"]}, {"algorithm": "random_forest"}]})
    card = card_of(client, res)
    assert card["ensemble"]["voting"] == "average" and "r2" in card["ensemble"]["members"][0]
    assert card["metrics"]["r2"] > 0.8 and card["plots"]["scatter"]
    p = client.post(f"/predict/ensr/{res['version']}", json={"rows": [{"x1": 1, "x2": 0, "zone": "a"}]}).json()
    assert isinstance(p["predictions"][0], float)


def test_ensemble_refused_before_job(client):
    ds = upload(client)
    rf = train_ok(client, ds, name="rf")
    ref = {"name": "rf", "version": rf["version"]}
    ds2 = upload(client, messy_df(seed=3), name="autre.csv")
    other = train_ok(client, ds2, name="autre")
    split = train_ok(client, ds, name="split", algo="decision_tree")
    cases = [
        ([{"name": "rf", "version": rf["version"]}], "de 2 à 8"),
        ([{"algorithm": "random_forest"}, {"algorithm": "random_forest"}], "deux fois"),
        ([{"algorithm": "random_forest"}, {"algorithm": "ridge"}], "indisponible"),
        ([{"algorithm": "random_forest"}, {"name": "autre", "version": other["version"]}], "même dataset"),
        ([{"algorithm": "random_forest"}, {"name": "rf"}], "version"),
        ([{"algorithm": "random_forest"}, {}], "algorithme"),
        ([{"algorithm": "random_forest"}, {"algorithm": "decision_tree", "params": {"max_depth": "abc"}}], ""),
    ]
    for members, msg in cases:
        r = create(client, {"model_name": "e", "reference": ref, "members": members}, ok=False)
        assert r.status_code == 400, (members, r.text)
        assert msg in r.json()["detail"], r.json()["detail"]
    r = create(client, {"model_name": "e", "reference": {"name": "nope", "version": 1},
                        "members": [{"algorithm": "random_forest"}, {"algorithm": "svm"}]}, ok=False)
    assert r.status_code == 404
    # un ensemble dans un ensemble
    e1 = create(client, {"model_name": "e1", "reference": ref,
                         "members": [{"algorithm": "random_forest"}, {"name": "split", "version": split["version"]}]})
    r = create(client, {"model_name": "e2", "reference": ref,
                        "members": [{"algorithm": "random_forest"}, {"name": "e1", "version": e1["version"]}]}, ok=False)
    assert r.status_code == 400 and "déjà un ensemble" in r.json()["detail"]
    # recherche de paramètres refusée par /train aussi
    r = client.post("/train", json={"dataset_id": ds, "target": "churn", "algorithm": "ensemble",
                                    "task": "classification", "model_name": "x",
                                    "params": {"members": [{"algorithm": "random_forest"}, {"algorithm": "svm"}]},
                                    "search": {"n_iter": 5, "cv": 3}})
    assert r.status_code == 400 and "recherche" in r.json()["detail"]
