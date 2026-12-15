"""Optimisation des hyperparamètres avec Optuna (recherche bayésienne)."""
import pytest

import registry


def test_optuna_spaces_cover_search_algorithms_within_form_bounds():
    assert set(registry.OPTUNA_SPACES) == set(registry.SEARCH_SPACES)
    for algo, space in registry.OPTUNA_SPACES.items():
        spec = registry.ALGORITHMS[algo]["params"]
        for name, dist in space.items():
            assert name in spec, (algo, name)
            if dist["type"] == "choice":
                assert set(dist["options"]) <= set(spec[name]["options"]), (algo, name)
                continue
            assert dist["type"] == spec[name]["type"], (algo, name)
            assert spec[name]["min"] <= dist["low"] < dist["high"] <= spec[name]["max"], (algo, name)
            assert not dist["log"] or dist["low"] > 0, (algo, name)
            assert not dist.get("nullable") or spec[name].get("nullable"), (algo, name)


def test_algorithms_endpoint_exposes_optuna_space(client):
    algos = {a["id"]: a for a in client.get("/algorithms", params={"task": "regression"}).json()}
    assert algos["random_forest"]["optuna_space"]["n_estimators"] == {
        "type": "int", "low": 50, "high": 500, "log": True, "nullable": False}
    assert algos["ridge"]["optuna_space"]["alpha"]["log"] is True


# ---------- recherche dans l'entraînement ----------
import numpy as np
import pandas as pd

from conftest import wait_job
from test_api import imbalanced_df, post_train, run_train, upload


def regression_df(n=400, seed=0):
    rng = np.random.default_rng(seed)
    x1, x2 = rng.normal(size=n), rng.normal(size=n)
    return pd.DataFrame({"x1": x1, "x2": x2, "y": np.sin(2 * x1) * 3 + x2 ** 2 + rng.normal(0, .3, n)})


def train_regression(client, ds, **kw):
    body = {"dataset_id": ds, "target": "y", "algorithm": "decision_tree", "task": "regression",
            "model_name": "reg", "params": {"max_depth": 1}, **kw}
    r = client.post("/train", json=body)
    assert r.status_code == 202, r.text
    job = wait_job(client, r.json()["job_id"])
    assert job["status"] == "done", job["error"]
    return client.get(f"/models/reg/{job['result']['version']}").json(), job


def test_optuna_search_reports_trials_and_r2_gain(client):
    ds = upload(client, regression_df(), name="reg.csv")
    card, _ = train_regression(client, ds, search={"method": "optuna", "n_iter": 15, "cv": 3})
    s = card["search"]
    assert s["method"] == "optuna" and s["n_trials"] == 15 and s["n_complete"] == 15 and s["scoring"] == "r2"
    assert s["n_fits"] == 16 * 3                           # le score de départ compte aussi
    assert s["baseline_params"] == {"max_depth": 1}         # paramètres du formulaire, évalués d'abord
    assert s["gain"] > 0.1 and not s["kept_baseline"]      # un arbre d'une seule coupe est vite battu
    assert s["cv_mean"] == pytest.approx(s["baseline_cv_mean"] + s["gain"])
    assert len(s["history"]) == 15 and s["history"] == sorted(s["history"]) and s["history"][-1] == s["cv_mean"]
    assert s["top"][0]["params"] == s["best_params"] and len(s["top"]) == 5
    assert set(s["best_params"]) <= {"max_depth", "min_samples_split", "min_samples_leaf"}
    for k, v in s["best_params"].items():                   # le modèle final utilise les paramètres retenus
        assert card["params"][k] == v
    assert card["metrics"]["r2"] > 0.5


def test_optuna_search_is_reproducible(client):
    ds = upload(client, regression_df(seed=2), name="reg.csv")
    a, _ = train_regression(client, ds, search={"method": "optuna", "n_iter": 10, "cv": 3})
    b, _ = train_regression(client, ds, search={"method": "optuna", "n_iter": 10, "cv": 3})
    assert a["search"]["best_params"] == b["search"]["best_params"] and a["metrics"] == b["metrics"]


def test_optuna_keeps_form_params_when_no_trial_beats_them(client, monkeypatch):
    import trainer
    real = trainer._suggest
    # chaque essai propose une seule coupe : il ne peut pas battre une profondeur de 8
    monkeypatch.setattr(trainer, "_suggest", lambda t, n, d: 1 if n == "max_depth" else real(t, n, d))
    ds = upload(client, regression_df(seed=3), name="reg.csv")
    card, _ = train_regression(client, ds, params={"max_depth": 8},
                               search={"method": "optuna", "n_iter": 10, "cv": 3})
    s = card["search"]
    assert s["kept_baseline"] and s["gain"] == 0 and s["best_params"] == {"max_depth": 8}
    assert card["params"]["max_depth"] == 8 and s["cv_mean"] == s["baseline_cv_mean"]


def test_optuna_classification_with_balance_and_wrapped_svm(client):
    ds = upload(client, imbalanced_df(500, seed=3), name="imb.csv")
    card = run_train(client, ds, algorithm="svm", balance_classes=True,
                     search={"method": "optuna", "n_iter": 10, "cv": 3})
    s = card["search"]
    assert s["scoring"] == "balanced_accuracy" and set(s["best_params"]) <= {"C", "kernel"}
    assert s["gain"] >= 0 and card["params"]["class_weight"] == "balanced"
    if not s["kept_baseline"]:
        assert card["params"]["C"] == pytest.approx(s["best_params"]["C"])


def test_optuna_error_metric_shown_positive_and_gain_is_improvement(client):
    ds = upload(client, regression_df(seed=4), name="reg.csv")
    card, _ = train_regression(client, ds, search={"method": "optuna", "n_iter": 10, "cv": 3,
                                                   "scoring": "neg_root_mean_squared_error"})
    s = card["search"]
    assert s["cv_mean"] > 0 and s["baseline_cv_mean"] > 0
    assert s["gain"] >= 0 and s["cv_mean"] == pytest.approx(s["baseline_cv_mean"] - s["gain"])


def test_optuna_after_automatic_algorithm_choice(client):
    ds = upload(client, imbalanced_df(400, seed=9), name="imb.csv")
    card = run_train(client, ds, algorithm="auto", auto={"cv": 3, "algorithms": ["knn", "decision_tree"]},
                     search={"method": "optuna", "n_iter": 10, "cv": 3})
    assert card["algorithm"] in ("knn", "decision_tree") and card["search"]["method"] == "optuna"


@pytest.mark.parametrize("search,msg", [
    ({"method": "optuna", "n_iter": 5, "cv": 3}, "entre 10 et 200"),
    ({"method": "optuna", "n_iter": 500, "cv": 3}, "entre 10 et 200"),
    ({"method": "grille", "n_iter": 20, "cv": 3}, "inconnue"),
    ({"method": "random", "n_iter": 100, "cv": 3}, "entre 5 et 50"),
])
def test_bad_optuna_search_rejected_immediately(client, search, msg):
    ds = upload(client, imbalanced_df(), name="imb.csv")
    r = post_train(client, ds, search=search)
    assert r.status_code == 400 and msg in r.json()["detail"]


def test_report_shows_optuna_trials_and_gain(client):
    ds = upload(client, regression_df(seed=5), name="reg.csv")
    card, job = train_regression(client, ds, search={"method": "optuna", "n_iter": 10, "cv": 3})
    html = client.get(f"/models/reg/{job['result']['version']}/report").text
    assert "Optimisation des paramètres (Optuna)" in html and "10 essais" in html and "gain" in html


def test_job_keeps_last_optuna_progress(client):
    ds = upload(client, regression_df(seed=6), name="reg.csv")
    card, job = train_regression(client, ds, search={"method": "optuna", "n_iter": 10, "cv": 3})
    p = job["progress"]
    assert p["phase"] == "final" and p["trial"] == p["n_trials"] == 10 and p["scoring"] == "r2"
    assert p["best"] == pytest.approx(card["search"]["cv_mean"]) and p["best_params"] == card["search"]["best_params"]
    assert p["gain"] == pytest.approx(card["search"]["gain"])


def test_progress_updates_are_spaced_and_stop_after_cancel(monkeypatch):
    import jobs
    writes = []
    monkeypatch.setattr(jobs, "_change", lambda job_id, change: writes.append(
        change({"status": "running", "cancel_requested": job_id == "annule"})))
    ctl = jobs.Control("j")
    for i in range(5):
        ctl.progress({"phase": "search", "trial": i})
    ctl.progress({"phase": "final", "trial": 5})
    assert [w["progress"]["trial"] for w in writes] == [0, 5]    # même étape : espacées ; nouvelle étape : écrite
    writes.clear()
    jobs.Control("annule").progress({"phase": "search", "trial": 1})
    assert writes == [None]


def test_optuna_studies_kept_for_dashboard_only_when_asked(client, monkeypatch, tmp_path):
    import optuna
    import storage
    import trainer

    monkeypatch.setattr(storage, "ROOT", tmp_path)            # optuna.db dans le dossier du test

    ds = upload(client, regression_df(), name="reg.csv")
    assert trainer.optuna_storage_url() is None             # par défaut : études en mémoire, rien d'écrit
    train_regression(client, ds, search={"method": "optuna", "n_iter": 10, "cv": 3})
    assert not (storage.ROOT / "optuna.db").exists()

    monkeypatch.setenv("MLHUB_OPTUNA_STORE", "1")
    monkeypatch.setattr(trainer, "_optuna_storages", {})
    url = trainer.optuna_storage_url()
    assert url.endswith("/optuna.db")                          # SQLite : fichier à part, pas mlhub.db
    card, _ = train_regression(client, ds, search={"method": "optuna", "n_iter": 10, "cv": 3})
    studies = optuna.get_all_study_summaries(url, include_best_trial=False)
    assert len(studies) == 1 and studies[0].study_name.startswith("decision_tree regression ")
    assert studies[0].n_trials == 10 and studies[0].user_attrs["scoring"] == "r2"
    assert card["search"]["n_complete"] == 10                  # même recherche qu'en mémoire
    for s in trainer._optuna_storages.values():
        s.engine.dispose()                                     # Windows : libère optuna.db avant le nettoyage


def test_optuna_tables_created_at_startup_for_dashboard(client, monkeypatch, tmp_path):
    import sqlalchemy as sa
    import storage
    import trainer

    monkeypatch.setattr(storage, "ROOT", tmp_path)

    monkeypatch.setattr(trainer, "_optuna_storages", {})
    trainer.init_optuna_storage()                              # réglage absent : rien n'est créé
    assert trainer._optuna_storages == {}
    monkeypatch.setenv("MLHUB_OPTUNA_STORE", "1")
    trainer.init_optuna_storage()   # optuna-dashboard ne crée pas les tables : sans elles, il s'arrête
    engine = sa.create_engine(trainer.optuna_storage_url())
    try:
        assert {"version_info", "studies", "trials"} <= set(sa.inspect(engine).get_table_names())
    finally:
        engine.dispose()
        for s in trainer._optuna_storages.values():
            s.engine.dispose()
