"""Tests sur des données volontairement « sales », proches de cas réels."""
import io

import numpy as np
import pandas as pd
import pytest

from conftest import train, wait_job


def messy_df(n=400, seed=0):
    rng = np.random.default_rng(seed)
    age = rng.integers(18, 80, n).astype(float)
    income = rng.normal(35000, 12000, n)
    city = rng.choice(["Paris", "Lyon", "Lille", "Nice", "Brest"], n).astype(object)
    flag = rng.choice([True, False], n)
    churn = (age + rng.normal(0, 8, n) > 60) | (flag & (rng.random(n) > 0.8))
    df = pd.DataFrame({
        "client_id": [f"C{i:05d}" for i in range(n)],      # identifiant : doit être ignoré
        "age": age, "income": income, "city": city, "flag": flag,
        "constante": 1,                                      # constante : doit être ignorée
        "nom": [f"Nom Prénom {i}" for i in range(n)],        # texte libre : doit être ignoré
        "churn": np.where(churn, "oui", "non"),
    })
    df.loc[rng.choice(n, 40, replace=False), "age"] = np.nan
    df.loc[rng.choice(n, 30, replace=False), "city"] = np.nan
    df.loc[rng.choice(n, 5, replace=False), "churn"] = np.nan   # cible manquante
    return df


def upload(client, df=None, name="clients.csv", encoding="utf-8", sep=",", decimal="."):
    df = messy_df() if df is None else df
    data = df.to_csv(index=False, sep=sep, decimal=decimal).encode(encoding)
    r = client.post("/datasets", files={"file": (name, data)})
    assert r.status_code == 200, r.text
    return r.json()["id"]


def train_ok(client, ds, target="churn", **kw):
    r = train(client, ds, target, **kw)
    assert r.status_code == 202, r.text
    job = wait_job(client, r.json()["job_id"])
    assert job["status"] == "done", job["error"]
    return job["result"]


def test_train_messy_dataset_in_background(client):
    ds = upload(client)
    res = train_ok(client, ds, name="Mon Modèle")
    card = client.get(f"/models/{res['name']}/{res['version']}").json()
    assert {f["name"] for f in card["features"]} == {"age", "income", "city", "flag"}
    reasons = {i["name"]: i["reason"] for i in card["ignored_columns"]}
    assert set(reasons) == {"client_id", "constante", "nom"}
    assert card["n_train"] + card["n_test"] == 395   # 5 cibles manquantes écartées
    assert card["metrics"]["accuracy"] > card["metrics"]["majority_baseline"] - 0.05


def test_versions_increment(client):
    ds = upload(client)
    assert train_ok(client, ds, name="x")["version"] == 1
    assert train_ok(client, ds, name="x")["version"] == 2


def test_concurrent_jobs_get_distinct_versions(client):
    ds = upload(client)
    ids = [train(client, ds, "churn", name="same").json()["job_id"] for _ in range(4)]
    versions = sorted(wait_job(client, i)["result"]["version"] for i in ids)
    assert versions == [1, 2, 3, 4]


def test_french_csv_latin1_semicolon_decimal_comma(client):
    df = messy_df()
    df["ville"] = df.pop("city").fillna("Saint-Étienne")
    ds = upload(client, df, encoding="cp1252", sep=";", decimal=",")
    info = client.get(f"/datasets/{ds}", params={"target": "churn"}).json()
    kinds = {c["name"]: c["kind"] for c in info["columns"]}
    assert kinds["income"] == "numeric" and kinds["age"] == "numeric"
    train_ok(client, ds)


def test_bool_column_consistent_between_train_and_predict(client):
    """Régression : 'True' (formulaire) doit être reconnu comme le booléen True du CSV."""
    rng = np.random.default_rng(1)
    flag = rng.choice([True, False], 300)
    df = pd.DataFrame({"flag": flag, "bruit": rng.normal(size=300),
                       "y": np.where(flag, "A", "B")})
    ds = upload(client, df, name="b.csv")
    res = train_ok(client, ds, target="y", name="b")
    for val, expected in (("True", "A"), ("False", "B")):
        r = client.post(f"/predict/b/{res['version']}", json={"rows": [{"flag": val, "bruit": "0"}]})
        assert r.status_code == 200, r.text
        assert r.json()["predictions"] == [expected]
        assert not any("inconnue" in w for w in r.json()["warnings"])


def test_regression_with_missing_values(client):
    rng = np.random.default_rng(2)
    x = rng.normal(size=300)
    df = pd.DataFrame({"x": x, "cat": rng.choice(["a", "b"], 300), "y": 3 * x + rng.normal(0, .1, 300)})
    df.loc[:20, "x"] = np.nan
    ds = upload(client, df, name="r.csv")
    res = train_ok(client, ds, target="y", algo="ridge", task="regression", name="r")
    card = client.get(f"/models/r/{res['version']}").json()
    assert card["metrics"]["r2"] > 0.5


# ---------- erreurs d'entraînement : refusées tout de suite, message clair ----------
@pytest.mark.parametrize("kwargs,msg", [
    ({"target": "absente"}, "absente"),
    ({"target": "age", "task": "classification"}, "Régression"),       # trop de valeurs distinctes
    ({"target": "churn", "task": "regression"}, "pas numérique"),
    ({"target": "constante"}, "une seule valeur"),
    ({"target": "churn", "algo": "ridge"}, "indisponible"),
])
def test_train_rejected_immediately(client, kwargs, msg):
    ds = upload(client)
    kwargs.setdefault("target", "churn")
    r = train(client, ds, **kwargs)
    assert r.status_code == 400
    assert msg in r.json()["detail"]


def test_train_unknown_dataset(client):
    assert train(client, "nope", "y").status_code == 404


def test_tiny_dataset_rejected(client):
    ds = upload(client, pd.DataFrame({"a": range(5), "y": list("ababa")}), name="t.csv")
    assert train(client, ds, "y").status_code == 400


def test_invalid_param_rejected(client):
    ds = upload(client)
    r = train(client, ds, "churn", algo="knn", params={"weights": "bizarre"})
    assert r.status_code == 400


def test_garbage_upload_rejected(client):
    r = client.post("/datasets", files={"file": ("x.csv", b"")})
    assert r.status_code == 400


def test_unknown_job(client):
    assert client.get("/jobs/zzz").status_code == 404


# ---------- validation des prédictions ----------
@pytest.fixture()
def model(client):
    ds = upload(client)
    res = train_ok(client, ds, name="m")
    return client, f"/predict/m/{res['version']}"


def test_predict_ok_with_proba(model):
    client, url = model
    r = client.post(url, json={"rows": [{"age": 30, "income": 30000, "city": "Paris", "flag": "True"}]})
    assert r.status_code == 200
    body = r.json()
    assert abs(sum(body["probabilities"][0].values()) - 1) < 1e-6 and body["warnings"] == []


def test_predict_missing_columns(model):
    client, url = model
    r = client.post(url, json={"rows": [{"age": 30}]})
    assert r.status_code == 400 and "Colonnes manquantes" in r.json()["detail"]
    assert "income" in r.json()["detail"]


def test_predict_not_a_number(model):
    client, url = model
    r = client.post(url, json={"rows": [{"age": "abc", "income": 1, "city": "Paris", "flag": "True"}]})
    assert r.status_code == 400 and "pas un nombre" in r.json()["detail"]


def test_predict_decimal_comma_accepted(model):
    client, url = model
    r = client.post(url, json={"rows": [{"age": "30,5", "income": "30000,5", "city": "Paris", "flag": "True"}]})
    assert r.status_code == 200


def test_predict_warnings(model):
    client, url = model
    r = client.post(url, json={"rows": [{"age": 500, "income": "", "city": "Tokyo", "flag": "True"}]})
    assert r.status_code == 200
    text = " ".join(r.json()["warnings"])
    assert "hors de la plage" in text and "valeur vide" in text and "Tokyo" in text


def test_predict_all_empty_row(model):
    client, url = model
    r = client.post(url, json={"rows": [{"age": "", "income": "", "city": "", "flag": ""}]})
    assert r.status_code == 400 and "aucune valeur" in r.json()["detail"]


def test_predict_no_rows_and_unknown_model(model):
    client, url = model
    assert client.post(url, json={"rows": []}).status_code == 400
    assert client.post("/predict/zzz/1", json={"rows": [{}]}).status_code == 404


def test_predict_csv(model):
    client, url = model
    csv = "age;income;city;flag\n30;30000,5;Paris;True\n40;;Lyon;False\n".encode("cp1252")
    r = client.post(url.replace("/predict/", "/predict-csv/"), files={"file": ("p.csv", csv)})
    assert r.status_code == 200, r.text
    body = r.json()
    assert len(body["rows"]) == 2 and body["columns"][-1] == "prediction_churn"
    assert any("valeur vide" in w for w in body["warnings"])


def test_predict_csv_missing_column(model):
    client, url = model
    r = client.post(url.replace("/predict/", "/predict-csv/"), files={"file": ("p.csv", b"age,income\n1,2\n")})
    assert r.status_code == 400 and "Colonnes manquantes" in r.json()["detail"]


def test_date_column_used_even_if_repeated(client):
    """Avant la reprise, une colonne de dates était écartée ; elle est maintenant découpée en année/mois/jour."""
    rng = np.random.default_rng(3)
    n = 600
    df = pd.DataFrame({"jour": rng.choice(pd.date_range("2024-01-01", periods=30).strftime("%d/%m/%Y"), n),
                       "x": rng.normal(size=n), "y": rng.choice(["a", "b"], n)})
    res = train_ok(client, upload(client, df, name="d.csv"), target="y", name="d")
    card = client.get(f"/models/d/{res['version']}").json()
    feats = {f["name"]: f for f in card["features"]}
    assert set(feats) == {"jour", "x"} and card["ignored_columns"] == []
    assert feats["jour"]["type"] == "date" and feats["jour"]["dayfirst"] is True
    assert (feats["jour"]["min"], feats["jour"]["max"]) == ("2024-01-01", "2024-01-30")


def test_card_has_auc_and_training_time(client):
    res = train_ok(client, upload(client), name="auc")
    card = client.get(f"/models/auc/{res['version']}").json()
    assert 0.5 < card["metrics"]["roc_auc"] <= 1 and card["train_seconds"] >= 0


# ---------- suppression, renommage, exclusion de colonnes ----------
def test_delete_model_version_then_whole_model(client):
    ds = upload(client)
    train_ok(client, ds, name="del"); train_ok(client, ds, name="del")
    assert client.delete("/models/del/1").status_code == 204
    assert [(c["name"], c["version"]) for c in client.get("/models").json()] == [("del", 2)]
    assert client.get("/models/del/1").status_code == 404
    assert client.delete("/models/del/2").status_code == 204
    assert client.get("/models").json() == []
    assert client.delete("/models/del/2").status_code == 404


def test_new_version_after_delete_does_not_reuse_number(client):
    ds = upload(client)
    train_ok(client, ds, name="v"); train_ok(client, ds, name="v")
    client.delete("/models/v/1")
    assert train_ok(client, ds, name="v")["version"] == 3


def test_rename_model(client):
    ds = upload(client)
    train_ok(client, ds, name="ancien"); train_ok(client, ds, name="ancien")
    r = client.patch("/models/ancien", json={"new_name": "Nouveau Nom"})
    assert r.status_code == 200 and r.json()["name"] == "nouveau-nom"
    assert {c["name"] for c in client.get("/models").json()} == {"nouveau-nom"}
    assert client.get("/models/nouveau-nom/2").json()["name"] == "nouveau-nom"
    assert client.post("/predict/nouveau-nom/1", json={"rows": [{"age": 30, "income": 3e4, "city": "Paris", "flag": "True"}]}).status_code == 200


def test_rename_conflicts_and_unknown(client):
    ds = upload(client)
    train_ok(client, ds, name="a"); train_ok(client, ds, name="b")
    assert client.patch("/models/a", json={"new_name": "b"}).status_code == 400
    assert client.patch("/models/zzz", json={"new_name": "c"}).status_code == 404
    assert client.patch("/models/a", json={"new_name": ""}).status_code == 422


def test_delete_dataset(client):
    ds = upload(client)
    assert client.delete(f"/datasets/{ds}").status_code == 204
    assert client.get("/datasets").json() == []
    assert client.delete(f"/datasets/{ds}").status_code == 404


def test_deleted_dataset_keeps_trained_models(client):
    ds = upload(client)
    res = train_ok(client, ds, name="keep")
    client.delete(f"/datasets/{ds}")
    assert client.get(f"/models/keep/{res['version']}").status_code == 200


def test_manual_exclusion(client):
    ds = upload(client)
    r = client.post("/train", json={"dataset_id": ds, "target": "churn", "algorithm": "random_forest",
                                    "task": "classification", "model_name": "ex", "params": {},
                                    "exclude_columns": ["income", "city"]})
    assert r.status_code == 202
    job = wait_job(client, r.json()["job_id"]); assert job["status"] == "done", job["error"]
    card = client.get(f"/models/ex/{job['result']['version']}").json()
    assert {f["name"] for f in card["features"]} == {"age", "flag"}
    manual = {i["name"] for i in card["ignored_columns"] if i["reason"] == "exclue manuellement"}
    assert manual == {"income", "city"}
    # le formulaire de prédiction n'exige plus les colonnes exclues
    assert client.post("/predict/ex/1", json={"rows": [{"age": 30, "flag": "True"}]}).status_code == 200


@pytest.mark.parametrize("exclude,msg", [
    (["churn"], "cible ne peut pas"),
    (["inconnue"], "introuvables"),
    (["client_id", "age", "income", "city", "flag", "constante", "nom"], "aucune"),
])
def test_bad_exclusions_rejected(client, exclude, msg):
    ds = upload(client)
    r = client.post("/train", json={"dataset_id": ds, "target": "churn", "algorithm": "knn",
                                    "task": "classification", "model_name": "x", "params": {},
                                    "exclude_columns": exclude})
    assert r.status_code == 400 and msg in r.json()["detail"]


def test_dataset_info_flags_auto_ignored_columns(client):
    ds = upload(client)
    info = client.get(f"/datasets/{ds}", params={"target": "churn"}).json()
    flagged = {c["name"] for c in info["columns"] if c["auto_ignore"]}
    assert flagged == {"client_id", "constante", "nom"}


# ---------- pondération des classes et recherche d'hyperparamètres ----------
def imbalanced_df(n=1500, rate=0.05, seed=5):
    rng = np.random.default_rng(seed)
    x1, x2 = rng.normal(size=n), rng.normal(size=n)
    rare = (x1 + 0.5 * rng.normal(size=n) > 1.9) | (rng.random(n) < 0.01)
    return pd.DataFrame({"x1": x1, "x2": x2, "cat": rng.choice(["a", "b", "c"], n),
                         "fraude": np.where(rare, "oui", "non")})


def post_train(client, ds, **kw):
    body = {"dataset_id": ds, "target": "fraude", "algorithm": "random_forest", "task": "classification",
            "model_name": "imb", "params": {}, **kw}
    return client.post("/train", json=body)


def run_train(client, ds, **kw):
    r = post_train(client, ds, **kw)
    assert r.status_code == 202, r.text
    job = wait_job(client, r.json()["job_id"])
    assert job["status"] == "done", job["error"]
    return client.get(f"/models/{job['result']['name']}/{job['result']['version']}").json()


def test_balanced_classes_improve_rare_class_recall(client):
    ds = upload(client, imbalanced_df(), name="imb.csv")
    plain = run_train(client, ds, algorithm="decision_tree", params={"max_depth": 3})
    bal = run_train(client, ds, algorithm="decision_tree", params={"max_depth": 3}, balance_classes=True)
    rare = lambda c: next(p for p in c["metrics"]["per_class"] if p["label"] == "oui")
    assert bal["balance_classes"] is True and plain["balance_classes"] is False
    assert rare(bal)["recall"] > rare(plain)["recall"]
    assert rare(bal)["support"] == rare(plain)["support"] > 0


@pytest.mark.parametrize("algo", ["random_forest", "decision_tree", "logistic_regression", "svm", "gradient_boosting"])
def test_balance_supported_by_every_declared_algorithm(client, algo):
    ds = upload(client, imbalanced_df(500), name="imb.csv")
    assert run_train(client, ds, algorithm=algo, balance_classes=True)["balance_classes"] is True


def test_balance_rejected_for_knn_and_regression(client):
    ds = upload(client, imbalanced_df(), name="imb.csv")
    r = post_train(client, ds, algorithm="knn", balance_classes=True)
    assert r.status_code == 400 and "pondération" in r.json()["detail"]
    ds2 = upload(client, pd.DataFrame({"x": np.arange(50.0), "y": np.arange(50.0) * 2}), name="reg.csv")
    r = client.post("/train", json={"dataset_id": ds2, "target": "y", "algorithm": "ridge", "task": "regression",
                                    "model_name": "r", "params": {}, "balance_classes": True})
    assert r.status_code == 400


def test_card_has_per_class_and_balanced_accuracy(client):
    card = run_train(client, upload(client, imbalanced_df(), name="imb.csv"))
    m = card["metrics"]
    assert {p["label"] for p in m["per_class"]} == {"oui", "non"}
    assert sum(p["support"] for p in m["per_class"]) == card["n_test"]
    assert 0 <= m["balanced_accuracy"] <= 1


def test_hyperparameter_search_runs_and_reports_cv(client):
    ds = upload(client, imbalanced_df(600, seed=7), name="imb.csv")
    card = run_train(client, ds, algorithm="knn", search={"n_iter": 5, "cv": 3})
    s = card["search"]
    assert s["n_iter"] == 5 and s["cv"] == 3 and s["n_fits"] == 15
    assert s["scoring"] == "f1_weighted" and len(s["top"]) == 5
    assert s["top"][0]["mean"] >= s["top"][-1]["mean"]
    assert card["params"]["n_neighbors"] == s["best_params"]["n_neighbors"]   # la fiche garde les paramètres retenus
    assert client.post("/predict/imb/1", json={"rows": [{"x1": 0, "x2": 0, "cat": "a"}]}).status_code == 200


def test_search_regression_scoring_error_is_positive(client):
    rng = np.random.default_rng(1)
    x = rng.normal(size=300)
    ds = upload(client, pd.DataFrame({"x": x, "y": 3 * x + rng.normal(0, .5, 300)}), name="r.csv")
    r = client.post("/train", json={"dataset_id": ds, "target": "y", "algorithm": "ridge", "task": "regression",
                                    "model_name": "r", "params": {},
                                    "search": {"n_iter": 5, "cv": 3, "scoring": "neg_root_mean_squared_error"}})
    job = wait_job(client, r.json()["job_id"]); assert job["status"] == "done", job["error"]
    s = client.get("/models/r/1").json()["search"]
    assert s["scoring"] == "neg_root_mean_squared_error" and s["cv_mean"] > 0


def test_search_size_capped_to_grid(client):
    ds = upload(client, imbalanced_df(400), name="imb.csv")
    card = run_train(client, ds, algorithm="logistic_regression", search={"n_iter": 30, "cv": 3})
    assert card["search"]["n_iter"] == 5     # la grille ne contient que 5 combinaisons


@pytest.mark.parametrize("search,msg", [
    ({"n_iter": 2, "cv": 3}, "essais"),
    ({"n_iter": 10, "cv": 1}, "validation croisée"),
    ({"n_iter": 10, "cv": 3, "scoring": "r2"}, "invalide"),
])
def test_bad_search_rejected_immediately(client, search, msg):
    ds = upload(client, imbalanced_df(), name="imb.csv")
    r = post_train(client, ds, search=search)
    assert r.status_code == 400 and msg in r.json()["detail"]


def test_algorithms_endpoint_exposes_balance_and_search_space(client):
    algos = {a["id"]: a for a in client.get("/algorithms", params={"task": "classification"}).json()}
    assert algos["random_forest"]["balance"] is True and algos["knn"]["balance"] is False
    assert "n_neighbors" in algos["knn"]["search_space"]


# ---------- corrections de la reprise : SVM calibré, noms accentués, cible identifiant ----------
def test_svm_probabilities_without_deprecated_parameter(client):
    from sklearn.calibration import CalibratedClassifierCV
    import storage
    ds = upload(client, imbalanced_df(400), name="imb.csv")
    card = run_train(client, ds, algorithm="svm", balance_classes=True)
    assert "probability" not in card["params"] and card["params"]["class_weight"] == "balanced"
    assert 0.5 < card["metrics"]["roc_auc"] <= 1
    model = storage.load_pipeline("imb", 1).named_steps["model"]
    assert isinstance(model, CalibratedClassifierCV) and model.estimator.get_params()["probability"] is not True
    r = client.post("/predict/imb/1", json={"rows": [{"x1": 2, "x2": 0, "cat": "a"}]})
    assert r.status_code == 200 and set(r.json()["probabilities"][0]) == {"oui", "non"}


def test_svm_search_uses_wrapped_parameters(client):
    ds = upload(client, imbalanced_df(400, seed=3), name="imb.csv")
    card = run_train(client, ds, algorithm="svm", search={"n_iter": 5, "cv": 3})
    assert set(card["search"]["best_params"]) == {"C", "kernel"}
    assert card["params"]["C"] == card["search"]["best_params"]["C"]


def test_svm_with_very_rare_class_still_trains(client):
    """3 exemples de la classe rare : le calibrage s'adapte (ou se passe de probabilités) au lieu d'échouer."""
    rng = np.random.default_rng(4)
    n = 60
    df = pd.DataFrame({"x": rng.normal(size=n), "c": rng.choice(["a", "b"], n), "y": ["rare"] * 3 + ["commun"] * (n - 3)})
    ds = upload(client, df, name="rare.csv")
    card = run_train(client, ds, target="y", algorithm="svm", test_size=0.2)
    assert card["n_train"] + card["n_test"] == n


def test_names_with_accents_are_transliterated(client):
    ds = upload(client, name="Données été.csv")
    assert ds == "donnees-ete"
    train_ok(client, ds, name="a")
    r = client.patch("/models/a", json={"new_name": "Modèle Été"})
    assert r.status_code == 200 and r.json()["name"] == "modele-ete"
    assert client.get("/models/modele-ete/1").status_code == 200


def test_text_identifier_target_gets_clear_message(client):
    ds = upload(client)
    r = train(client, ds, "client_id")
    assert r.status_code == 400 and "identifiant" in r.json()["detail"]


# ---------- importance des variables ----------
def test_feature_importance_on_messy_data(client):
    """age détermine le churn ; les colonnes ignorées (identifiant, constante, texte) n'apparaissent pas."""
    card = run_train(client, upload(client), target="churn", name="m")
    fi = card["feature_importance"]
    assert fi["method"] == "permutation" and fi["scoring"] == "accuracy" and fi["n_repeats"] == 5
    names = [i["name"] for i in fi["items"]]
    assert set(names) == {f["name"] for f in card["features"]}
    assert names[0] == "age"
    assert [i["mean"] for i in fi["items"]] == sorted((i["mean"] for i in fi["items"]), reverse=True)
    assert fi["n_rows"] == card["n_test"]


def test_feature_importance_balanced_uses_balanced_accuracy(client):
    df = imbalanced_df(800)
    df["bruit"] = np.random.default_rng(9).normal(size=len(df))
    card = run_train(client, upload(client, df, name="imb.csv"), algorithm="decision_tree",
                     params={"max_depth": 3}, balance_classes=True)
    fi = card["feature_importance"]
    assert fi["scoring"] == "balanced_accuracy"
    imp = {i["name"]: i["mean"] for i in fi["items"]}
    assert fi["items"][0]["name"] == "x1" and imp["x1"] > 0.1 and abs(imp["bruit"]) < 0.05


def test_feature_importance_regression_and_sampling(client, monkeypatch):
    import trainer
    monkeypatch.setattr(trainer, "IMPORTANCE_MAX_ROWS", 40)
    rng = np.random.default_rng(2)
    n = 400
    x = rng.normal(size=n)
    df = pd.DataFrame({"x": x, "bruit": rng.normal(size=n), "cat": rng.choice(["a", "b"], n),
                       "y": 5 * x + rng.normal(0, .1, n)})
    df.loc[:30, "bruit"] = np.nan
    ds = upload(client, df, name="r.csv", sep=";", decimal=",")
    r = client.post("/train", json={"dataset_id": ds, "target": "y", "algorithm": "ridge", "task": "regression",
                                    "model_name": "r", "params": {}})
    job = wait_job(client, r.json()["job_id"]); assert job["status"] == "done", job["error"]
    fi = client.get("/models/r/1").json()["feature_importance"]
    assert fi["scoring"] == "r2" and fi["n_rows"] == 40 and fi["items"][0]["name"] == "x"


# ---------- export / import d'un modèle en zip ----------
import json as _json
import zipfile as _zipfile


def make_zip(files: dict) -> bytes:
    buf = io.BytesIO()
    with _zipfile.ZipFile(buf, "w") as z:
        for name, data in files.items():
            z.writestr(name, data)
    return buf.getvalue()


def do_import(client, data: bytes, trusted=True, name=None):
    form = {"trusted": "true" if trusted else "false"}
    if name:
        form["name"] = name
    return client.post("/models/import", files={"file": ("m.zip", data)}, data=form)


@pytest.fixture()
def exported(client):
    """Modèle entraîné sur des données sales, puis exporté."""
    res = train_ok(client, upload(client), name="Source")
    r = client.get(f"/models/source/{res['version']}/export")
    assert r.status_code == 200 and r.headers["content-type"] == "application/zip"
    assert 'filename="source-v1.zip"' in r.headers["content-disposition"]
    return client, r.content


ROW = {"age": "30,5", "income": "", "city": "Paris", "flag": "True"}


def test_export_contains_model_and_card(exported):
    _, data = exported
    with _zipfile.ZipFile(io.BytesIO(data)) as z:
        assert sorted(z.namelist()) == ["card.json", "model.joblib"]
        assert _json.loads(z.read("card.json"))["target"] == "churn"


def test_import_roundtrip_gives_same_predictions(exported):
    client, data = exported
    r = do_import(client, data, name="Copie importée")
    assert r.status_code == 201, r.text
    card = r.json()
    assert (card["name"], card["version"]) == ("copie-importee", 1)
    assert card["imported_from"]["name"] == "source" and card["imported_from"]["version"] == 1
    a = client.post("/predict/source/1", json={"rows": [ROW]}).json()
    b = client.post("/predict/copie-importee/1", json={"rows": [ROW]}).json()
    assert a["predictions"] == b["predictions"] and a["probabilities"] == b["probabilities"]
    assert any("valeur vide" in w for w in b["warnings"])


def test_import_under_existing_name_creates_new_version(exported):
    client, data = exported
    train_ok(client, client.get("/datasets").json()[0], name="source")   # v2
    r = do_import(client, data)
    assert r.status_code == 201 and (r.json()["name"], r.json()["version"]) == ("source", 3)


def test_import_files_in_one_folder_accepted(exported):
    client, data = exported
    with _zipfile.ZipFile(io.BytesIO(data)) as z:
        files = {f"v1/{n}": z.read(n) for n in z.namelist()}
    assert do_import(client, make_zip(files), name="dossier").status_code == 201


def test_import_requires_trust_confirmation(exported):
    client, data = exported
    r = do_import(client, data, trusted=False)
    assert r.status_code == 400 and "pickle" in r.json()["detail"]
    assert len(client.get("/models").json()) == 1


@pytest.mark.parametrize("files,msg", [
    ({"../model.joblib": b"x", "card.json": b"{}"}, "dangereux"),
    ({"/abs/model.joblib": b"x", "/abs/card.json": b"{}"}, "dangereux"),
    ({"C:/model.joblib": b"x", "card.json": b"{}"}, "dangereux"),
    ({"a/../../model.joblib": b"x", "card.json": b"{}"}, "dangereux"),
    ({"model.joblib": b"x"}, "exactement"),
    ({"model.joblib": b"x", "card.json": b"{}", "virus.exe": b"x"}, "exactement"),
    ({"a/model.joblib": b"x", "b/card.json": b"{}"}, "exactement"),
])
def test_import_rejects_bad_archives(client, files, msg):
    r = do_import(client, make_zip(files))
    assert r.status_code == 400 and msg in r.json()["detail"], r.json()
    assert client.get("/models").json() == []


def test_import_rejects_non_zip_and_zip_bomb(client, monkeypatch):
    r = do_import(client, b"ceci n'est pas un zip")
    assert r.status_code == 400 and "zip" in r.json()["detail"]
    import transfer
    monkeypatch.setattr(transfer, "MAX_UNCOMPRESSED", 1000)
    r = do_import(client, make_zip({"model.joblib": b"0" * 5000, "card.json": b"{}"}))
    assert r.status_code == 400 and "volumineux" in r.json()["detail"]


@pytest.mark.parametrize("mutate,msg", [
    (lambda c: c.update(task="clustering"), "task"),
    (lambda c: c.pop("features"), "features"),
    (lambda c: c["features"].append(dict(c["features"][0])), "double"),
    (lambda c: c["features"][0].update(min="abc"), "numériques"),
    (lambda c: c["features"][0].update(type="texte"), "type"),
])
def test_import_rejects_invalid_card(exported, mutate, msg):
    client, data = exported
    with _zipfile.ZipFile(io.BytesIO(data)) as z:
        model, card = z.read("model.joblib"), _json.loads(z.read("card.json"))
    mutate(card)
    r = do_import(client, make_zip({"model.joblib": model, "card.json": _json.dumps(card)}))
    assert r.status_code == 400 and "Fiche" in r.json()["detail"] and msg in r.json()["detail"], r.json()


def test_import_rejects_unreadable_model_and_mismatched_card(exported):
    client, data = exported
    with _zipfile.ZipFile(io.BytesIO(data)) as z:
        model, card = z.read("model.joblib"), _json.loads(z.read("card.json"))
    r = do_import(client, make_zip({"model.joblib": b"pas un modele", "card.json": _json.dumps(card)}))
    assert r.status_code == 400 and "illisible" in r.json()["detail"]
    card["features"] = card["features"][:2]
    r = do_import(client, make_zip({"model.joblib": model, "card.json": _json.dumps(card)}))
    assert r.status_code == 400 and "ne correspondent pas" in r.json()["detail"]
    r = do_import(client, make_zip({"model.joblib": model, "card.json": b"{pas du json"}))
    assert r.status_code == 400 and "JSON" in r.json()["detail"]


def test_export_unknown_model(client):
    assert client.get("/models/zzz/1/export").status_code == 404


# ---------- comparaison par validation croisée ----------
def cv_compare(client, models, **kw):
    r = client.post("/compare/cv", json={"models": models, **kw})
    assert r.status_code == 202, r.text
    job = wait_job(client, r.json()["job_id"], timeout=120)
    assert job["status"] == "done", job["error"]
    return job["result"]


def test_cv_compare_classification_same_folds_for_all(client):
    ds = upload(client)
    train_ok(client, ds, name="rf")
    train_ok(client, ds, name="kn", algo="knn")
    r = client.post("/train", json={"dataset_id": ds, "target": "churn", "algorithm": "gradient_boosting",
                                    "task": "classification", "model_name": "gb", "params": {"n_estimators": 20},
                                    "balance_classes": True})
    assert wait_job(client, r.json()["job_id"])["status"] == "done"
    before = client.get("/models/rf/1").json()
    res = cv_compare(client, ["rf/1", "kn/1", "gb/1"], cv=4)
    assert res["cv"] == 4 and res["stratified"] and res["n_rows"] == 395 and res["dataset"] == ds
    assert [r["name"] for r in res["results"]] == ["rf", "kn", "gb"]
    for r in res["results"]:
        assert set(r["metrics"]) == {"accuracy", "balanced_accuracy", "f1", "roc_auc"}
        m = r["metrics"]["accuracy"]
        assert len(m["folds"]) == 4 and 0.4 < m["mean"] <= 1 and m["std"] >= 0
    again = cv_compare(client, ["rf/1", "kn/1", "gb/1"], cv=4)
    assert [r["metrics"] for r in again["results"]] == [r["metrics"] for r in res["results"]]   # découpes fixes
    assert client.get("/models/rf/1").json() == before   # le modèle enregistré n'est pas touché


def test_cv_compare_regression_errors_positive_and_other_dataset(client):
    rng = np.random.default_rng(6)
    n = 200
    x = rng.normal(size=n)
    df = pd.DataFrame({"x": x, "cat": rng.choice(["a", "b"], n), "y": 4 * x + rng.normal(0, .3, n)})
    df.loc[:15, "x"] = np.nan
    ds = upload(client, df, name="r.csv")
    for algo, name in (("ridge", "ri"), ("svm", "sv")):
        r = client.post("/train", json={"dataset_id": ds, "target": "y", "algorithm": algo, "task": "regression",
                                        "model_name": name, "params": {}})
        assert wait_job(client, r.json()["job_id"])["status"] == "done"
    ds2 = upload(client, df, name="copie.csv", sep=";", decimal=",")
    res = cv_compare(client, ["ri/1", "sv/1"], cv=3, dataset_id=ds2)
    assert res["dataset"] == ds2 and not res["stratified"]
    for r in res["results"]:
        assert r["metrics"]["rmse"]["mean"] > 0 and r["metrics"]["mae"]["mean"] > 0


def test_cv_compare_svm_and_rare_class(client):
    """Classe rare (3 exemples) : le nombre de découpes est réduit, le SVM calibré s'adapte."""
    rng = np.random.default_rng(8)
    n = 90
    df = pd.DataFrame({"x": rng.normal(size=n), "c": rng.choice(["a", "b", None], n),
                       "y": ["rare"] * 3 + ["commun"] * (n - 3)})
    ds = upload(client, df, name="rare.csv")
    train_ok(client, ds, target="y", name="s", algo="svm")
    res = cv_compare(client, ["s/1"], cv=5)
    assert res["cv"] == 3 and len(res["results"][0]["metrics"]["accuracy"]["folds"]) == 3


@pytest.mark.parametrize("body,msg", [
    ({"models": []}, "entre 1"),
    ({"models": ["a/1", "a/1"]}, "deux fois"),
    ({"models": ["a/1"], "cv": 2}, "découpes"),
    ({"models": ["a"]}, "nom/version"),
    ({"models": ["a/1", "r/1"]}, "même cible"),
])
def test_cv_compare_rejected_immediately(client, body, msg):
    ds = upload(client)
    train_ok(client, ds, name="a")
    df = messy_df(); df["prix"] = np.arange(len(df), dtype=float)
    r = client.post("/train", json={"dataset_id": upload(client, df, name="p.csv"), "target": "prix",
                                    "algorithm": "ridge", "task": "regression", "model_name": "r", "params": {}})
    assert wait_job(client, r.json()["job_id"])["status"] == "done"
    r = client.post("/compare/cv", json=body)
    assert r.status_code == 400 and msg in r.json()["detail"], r.json()


def test_cv_compare_dataset_problems(client):
    ds = upload(client)
    train_ok(client, ds, name="a")
    train_ok(client, upload(client, name="autre.csv"), name="b")
    r = client.post("/compare/cv", json={"models": ["a/1", "b/1"]})
    assert r.status_code == 400 and "datasets différents" in r.json()["detail"]
    small = upload(client, messy_df().drop(columns=["income"]), name="sans.csv")
    r = client.post("/compare/cv", json={"models": ["a/1", "b/1"], "dataset_id": small})
    assert r.status_code == 400 and "income" in r.json()["detail"]
    client.delete(f"/datasets/{ds}")
    r = client.post("/compare/cv", json={"models": ["a/1"]})
    assert r.status_code == 400 and "n'existe plus" in r.json()["detail"]
    assert client.post("/compare/cv", json={"models": ["zzz/1"]}).status_code == 404


# ---------- dates : année / mois / jour de la semaine ----------
def sales_df(n=700, seed=11, fmt="%d/%m/%Y"):
    """Ventes plus fortes le week-end et en décembre ; dates au format français, quelques trous."""
    rng = np.random.default_rng(seed)
    d = pd.Series(pd.to_datetime("2022-01-01") + pd.to_timedelta(rng.integers(0, 3 * 365, n), unit="D"))
    weekend = d.dt.day_of_week >= 5
    ventes = 100 + 80 * weekend + 60 * (d.dt.month == 12) + 10 * (d.dt.year - 2022) + rng.normal(0, 5, n)
    df = pd.DataFrame({"date_vente": d.dt.strftime(fmt), "magasin": rng.choice(["Lyon", "Brest", None], n),
                       "promo": rng.choice([True, False], n), "ventes": ventes.round(2)})
    df.loc[rng.choice(n, 15, replace=False), "date_vente"] = np.nan
    return df, d


def test_dates_become_year_month_weekday(client):
    df, _ = sales_df()
    ds = upload(client, df, name="ventes.csv", sep=";", decimal=",")
    info = client.get(f"/datasets/{ds}", params={"target": "ventes"}).json()
    col = next(c for c in info["columns"] if c["name"] == "date_vente")
    assert col["kind"] == "date" and col["auto_ignore"] is None
    r = client.post("/train", json={"dataset_id": ds, "target": "ventes", "algorithm": "random_forest",
                                    "task": "regression", "model_name": "v", "params": {}})
    job = wait_job(client, r.json()["job_id"]); assert job["status"] == "done", job["error"]
    card = client.get("/models/v/1").json()
    assert card["metrics"]["r2"] > 0.8          # impossible sans le jour de la semaine
    top = card["feature_importance"]["items"][0]["name"]
    assert top == "date_vente"
    url = "/predict/v/1"
    samedi = client.post(url, json={"rows": [{"date_vente": "02/03/2024", "magasin": "Lyon", "promo": "False"}]}).json()
    mardi = client.post(url, json={"rows": [{"date_vente": "2024-03-05", "magasin": "Lyon", "promo": "False"}]}).json()
    assert samedi["predictions"][0] - mardi["predictions"][0] > 40
    assert samedi["warnings"] == [] and mardi["warnings"] == []


def test_date_validation_at_prediction(client):
    df, _ = sales_df(300)
    ds = upload(client, df, name="ventes.csv")
    r = client.post("/train", json={"dataset_id": ds, "target": "ventes", "algorithm": "ridge",
                                    "task": "regression", "model_name": "v", "params": {}})
    assert wait_job(client, r.json()["job_id"])["status"] == "done"
    bad = client.post("/predict/v/1", json={"rows": [{"date_vente": "31/02/2024", "magasin": "Lyon", "promo": "True"}]})
    assert bad.status_code == 400 and "pas une date valide" in bad.json()["detail"]
    w = client.post("/predict/v/1", json={"rows": [{"date_vente": "15/06/2030", "magasin": "", "promo": "True"},
                                                   {"date_vente": "", "magasin": "Lyon", "promo": "True"}]}).json()
    text = " ".join(w["warnings"])
    assert "hors de la période" in text and "Ligne 2, date_vente : valeur vide" in text
    csv = "date_vente;magasin;promo\n01/01/2024;Lyon;True\n;Brest;False\n".encode("cp1252")
    r = client.post("/predict-csv/v/1", files={"file": ("p.csv", csv)})
    assert r.status_code == 200 and len(r.json()["rows"]) == 2


def test_month_first_dates_detected(client):
    df, d = sales_df(300, fmt="%m/%d/%Y")
    ds = upload(client, df, name="us.csv")
    res = train_ok(client, ds, target="ventes", algo="ridge", task="regression", name="us")
    f = next(f for f in client.get("/models/us/1").json()["features"] if f["name"] == "date_vente")
    assert f["dayfirst"] is False and f["min"] == d.min().date().isoformat()


def test_date_model_export_import_and_cv(client):
    df, _ = sales_df(300)
    ds = upload(client, df, name="ventes.csv")
    for algo, name in (("ridge", "a"), ("decision_tree", "b")):
        r = client.post("/train", json={"dataset_id": ds, "target": "ventes", "algorithm": algo,
                                        "task": "regression", "model_name": name, "params": {}})
        assert wait_job(client, r.json()["job_id"])["status"] == "done"
    res = cv_compare(client, ["a/1", "b/1"], cv=3)
    assert all(r["metrics"]["r2"]["mean"] is not None for r in res["results"])
    data = client.get("/models/b/1/export").content
    assert do_import(client, data, name="b2").status_code == 201
    row = {"date_vente": "2023-12-16", "magasin": "Lyon", "promo": "True"}
    assert client.post("/predict/b/1", json={"rows": [row]}).json()["predictions"] == \
        client.post("/predict/b2/1", json={"rows": [row]}).json()["predictions"]


# ---------- numéros de version jamais réutilisés ----------
def test_version_numbers_never_reused_after_deleting_latest_or_all(client):
    ds = upload(client)
    train_ok(client, ds, name="n"); train_ok(client, ds, name="n")
    assert client.delete("/models/n/2").status_code == 204          # la plus haute
    assert train_ok(client, ds, name="n")["version"] == 3
    client.delete("/models/n/1"); client.delete("/models/n/3")      # toutes
    assert client.get("/models").json() == []
    assert client.delete("/models/n/3").status_code == 404
    assert train_ok(client, ds, name="n")["version"] == 4


def test_import_after_deleting_all_versions_continues_numbering(client):
    ds = upload(client)
    train_ok(client, ds, name="z")
    data = client.get("/models/z/1/export").content
    client.delete("/models/z/1")
    r = do_import(client, data)
    assert r.status_code == 201 and (r.json()["name"], r.json()["version"]) == ("z", 2)


def test_rename_keeps_counter_and_refuses_used_names(client):
    import storage
    ds = upload(client)
    train_ok(client, ds, name="a"); train_ok(client, ds, name="a")
    client.delete("/models/a/2")
    assert client.patch("/models/a", json={"new_name": "b"}).status_code == 200
    assert train_ok(client, ds, name="b")["version"] == 3                 # le compteur a suivi
    train_ok(client, ds, name="c"); client.delete("/models/c/1")           # « c » a servi
    r = client.patch("/models/b", json={"new_name": "c"})
    assert r.status_code == 400 and "déjà servi" in r.json()["detail"]
    assert client.patch("/models/c", json={"new_name": "d"}).status_code == 404   # plus de version
    assert not (storage.MODELS / "c" / "v1").exists()


def test_legacy_model_without_counter(client):
    """Modèle enregistré avant le compteur : la numérotation repart du plus grand numéro présent."""
    import storage
    ds = upload(client)
    train_ok(client, ds, name="old"); train_ok(client, ds, name="old")
    (storage.MODELS / "old" / ".next_version").unlink()
    assert train_ok(client, ds, name="old")["version"] == 3


# ---------- découpage chronologique ----------
def post_chrono(client, ds, target="ventes", task="regression", algo="ridge", name="c", col="date_vente", **kw):
    return client.post("/train", json={"dataset_id": ds, "target": target, "algorithm": algo, "task": task,
                                       "model_name": name, "params": {},
                                       "split": {"method": "chronological", "time_column": col}, **kw})


def test_chronological_split_tests_on_most_recent_rows(client):
    df, d = sales_df()                       # 15 dates manquantes, format français, CSV « ; » et virgule
    ds = upload(client, df, name="ventes.csv", sep=";", decimal=",")
    r = post_chrono(client, ds, test_size=0.25)
    assert r.status_code == 202, r.text
    job = wait_job(client, r.json()["job_id"]); assert job["status"] == "done", job["error"]
    card = client.get("/models/c/1").json()
    sp = card["split"]
    assert sp["method"] == "chronological" and sp["time_column"] == "date_vente" and sp["n_dropped"] == 15
    assert sp["train_period"][1] < sp["test_period"][0]                   # le test est strictement postérieur
    assert sp["test_period"][1] == d[df["date_vente"].notna()].max().date().isoformat()
    assert card["n_train"] + card["n_test"] == len(df) - 15
    assert round((len(df) - 15) * 0.25) <= card["n_test"] <= round((len(df) - 15) * 0.25) + 5   # + égalités


def test_random_split_is_still_the_default(client):
    res = train_ok(client, upload(client), name="r")
    assert client.get(f"/models/r/{res['version']}").json()["split"] == {"method": "random"}


def test_chronological_split_on_numeric_time_with_search(client):
    rng = np.random.default_rng(12)
    n = 300
    df = pd.DataFrame({"annee": rng.integers(2000, 2024, n), "x": rng.normal(size=n),
                       "zone": rng.choice(["a", "b", None], n)})
    df["y"] = 2 * df["x"] + 0.1 * (df["annee"] - 2000) + rng.normal(0, .1, n)
    ds = upload(client, df, name="num.csv")
    r = post_chrono(client, ds, target="y", col="annee", search={"n_iter": 5, "cv": 3})
    job = wait_job(client, r.json()["job_id"]); assert job["status"] == "done", job["error"]
    card = client.get("/models/c/1").json()
    assert card["split"]["train_period"][1] <= card["split"]["test_period"][0]
    assert card["search"]["n_fits"] == 15


@pytest.mark.parametrize("kw,msg", [
    ({"col": "absente"}, "colonne de temps"),
    ({"col": "magasin"}, "ni des dates ni des nombres"),
    ({"col": "ventes"}, "ne peut pas être la cible"),
    ({"col": "date_vente", "test_size": 0.55}, None),   # accepté
])
def test_chronological_split_rejected_immediately(client, kw, msg):
    df, _ = sales_df(200)
    ds = upload(client, df, name="v.csv")
    r = post_chrono(client, ds, **kw)
    if msg is None:
        assert r.status_code == 202
        assert wait_job(client, r.json()["job_id"])["status"] == "done"
    else:
        assert r.status_code == 400 and msg in r.json()["detail"], r.json()


def test_chronological_classification_with_single_class_in_past_rejected(client):
    n = 120
    df = pd.DataFrame({"jour": pd.date_range("2024-01-01", periods=n).strftime("%Y-%m-%d"),
                       "x": np.arange(n, dtype=float), "y": ["a"] * 100 + ["b"] * 20})
    ds = upload(client, df, name="cls.csv")
    r = post_chrono(client, ds, target="y", task="classification", algo="decision_tree", col="jour", test_size=0.2)
    assert r.status_code == 400 and "une seule classe" in r.json()["detail"]
    r = post_chrono(client, ds, target="y", task="classification", algo="decision_tree", col="jour", test_size=0.1)
    assert r.status_code == 202
    assert wait_job(client, r.json()["job_id"])["status"] == "done"
    sp = client.get("/models/c/1").json()["split"]
    assert "aucun exemple de : a" in sp["warning"]        # le test (période récente) ne contient que « b »


def test_cv_compare_chronological_models(client):
    df, _ = sales_df(400)
    ds = upload(client, df, name="v.csv")
    for algo, name in (("ridge", "a"), ("random_forest", "b")):
        assert wait_job(client, post_chrono(client, ds, algo=algo, name=name).json()["job_id"])["status"] == "done"
    res = cv_compare(client, ["a/1", "b/1"], cv=4)
    assert res["mode"] == "chronological" and res["n_rows"] == 400 - 15 and not res["stratified"]
    r = client.post("/train", json={"dataset_id": ds, "target": "ventes", "algorithm": "ridge",
                                    "task": "regression", "model_name": "rnd", "params": {}})
    assert wait_job(client, r.json()["job_id"])["status"] == "done"
    r = client.post("/compare/cv", json={"models": ["a/1", "rnd/1"]})
    assert r.status_code == 400 and "même découpage" in r.json()["detail"]


# ---------- persistance des jobs ----------
def simulate_restart():
    import jobs
    with jobs._lock:
        jobs._jobs.clear()
    return jobs.restore()


def test_finished_jobs_survive_restart(client):
    import storage
    ds = upload(client)
    r = train(client, ds, "churn", name="p")
    job_id = r.json()["job_id"]
    done = wait_job(client, job_id)
    bad = train(client, ds, "churn", algo="decision_tree", name="q", params={"max_depth": 3})
    wait_job(client, bad.json()["job_id"])
    assert simulate_restart() == 0
    again = client.get(f"/jobs/{job_id}").json()
    assert again["status"] == "done" and again["result"] == done["result"]
    assert again["meta"]["request"]["target"] == "churn"           # la demande est gardée
    assert (storage.MODELS.parent / "jobs" / f"{job_id}.json").exists()
    assert {j["id"] for j in client.get("/jobs").json()} >= {job_id, bad.json()["job_id"]}


def test_running_job_marked_interrupted_after_restart(client):
    import json, jobs, storage
    d = storage.MODELS.parent / "jobs"
    d.mkdir(exist_ok=True)
    for jid, status in (("encours", "running"), ("attente", "queued")):
        (d / f"{jid}.json").write_text(json.dumps({"id": jid, "status": status, "meta": {"kind": "train"},
                                                  "created_at": 1.0, "started_at": None, "finished_at": None,
                                                  "result": None, "error": None}), encoding="utf-8")
    (d / "casse.json").write_text("{pas du json", encoding="utf-8")       # fichier abîmé : ignoré
    (d / "coupe.json.tmp").write_text("{", encoding="utf-8")              # écriture interrompue : effacée
    assert simulate_restart() == 2
    j = client.get("/jobs/encours").json()
    assert j["status"] == "error" and j["interrupted"] is True and "redémarrage" in j["error"]
    assert json.loads((d / "attente.json").read_text(encoding="utf-8"))["interrupted"] is True
    assert not (d / "coupe.json.tmp").exists()
    assert client.get("/jobs/casse").status_code == 404


def test_restore_runs_at_server_startup(client):
    import json, storage
    from fastapi.testclient import TestClient
    from main import app
    d = storage.MODELS.parent / "jobs"
    d.mkdir(exist_ok=True)
    (d / "boot.json").write_text(json.dumps({"id": "boot", "status": "running", "meta": {}, "created_at": 2.0,
                                             "started_at": 2.0, "finished_at": None, "result": None,
                                             "error": None}), encoding="utf-8")
    import jobs
    with jobs._lock:
        jobs._jobs.clear()
    from conftest import BASE_URL
    with TestClient(app, base_url=BASE_URL) as c:  # déclenche le démarrage (lifespan)
        assert c.get("/jobs/boot").json()["interrupted"] is True


def test_old_jobs_pruned(client, monkeypatch):
    import jobs, storage
    monkeypatch.setattr(jobs, "KEEP", 3)
    simulate_restart()
    ds = upload(client)
    ids = []
    for i in range(5):
        ids.append(train(client, ds, "churn", algo="decision_tree", name=f"k{i}").json()["job_id"])
        wait_job(client, ids[-1])
    jobs._prune()
    files = {p.stem for p in (storage.MODELS.parent / "jobs").glob("*.json")}
    assert files == set(ids[-3:]) and client.get(f"/jobs/{ids[0]}").status_code == 404


# ---------- ménage depuis le front ----------
def test_delete_all_versions_keeps_numbering(client):
    ds = upload(client)
    for _ in range(3):
        train_ok(client, ds, name="Tout Supprimer")
    train_ok(client, ds, name="autre")
    r = client.delete("/models/tout-supprimer")
    assert r.status_code == 200 and r.json() == {"deleted": 3}
    assert [c["name"] for c in client.get("/models").json()] == ["autre"]
    assert client.delete("/models/tout-supprimer").status_code == 404
    assert client.delete("/models/inconnu").status_code == 404
    assert train_ok(client, ds, name="tout-supprimer")["version"] == 4
    assert client.get(f"/datasets/{ds}").status_code == 200       # le dataset n'est pas touché


def test_clear_finished_jobs_history(client):
    import storage
    ds = upload(client)
    ok = train(client, ds, "churn", name="h").json()["job_id"]
    ko_body = {"dataset_id": ds, "target": "churn", "algorithm": "random_forest", "task": "classification",
               "model_name": "h", "params": {}, "exclude_columns": ["age"]}
    ko = client.post("/train", json=ko_body).json()["job_id"]
    wait_job(client, ok); wait_job(client, ko)
    r = client.delete("/jobs")
    assert r.status_code == 200 and r.json()["deleted"] >= 2
    assert client.get(f"/jobs/{ok}").status_code == 404
    assert not (storage.MODELS.parent / "jobs" / f"{ok}.json").exists()
    assert client.get("/models/h/1").status_code == 200              # les modèles restent


# ---------- annuler / relancer un job ----------
def block_step(monkeypatch, module, attr):
    """Remplace module.attr par une version qui attend un signal : le job reste « en cours »."""
    import threading
    started, go = threading.Event(), threading.Event()
    real = getattr(module, attr)

    def slow(*a, **kw):
        started.set()
        assert go.wait(30), "le test n'a pas débloqué le job"
        return real(*a, **kw)
    monkeypatch.setattr(module, attr, slow)
    return started, go


def test_cancel_running_training_saves_nothing_then_retry(client, monkeypatch):
    import storage, trainer
    started, go = block_step(monkeypatch, trainer, "feature_importance")
    ds = upload(client)
    job_id = train(client, ds, "churn", name="Annulé").json()["job_id"]
    assert started.wait(30)
    r = client.post(f"/jobs/{job_id}/cancel")
    assert r.status_code == 200 and r.json()["status"] == "running" and r.json()["cancel_requested"]
    go.set()
    j = wait_job(client, job_id)
    assert j["status"] == "cancelled" and "rien n'a été enregistré" in j["error"]
    assert client.get("/models").json() == [] and not (storage.MODELS / "annule").exists()
    assert client.post(f"/jobs/{job_id}/cancel").status_code == 409            # déjà terminé
    r = client.post(f"/jobs/{job_id}/retry")
    assert r.status_code == 202
    new = wait_job(client, r.json()["job_id"])
    assert new["status"] == "done" and new["result"] == {"name": "annule", "version": 1, "algorithm": "random_forest"}
    assert client.get(f"/jobs/{job_id}").json()["retried_as"] == r.json()["job_id"]
    r = client.post(f"/jobs/{job_id}/retry")
    assert r.status_code == 409 and "déjà été relancé" in r.json()["detail"]


def test_cancel_queued_job_never_runs(client, monkeypatch):
    import trainer
    started, go = block_step(monkeypatch, trainer, "feature_importance")
    ds = upload(client)
    busy = [train(client, ds, "churn", algo="decision_tree", name=f"occupe{i}").json()["job_id"] for i in range(2)]
    waiting = train(client, ds, "churn", algo="decision_tree", name="jamais").json()["job_id"]
    assert started.wait(30)
    try:
        assert client.get(f"/jobs/{waiting}").json()["status"] == "queued"   # les 2 ouvriers sont pris
        r = client.post(f"/jobs/{waiting}/cancel")
        assert r.status_code == 200 and r.json()["status"] == "cancelled"
    finally:
        go.set()
    for b in busy:
        assert wait_job(client, b)["status"] == "done"
    assert wait_job(client, waiting)["status"] == "cancelled"
    assert client.get("/models/jamais/1").status_code == 404


def test_cancel_and_retry_errors(client):
    ds = upload(client)
    done = train(client, ds, "churn", algo="decision_tree", name="fini").json()["job_id"]
    wait_job(client, done)
    assert client.post("/jobs/inconnu/cancel").status_code == 404
    assert client.post("/jobs/inconnu/retry").status_code == 404
    r = client.post(f"/jobs/{done}/cancel")
    assert r.status_code == 409 and "déjà terminé" in r.json()["detail"]
    r = client.post(f"/jobs/{done}/retry")
    assert r.status_code == 409 and "interrompu" in r.json()["detail"]
    import json, storage
    (storage.MODELS.parent / "jobs" / "rate.json").write_text(json.dumps(
        {"id": "rate", "status": "error", "error": "Erreur interne", "created_at": 4.0,
         "meta": {"kind": "train", "request": {"dataset_id": ds}}}), encoding="utf-8")
    simulate_restart()
    assert client.post("/jobs/rate/retry").status_code == 409          # un vrai échec ne se relance pas


def test_cancel_refused_once_model_committed():
    import jobs
    jobs._jobs["engage"] = {"id": "engage", "status": "running", "created_at": 0.0, "meta": {}}
    try:
        with jobs.Control("engage").commit():
            pass                                   # le modèle est enregistré
        with pytest.raises(ValueError):
            jobs.cancel("engage")
        assert not jobs._jobs["engage"].get("cancel_requested")
    finally:
        jobs._jobs.pop("engage", None)


def write_interrupted(jid, meta):
    import json, storage
    d = storage.MODELS.parent / "jobs"
    d.mkdir(exist_ok=True)
    (d / f"{jid}.json").write_text(json.dumps({"id": jid, "status": "running", "meta": meta, "created_at": 3.0,
                                               "started_at": 3.0, "finished_at": None, "result": None,
                                               "error": None}), encoding="utf-8")


def test_retry_interrupted_jobs(client):
    ds = upload(client)
    req = {"dataset_id": ds, "target": "churn", "algorithm": "decision_tree", "task": "classification",
           "model_name": "Repris", "params": {"max_depth": 3}}
    write_interrupted("coupe1", {"kind": "train", "request": req})
    write_interrupted("vieux", {"kind": "train", "model_name": "v"})                    # sans « request »
    write_interrupted("orphelin", {"kind": "train", "request": {**req, "dataset_id": "supprime"}})
    write_interrupted("abime", {"kind": "train", "request": {**req, "test_size": 5}})
    simulate_restart()
    r = client.post("/jobs/coupe1/retry")
    assert r.status_code == 202
    assert wait_job(client, r.json()["job_id"])["result"] == {"name": "repris", "version": 1, "algorithm": "decision_tree"}
    r = client.post("/jobs/vieux/retry")
    assert r.status_code == 409 and "trop ancien" in r.json()["detail"]
    r = client.post("/jobs/orphelin/retry")
    assert r.status_code == 404 and "introuvable" in r.json()["detail"].lower()
    assert "retried_as" not in client.get("/jobs/orphelin").json()                     # pas marqué relancé
    r = client.post("/jobs/abime/retry")
    assert r.status_code == 400 and "plus valide" in r.json()["detail"]


def test_cancel_and_retry_cross_validation(client, monkeypatch):
    import crossval
    ds = upload(client)
    for algo, name in (("decision_tree", "a"), ("logistic_regression", "b")):
        assert wait_job(client, train(client, ds, "churn", algo=algo, name=name).json()["job_id"])["status"] == "done"
    started, go = block_step(monkeypatch, crossval, "cross_validate")
    job_id = client.post("/compare/cv", json={"models": ["a/1", "b/1"], "cv": 3}).json()["job_id"]
    assert started.wait(30)
    assert client.post(f"/jobs/{job_id}/cancel").status_code == 200
    go.set()
    assert wait_job(client, job_id)["status"] == "cancelled"
    r = client.post(f"/jobs/{job_id}/retry")
    assert r.status_code == 202
    res = wait_job(client, r.json()["job_id"])
    assert res["status"] == "done" and [x["name"] for x in res["result"]["results"]] == ["a", "b"]


# ---------- fuites de données ----------
def leaky_df(n=400, seed=3):
    """Données sales + deux fuites : une date remplie seulement pour les clients partis (formats mélangés),
    et un « score interne » recopiant la cible (texte avec virgule décimale, quelques trous)."""
    df = messy_df(n, seed)
    rng = np.random.default_rng(seed)
    gone = df["churn"] == "oui"
    jours = pd.Series(pd.to_datetime("2025-01-01") + pd.to_timedelta(rng.integers(0, 300, n), unit="D"))
    df["date_resiliation"] = np.where(gone, np.where(rng.random(n) > 0.5, jours.dt.strftime("%d/%m/%Y"),
                                                     jours.dt.strftime("%Y-%m-%d")), None)
    df["score_interne"] = np.where(gone, 0.9, 0.1) + rng.normal(0, 0.02, n)
    df.loc[rng.choice(n, 10, replace=False), "score_interne"] = np.nan
    return df


def leak_check(client, ds, **kw):
    body = {"target": "churn", "task": "classification", **kw}
    return client.post(f"/datasets/{ds}/leak-check", json=body)


def test_leak_check_flags_columns_that_give_the_answer(client):
    ds = upload(client, leaky_df(), name="fuite.csv", sep=";", decimal=",")
    r = leak_check(client, ds)
    assert r.status_code == 200, r.text
    rep = r.json()
    assert rep["metric"] == "balanced_accuracy" and rep["threshold"] == 0.95
    flagged = {c["name"] for c in rep["columns"] if c["suspect"]}
    assert flagged == {"date_resiliation", "score_interne"}
    assert {c["name"] for c in rep["columns"][:2]} == flagged                # en tête de liste
    names = {c["name"] for c in rep["columns"]}
    assert "client_id" not in names and "constante" not in names          # colonnes déjà ignorées
    assert rep["n_rows"] == round((400 - 5) * 0.8)                        # partie entraînement seulement


def test_leak_check_clean_data_and_regression(client):
    ds = upload(client)
    assert not any(c["suspect"] for c in leak_check(client, ds).json()["columns"])
    df, _ = sales_df()
    df["ventes_copie"] = (df["ventes"] * 1.2).astype(str).str.replace(".", ",")   # copie en texte
    ds2 = upload(client, df, name="ventes.csv", sep=";", decimal=",")
    rep = client.post(f"/datasets/{ds2}/leak-check", json={"target": "ventes", "task": "regression"}).json()
    assert rep["metric"] == "r2"
    assert {c["name"] for c in rep["columns"] if c["suspect"]} == {"ventes_copie"}


def test_leak_check_never_looks_at_test_rows(client):
    df, d = sales_df()
    t = pd.to_datetime(df["date_vente"], format="%d/%m/%Y")
    recent = t >= t.quantile(0.8)
    rng = np.random.default_rng(0)
    # Colonne qui recopie la cible SEULEMENT sur la période la plus récente (le futur jeu de test).
    df["fuite_future"] = np.where(recent, df["ventes"], rng.normal(150, 40, len(df)))
    ds = upload(client, df, name="v.csv")
    split = {"method": "chronological", "time_column": "date_vente"}
    rep = client.post(f"/datasets/{ds}/leak-check",
                      json={"target": "ventes", "task": "regression", "split": split}).json()
    col = next(c for c in rep["columns"] if c["name"] == "fuite_future")
    assert not col["suspect"] and col["score"] < 0.5


def test_leak_check_errors(client):
    ds = upload(client)
    assert leak_check(client, ds, target="inconnue").status_code == 400
    assert leak_check(client, ds, task="clustering").status_code == 400
    r = leak_check(client, ds, split={"method": "chronological", "time_column": "nulle_part"})
    assert r.status_code == 400 and r.json()["detail"]
    assert client.post("/datasets/absent/leak-check", json={"target": "churn", "task": "classification"}).status_code == 404
    small = upload(client, messy_df().head(36), name="petit.csv")
    rep = leak_check(client, small).json()
    assert "Trop peu de lignes" in rep["skipped"] and rep["columns"] == []


def test_card_records_leakage_suspects(client):
    ds = upload(client, leaky_df(), name="fuite.csv")
    train_ok(client, ds, name="fuite")
    leak = client.get("/models/fuite/1").json()["leakage"]
    assert {s["name"] for s in leak["suspects"]} == {"date_resiliation", "score_interne"}
    r = client.post("/train", json={"dataset_id": ds, "target": "churn", "algorithm": "random_forest",
                                    "task": "classification", "model_name": "propre", "params": {},
                                    "exclude_columns": ["date_resiliation", "score_interne"]})
    assert wait_job(client, r.json()["job_id"])["status"] == "done"
    assert client.get("/models/propre/1").json()["leakage"]["suspects"] == []


# ---------- seuil de décision ----------
def post_thr(client, ds, thr, name="seuil", algo="random_forest", target="churn", **kw):
    return client.post("/train", json={"dataset_id": ds, "target": target, "algorithm": algo,
                                       "task": "classification", "model_name": name, "params": {},
                                       "threshold": thr, **kw})


def train_thr(client, ds, thr, **kw):
    r = post_thr(client, ds, thr, **kw)
    assert r.status_code == 202, r.text
    job = wait_job(client, r.json()["job_id"])
    assert job["status"] == "done", job["error"]
    return client.get(f"/models/{job['result']['name']}/{job['result']['version']}").json()


def rows_of(df, n=60):
    return json.loads(df.drop(columns=["churn"]).head(n).astype(object).where(df.notna(), None).to_json(orient="records"))


import json  # noqa: E402


def test_threshold_recall_objective_and_predictions_follow_it(client):
    df = messy_df()
    ds = upload(client, df)
    card = train_thr(client, ds, {"method": "recall", "min_recall": 0.9})
    t = card["threshold"]
    assert t["method"] == "recall" and t["positive_class"] == "oui"       # la classe la plus rare par défaut
    assert t["cv"]["recall"] >= 0.9 and t["value"] < 0.5 and t["cv"]["n_folds"] == 5
    assert t["cv_at_default"]["recall"] < t["cv"]["recall"]
    assert len(t["curve"]) == 19 and t["curve"][0]["threshold"] == 0.05
    r = client.post(f"/predict/{card['name']}/{card['version']}", json={"rows": rows_of(df)})
    assert r.status_code == 200, r.text
    out = r.json()
    for pred, proba in zip(out["predictions"], out["probabilities"]):
        assert (pred == "oui") == (proba["oui"] >= t["value"])                # le seuil s'applique
    assert any(t["value"] <= p["oui"] < 0.5 for p in out["probabilities"])  # des « oui » grâce au seuil


def test_threshold_objectives_and_numeric_target(client):
    df = messy_df()
    df["churn"] = df["churn"].map({"oui": 1, "non": 0})                          # cible 0/1 numérique
    ds = upload(client, df, name="num.csv", sep=";", decimal=",")
    f1 = train_thr(client, ds, {"method": "f1", "positive_class": "1"}, name="f1")["threshold"]
    cost = train_thr(client, ds, {"method": "cost", "fn_cost": 10, "positive_class": "1"}, name="cout")["threshold"]
    manual = train_thr(client, ds, {"method": "manual", "value": 0.7, "positive_class": "0"}, name="main",
                       algo="logistic_regression")["threshold"]
    assert cost["value"] <= f1["value"]                       # un cas raté coûte cher : seuil plus bas
    assert manual["value"] == 0.7 and manual["positive_class"] == "0"
    # pondération par poids d'exemples + seuil : les poids suivent les découpes
    gb = train_thr(client, ds, {"method": "f1", "positive_class": "1"}, name="gb", algo="gradient_boosting",
                   balance_classes=True)
    assert gb["threshold"]["value"] > 0


def test_threshold_chosen_without_looking_at_test_rows(client):
    df, d = sales_df()
    df["vente_forte"] = np.where(df["ventes"] > 150, "oui", "non")
    df = df.drop(columns=["ventes"])
    t = pd.to_datetime(df["date_vente"], format="%d/%m/%Y")
    flipped = df.copy()
    recent = t >= t.quantile(0.85)                     # dans la future période de test (25 % les plus récents)
    flipped.loc[recent, "vente_forte"] = np.where(df.loc[recent, "vente_forte"] == "oui", "non", "oui")
    split = {"method": "chronological", "time_column": "date_vente"}
    vals = []
    for i, data in enumerate((df, flipped)):
        ds = upload(client, data, name=f"v{i}.csv")
        card = train_thr(client, ds, {"method": "f1", "positive_class": "oui"}, name=f"t{i}",
                         target="vente_forte", split=split, test_size=0.25)
        vals.append((card["threshold"]["value"], card["threshold"]["curve"]))
    assert vals[0] == vals[1]                          # le test change, le seuil non


def test_threshold_refused_before_the_job(client):
    ds = upload(client)
    def err(thr, **kw):
        r = post_thr(client, ds, thr, **kw)
        assert r.status_code == 400, r.text
        return r.json()["detail"]
    assert "classification" in err({"method": "f1"}, task="regression", target="income")
    assert "inconnue" in err({"method": "f1", "positive_class": "peut-être"})
    assert "entre" in err({"method": "manual", "value": 1.5})
    assert "nombre attendu" in err({"method": "manual"})
    assert "rappel" in err({"method": "recall", "min_recall": 0})
    assert "coût" in err({"method": "cost", "fn_cost": -1})
    assert "'manual'" in err({"method": "magique"})
    multi = messy_df()
    multi["churn"] = np.random.default_rng(1).choice(["a", "b", "c"], len(multi))
    ds3 = upload(client, multi, name="multi.csv")
    r = post_thr(client, ds3, {"method": "f1"})
    assert r.status_code == 400 and "deux classes" in r.json()["detail"]
    rare = messy_df().dropna(subset=["churn"])
    rare["churn"] = "non"
    rare.iloc[:3, rare.columns.get_loc("churn")] = "oui"
    ds4 = upload(client, rare, name="rare.csv")
    r = post_thr(client, ds4, {"method": "f1"})
    assert r.status_code == 400 and "au moins 4" in r.json()["detail"]
    r = post_thr(client, ds, None)                          # sans seuil : comportement inchangé
    assert wait_job(client, r.json()["job_id"])["status"] == "done"
    assert client.get("/models/seuil/1").json()["threshold"] is None


def test_threshold_model_export_import_and_cross_validation(client):
    df = messy_df()
    ds = upload(client, df)
    card = train_thr(client, ds, {"method": "manual", "value": 0.2})
    train_ok(client, ds, name="standard")
    data = client.get(f"/models/seuil/{card['version']}/export").content
    r = do_import(client, data, name="copie")
    assert r.status_code == 201, r.text
    rows = rows_of(df, 20)
    a = client.post("/predict/seuil/1", json={"rows": rows}).json()
    b = client.post("/predict/copie/1", json={"rows": rows}).json()
    assert a["predictions"] == b["predictions"] and client.get("/models/copie/1").json()["threshold"]["value"] == 0.2
    res = cv_compare(client, ["seuil/1", "standard/1"], cv=3)
    acc = {x["name"]: x["metrics"]["accuracy"]["mean"] for x in res["results"]}
    assert acc["seuil"] != acc["standard"]                  # le seuil bas change les réponses


def test_import_refuses_broken_threshold(client):
    import transfer
    good = {"algorithm": "rf", "target": "y", "task": "classification", "metrics": {},
            "features": [{"name": "a", "type": "numeric", "min": 0, "max": 1, "median": 0.5}]}
    assert transfer.validate_card({**good, "threshold": None}) == []
    assert transfer.validate_card({**good, "threshold": {"value": 0.3, "positive_class": "oui"}}) == []
    assert transfer.validate_card({**good, "threshold": {"value": 3, "positive_class": "oui"}})
    assert transfer.validate_card({**good, "threshold": "0.3"})


def test_dataset_info_lists_target_classes(client):
    ds = upload(client)
    info = client.get(f"/datasets/{ds}", params={"target": "churn"}).json()
    assert {c["value"] for c in info["target_classes"]} == {"oui", "non"}
    assert sum(c["count"] for c in info["target_classes"]) == 395
    assert "target_classes" not in client.get(f"/datasets/{ds}", params={"target": "income"}).json()


def test_range_warning_uses_french_decimals():
    from validation import _fr
    assert _fr(9.41) == "9,41" and _fr(38.0) == "38" and _fr(-0.5) == "-0,5"


# ---------- expliquer une prédiction ----------
def explain_row(client, model, row):
    return client.post(f"/explain/{model}", json={"row": row})


def total(res):
    return res["baseline"]["value"] + sum(c["contribution"] for c in res["contributions"])


def test_explain_regression_adds_up_and_finds_the_driver(client):
    rng = np.random.default_rng(5)
    n = 400
    df = pd.DataFrame({"surface": rng.uniform(20, 200, n), "bruit": rng.normal(0, 1, n),
                       "ville": rng.choice(["Lyon", "Brest", None], n)})
    df["prix"] = 3000 * df["surface"] + np.where(df["ville"] == "Lyon", 50000, 0) + rng.normal(0, 2000, n)
    df.loc[rng.choice(n, 20, replace=False), "surface"] = np.nan
    ds = upload(client, df, name="prix.csv", sep=";", decimal=",")
    r = client.post("/train", json={"dataset_id": ds, "target": "prix", "algorithm": "ridge",
                                    "task": "regression", "model_name": "prix", "params": {}})
    assert wait_job(client, r.json()["job_id"])["status"] == "done"
    res = explain_row(client, "prix/1", {"surface": "150,5", "bruit": "0", "ville": "Brest"})
    assert res.status_code == 200, res.text
    res = res.json()
    assert res["output"] == {"kind": "value"} and res["method"] == "exact"
    pred = client.post("/predict/prix/1", json={"rows": [{"surface": "150,5", "bruit": "0", "ville": "Brest"}]}).json()
    assert abs(res["value"] - pred["predictions"][0]) < 1e-6 and abs(total(res) - res["value"]) < 1e-6
    c = {i["name"]: i for i in res["contributions"]}
    assert res["contributions"][0]["name"] == "surface" and c["surface"]["contribution"] > 100000
    assert c["surface"]["value"] == "150,5"
    lyon_typical = c["ville"]["baseline"] == "Lyon"           # cas type : la ville la plus fréquente
    assert (c["ville"]["contribution"] < -20000) if lyon_typical else (c["ville"]["contribution"] == 0)
    assert abs(c["bruit"]["contribution"]) < 0.05 * c["surface"]["contribution"]
    # ligne au cas type : rien à expliquer
    same = explain_row(client, "prix/1", {"surface": c["surface"]["baseline"], "bruit": c["bruit"]["baseline"],
                                         "ville": c["ville"]["baseline"]}).json()
    assert all(abs(i["contribution"]) < 1e-6 for i in same["contributions"])


def test_explain_classification_empty_values_and_threshold(client):
    df = messy_df()
    ds = upload(client, df)
    train_ok(client, ds, name="cl")
    row = {"age": "75", "income": "", "city": "Tokyo", "flag": "True"}         # vide et ville inconnue
    res = explain_row(client, "cl/1", row).json()
    assert res["output"]["kind"] == "probability" and res["output"]["class"] == res["prediction"]
    assert abs(total(res) - res["value"]) < 1e-9 and 0 <= res["value"] <= 1
    assert any("Tokyo" in w for w in res["warnings"])
    assert next(i for i in res["contributions"] if i["name"] == "income")["value"] is None
    card = train_thr(client, ds, {"method": "manual", "value": 0.2}, name="clseuil")
    res = explain_row(client, f"clseuil/{card['version']}", {"age": "20", "income": "", "city": "Lyon", "flag": "False"}).json()
    assert res["output"]["class"] == "oui"                     # la classe surveillée, même si « non » est prédit


def test_explain_many_columns_dates_and_errors(client):
    rng = np.random.default_rng(2)
    n = 300
    df = pd.DataFrame({f"x{i}": rng.normal(0, 1, n) for i in range(14)})
    df["jour"] = pd.Series(pd.to_datetime("2024-01-01") + pd.to_timedelta(rng.integers(0, 365, n), unit="D")).dt.strftime("%d/%m/%Y")
    df["y"] = np.where(df["x0"] + df["x1"] > 0, "a", "b")
    ds = upload(client, df, name="large.csv")
    r = client.post("/train", json={"dataset_id": ds, "target": "y", "algorithm": "random_forest",
                                    "task": "classification", "model_name": "large", "params": {"n_estimators": 30}})
    assert wait_job(client, r.json()["job_id"])["status"] == "done"
    row = {**{f"x{i}": "0,5" for i in range(14)}, "jour": "15/06/2024"}
    res = explain_row(client, "large/1", row).json()
    assert res["method"] == "sampled" and abs(total(res) - res["value"]) < 1e-9
    assert {res["contributions"][0]["name"], res["contributions"][1]["name"]} == {"x0", "x1"}
    jour = next(i for i in res["contributions"] if i["name"] == "jour")
    assert jour["baseline"].count("-") == 2                  # milieu de la période, date ISO
    assert explain_row(client, "inconnu/1", row).status_code == 404
    bad = explain_row(client, "large/1", {**row, "x3": "abc"})
    assert bad.status_code == 400 and "nombre" in bad.json()["detail"]
    assert client.post("/explain/large/1", json={}).status_code == 422


def test_baseline_row_from_card():
    import explain
    card = {"features": [{"name": "n", "type": "numeric", "min": 0, "max": 10, "median": 4.0},
                         {"name": "d", "type": "date", "min": "2024-01-01", "max": "2024-01-31"},
                         {"name": "c", "type": "categorical", "values": ["b", "a"]},
                         {"name": "v", "type": "categorical", "values": []}]}
    assert explain.baseline_row(card) == {"n": 4.0, "d": "2024-01-16", "c": "b", "v": None}


# ---------- dérive des données ----------
def predict_csv(client, model, df, sep=",", decimal="."):
    data = df.to_csv(index=False, sep=sep, decimal=decimal).encode("utf-8")
    r = client.post(f"/predict-csv/{model}", files={"file": ("p.csv", data)})
    assert r.status_code == 200, r.text
    return r.json()


def by_name(drift):
    return {c["name"]: c for c in drift["columns"]}


def test_drift_stable_then_shifted(client):
    ds = upload(client)
    train_ok(client, ds, name="d")
    card = client.get("/models/d/1").json()
    assert set(card["distribution"]) == {"age", "income", "city", "flag"}
    assert len(card["distribution"]["age"]["props"]) == len(card["distribution"]["age"]["edges"]) + 1
    same = messy_df(n=300, seed=9).drop(columns=["churn"])
    res = predict_csv(client, "d/1", same, sep=";", decimal=",")
    assert res["drift"]["method"] == "psi" and len(res["rows"]) == 300
    assert all(c["level"] == "stable" for c in res["drift"]["columns"]), res["drift"]
    moved = same.copy()
    moved["age"] = moved["age"] + 30                                   # population plus âgée
    moved["city"] = np.where(np.random.default_rng(0).random(300) < 0.7, "Paris", moved["city"])
    moved.loc[:150, "income"] = np.nan                                 # moitié de vides
    res = predict_csv(client, "d/1", moved)
    cols = by_name(res["drift"])
    assert cols["age"]["level"] == "forte" and "médiane" in cols["age"]["detail"]
    assert cols["city"]["level"] == "forte" and "« Paris »" in cols["city"]["detail"]
    assert cols["income"]["level"] == "forte" and "vides : 50 %" in cols["income"]["detail"]
    assert cols["flag"]["level"] == "stable"
    assert res["drift"]["columns"][-1]["name"] == "flag"              # les plus fortes d'abord


def test_drift_small_file_old_model_and_dates(client):
    import storage, json as js
    ds = upload(client)
    train_ok(client, ds, name="vieux")
    few = predict_csv(client, "vieux/1", messy_df(n=400, seed=4).drop(columns=["churn"]).head(10))
    assert "au moins 30" in few["drift"]["skipped"] and len(few["rows"]) == 10
    p = storage.MODELS / "vieux" / "v1" / "card.json"                  # modèle d'avant la fonction
    card = js.loads(p.read_text(encoding="utf-8"))
    card.pop("distribution")
    storage.replace_card("vieux", 1, card)
    old = messy_df(n=200, seed=4).drop(columns=["churn"])
    old["age"] = old["age"] * 3
    res = predict_csv(client, "vieux/1", old)
    assert res["drift"]["method"] == "plage"
    assert by_name(res["drift"])["age"]["level"] == "forte" and "hors de la plage" in by_name(res["drift"])["age"]["detail"]
    card["distribution"] = {"age": {"type": "numeric", "edges": "abîmé"}, "city": 3}   # fiche abîmée
    storage.replace_card("vieux", 1, card)
    assert by_name(predict_csv(client, "vieux/1", old)["drift"])["age"]["level"] == "forte"
    df, _ = sales_df()
    dsv = upload(client, df, name="v.csv", sep=";", decimal=",")
    r = client.post("/train", json={"dataset_id": dsv, "target": "ventes", "algorithm": "ridge",
                                    "task": "regression", "model_name": "ventes", "params": {}})
    assert wait_job(client, r.json()["job_id"])["status"] == "done"
    futur = df.drop(columns=["ventes"]).head(100).copy()
    futur["date_vente"] = pd.Series(pd.to_datetime("2027-03-01") + pd.to_timedelta(np.arange(100), unit="D")).dt.strftime("%d/%m/%Y")
    col = by_name(predict_csv(client, "ventes/1", futur, sep=";")["drift"])["date_vente"]
    assert col["level"] == "forte" and "100 % des dates après la période apprise" in col["detail"]


# ---------- gradient boosting rapide ----------
def test_hist_gradient_boosting_keeps_missing_values(client):
    import storage
    df = messy_df()
    df.loc[df["churn"] == "oui", "income"] = np.nan          # le vide est ici une information
    ds = upload(client, df, sep=";", decimal=",")
    res = train_ok(client, ds, name="hgb", algo="hist_gradient_boosting", params={"max_iter": "50", "max_depth": ""})
    card = client.get(f"/models/hgb/{res['version']}").json()
    assert card["params"]["max_iter"] == 50 and card["params"]["max_depth"] is None
    assert card["metrics"]["accuracy"] > 0.95                 # les vides d'income suffisent presque
    pipe = storage.load_pipeline("hgb", 1)
    assert dict((n, t) for n, t, _ in pipe.named_steps["pre"].transformers)["num"] == "passthrough"
    r = client.post("/predict/hgb/1", json={"rows": [{"age": "40", "income": "", "city": "Lyon", "flag": "True"}]})
    assert r.status_code == 200 and r.json()["predictions"] == ["oui"]
    assert explain_row(client, "hgb/1", {"age": "40", "income": "", "city": "Lyon", "flag": "True"}).status_code == 200


def test_hist_gradient_boosting_options_and_regression(client):
    ds = upload(client)
    r = client.post("/train", json={"dataset_id": ds, "target": "churn", "algorithm": "hist_gradient_boosting",
                                    "task": "classification", "model_name": "hgb2", "params": {},
                                    "balance_classes": True, "search": {"n_iter": 5, "cv": 3},
                                    "threshold": {"method": "f1"}})
    job = wait_job(client, r.json()["job_id"]); assert job["status"] == "done", job["error"]
    card = client.get("/models/hgb2/1").json()
    assert card["search"]["n_iter"] == 5 and card["threshold"]["value"] > 0
    assert set(card["search"]["best_params"]) <= {"max_iter", "learning_rate", "max_leaf_nodes", "l2_regularization"}
    df, _ = sales_df()
    dsv = upload(client, df, name="v.csv", sep=";", decimal=",")
    r = client.post("/train", json={"dataset_id": dsv, "target": "ventes", "algorithm": "hist_gradient_boosting",
                                    "task": "regression", "model_name": "hgbr", "params": {}})
    job = wait_job(client, r.json()["job_id"]); assert job["status"] == "done", job["error"]
    assert client.get("/models/hgbr/1").json()["metrics"]["r2"] > 0.8      # dates gardées sans remplacement
    res = cv_compare(client, ["hgb2/1"], cv=3)
    assert res["results"][0]["metrics"]["accuracy"]["mean"] > 0.7
    algos = {a["id"]: a for a in client.get("/algorithms", params={"task": "classification"}).json()}
    assert algos["hist_gradient_boosting"]["balance"] is True
    r = client.post("/train", json={"dataset_id": ds, "target": "churn", "algorithm": "hist_gradient_boosting",
                                    "task": "classification", "model_name": "x", "params": {"max_leaf_nodes": "abc"}})
    assert r.status_code == 400


# ---------- choix automatique de l'algorithme ----------
def test_auto_selection_classification(client):
    ds = upload(client, messy_df(), sep=";", decimal=",")
    r = client.post("/train", json={"dataset_id": ds, "target": "churn", "algorithm": "auto",
                                    "task": "classification", "model_name": "auto", "params": {"n_estimators": "x"},
                                    "auto": {"cv": 3}})
    assert r.status_code == 202, r.text                      # les paramètres manuels sont ignorés
    job = wait_job(client, r.json()["job_id"], timeout=120); assert job["status"] == "done", job["error"]
    card = client.get("/models/auto/1").json()
    sel = card["auto_selection"]
    assert sel["scoring"] == "f1_weighted" and sel["cv"] == 3
    assert card["algorithm"] == sel["chosen"] == sel["results"][0]["algorithm"] == job["result"]["algorithm"]
    means = [x["mean"] for x in sel["results"] if "mean" in x]
    assert means == sorted(means, reverse=True) and len(means) == 7
    assert card["params"].get("n_estimators", 100) == 100                    # réglages par défaut du gagnant
    # le jeu de test n'a pas servi : les scores viennent de n_train lignes
    assert card["n_test"] > 0 and card["metrics"]["accuracy"] > 0.5


def test_auto_selection_options_and_errors(client):
    ds = upload(client, messy_df(), sep=";", decimal=",")
    base = {"dataset_id": ds, "target": "churn", "algorithm": "auto", "task": "classification", "model_name": "a2"}
    # pondération : les algorithmes qui ne la gèrent pas sont écartés (liste par défaut) ou refusés (liste choisie)
    r = client.post("/train", json={**base, "balance_classes": True, "threshold": {"method": "f1"},
                                    "search": {"n_iter": 5, "cv": 3}, "auto": {"cv": 3}})
    job = wait_job(client, r.json()["job_id"], timeout=180); assert job["status"] == "done", job["error"]
    card = client.get("/models/a2/1").json()
    assert {x["algorithm"] for x in card["auto_selection"]["results"] if "skipped" in x} == {"knn"}
    assert card["auto_selection"]["scoring"] == "balanced_accuracy" and card["balance_classes"]
    assert card["search"]["n_iter"] == 5 and card["threshold"]["value"] > 0
    for bad, msg in ((({"algorithms": ["knn", "svm"]}, True), "Pondération"),
                     (({"algorithms": ["ridge", "svm"]}, False), "indisponible"),
                     (({"algorithms": ["svm"]}, False), "au moins 2"),
                     (({"cv": 20}, False), "entre 3 et 10")):
        (cfg, bal) = bad
        r = client.post("/train", json={**base, "auto": cfg, "balance_classes": bal})
        assert r.status_code == 400 and msg in r.json()["detail"], (cfg, r.json())
    # régression, liste choisie, critère d'erreur (plus petit = meilleur)
    df, _ = sales_df()
    dsv = upload(client, df, name="v.csv", sep=";", decimal=",")
    r = client.post("/train", json={"dataset_id": dsv, "target": "ventes", "algorithm": "auto", "task": "regression",
                                    "model_name": "a3", "auto": {"algorithms": ["ridge", "random_forest"], "cv": 3,
                                                                  "scoring": "neg_mean_absolute_error"}})
    job = wait_job(client, r.json()["job_id"], timeout=120); assert job["status"] == "done", job["error"]
    sel = client.get("/models/a3/1").json()["auto_selection"]
    assert [x["algorithm"] for x in sel["results"]] == sorted(["ridge", "random_forest"],
                                                              key=lambda a: {x["algorithm"]: x["mean"] for x in sel["results"]}[a])
    assert all(x["mean"] > 0 for x in sel["results"])        # erreurs affichées en positif


# ---------- version promue ----------
def test_promote_version(client):
    ds = upload(client)
    for _ in range(3):
        assert wait_job(client, train(client, ds, "churn", name="prom").json()["job_id"])["status"] == "done"
    assert not any(c["promoted"] for c in client.get("/models").json())
    r = client.post("/models/prom/2/promote")
    assert r.status_code == 200 and r.json() == {"name": "prom", "promoted": 2}
    flags = {c["version"]: c["promoted"] for c in client.get("/models").json()}
    assert flags == {1: False, 2: True, 3: False}
    assert client.get("/models/prom/2").json()["promoted"] is True
    assert client.get("/models/prom/3").json()["promoted"] is False
    assert client.post("/models/prom/3/promote").json()["promoted"] == 3       # une seule à la fois
    assert [c["version"] for c in client.get("/models").json() if c["promoted"]] == [3]
    # renommer garde la promotion ; l'export ne l'emporte pas
    client.patch("/models/prom", json={"new_name": "prom2"})
    assert client.get("/models/prom2/3").json()["promoted"] is True
    import io, json, zipfile
    z = zipfile.ZipFile(io.BytesIO(client.get("/models/prom2/3/export").content))
    assert "promoted" not in json.loads(z.read("card.json"))
    # supprimer la version promue retire la promotion ; une nouvelle v3 n'existe jamais (numéros jamais réutilisés)
    assert client.delete("/models/prom2/3").status_code == 204
    assert not any(c["promoted"] for c in client.get("/models").json())
    assert wait_job(client, train(client, ds, "churn", name="prom2").json()["job_id"])["result"]["version"] == 4
    assert not client.get("/models/prom2/4").json()["promoted"]
    # retirer la promotion, erreurs
    client.post("/models/prom2/4/promote")
    assert client.post("/models/prom2/unpromote").status_code == 200
    assert not client.get("/models/prom2/4").json()["promoted"]
    assert client.post("/models/prom2/9/promote").status_code == 404
    assert client.post("/models/inconnu/1/promote").status_code == 404
    assert client.post("/models/inconnu/unpromote").status_code == 404
    client.post("/models/prom2/4/promote")
    assert client.delete("/models/prom2").status_code == 200
    assert not (storage_models() / "prom2" / ".promoted").exists()


def storage_models():
    import storage
    return storage.MODELS


# ---------- réentraîner sur de nouvelles données ----------
def test_retrain_on_new_dataset_keeps_settings(client):
    ds = upload(client, messy_df(seed=0), sep=";", decimal=",")
    r = client.post("/train", json={"dataset_id": ds, "target": "churn", "algorithm": "gradient_boosting",
                                    "task": "classification", "model_name": "re", "exclude_columns": ["flag"],
                                    "params": {"n_estimators": "30", "max_depth": "2"}, "test_size": 0.3,
                                    "balance_classes": True, "search": {"n_iter": 5, "cv": 3},
                                    "threshold": {"method": "recall", "min_recall": 0.8}})
    assert wait_job(client, r.json()["job_id"], timeout=120)["status"] == "done"
    v1 = client.get("/models/re/1").json()
    # nouvelles lignes, une colonne en plus, colonnes dans un autre ordre
    new = messy_df(n=300, seed=5).assign(nouvelle=1.5)
    new = new[list(reversed(new.columns))]
    ds2 = upload(client, new, name="nouveaux.csv")
    r = client.post("/models/re/1/retrain", json={"dataset_id": ds2})
    assert r.status_code == 202, r.text
    job = wait_job(client, r.json()["job_id"], timeout=120); assert job["status"] == "done", job["error"]
    assert job["result"]["version"] == 2
    v2 = client.get("/models/re/2").json()
    assert v2["retrained_from"] == {"name": "re", "version": 1, "dataset": ds}
    assert v2["dataset"] == ds2 and v2["algorithm"] == "gradient_boosting"
    assert v2["params"] == v1["params"] and v2["search"] is None           # paramètres retenus, pas de nouvelle recherche
    assert v2["test_size"] == 0.3 and v2["balance_classes"] is True
    assert v2["threshold"]["method"] == "recall" and v2["threshold"]["min_recall"] == 0.8
    assert {f["name"] for f in v2["features"]} == {f["name"] for f in v1["features"]}
    assert {"flag", "nouvelle"} <= {c["name"] for c in v2["ignored_columns"]}
    # relance possible du job : la demande est gardée
    assert job["meta"]["request"]["retrained_from"]["version"] == 1


def test_retrain_chronological_and_errors(client):
    df, _ = sales_df()
    ds = upload(client, df, name="v.csv", sep=";", decimal=",")
    r = client.post("/train", json={"dataset_id": ds, "target": "ventes", "algorithm": "random_forest",
                                    "task": "regression", "model_name": "vr", "params": {"n_estimators": "20"},
                                    "split": {"method": "chronological", "time_column": "date_vente"}})
    assert wait_job(client, r.json()["job_id"])["status"] == "done"
    df2, _ = sales_df(seed=12)
    ds2 = upload(client, df2, name="v2.csv")
    job = wait_job(client, client.post("/models/vr/1/retrain", json={"dataset_id": ds2}).json()["job_id"])
    assert job["status"] == "done", job["error"]
    card = client.get("/models/vr/2").json()
    assert card["split"]["method"] == "chronological" and card["params"]["n_estimators"] == 20
    # colonnes manquantes, cible absente, modèle ou dataset inconnu : 400 / 404 avant tout job
    ds3 = upload(client, df2.drop(columns=["magasin"]), name="v3.csv")
    r = client.post("/models/vr/1/retrain", json={"dataset_id": ds3})
    assert r.status_code == 400 and "magasin" in r.json()["detail"]
    ds4 = upload(client, df2.drop(columns=["ventes"]), name="v4.csv")
    r = client.post("/models/vr/1/retrain", json={"dataset_id": ds4})
    assert r.status_code == 400 and "ventes" in r.json()["detail"]
    ds5 = upload(client, df2.drop(columns=["date_vente"]), name="v5.csv")
    assert client.post("/models/vr/1/retrain", json={"dataset_id": ds5}).status_code == 400
    assert client.post("/models/vr/9/retrain", json={"dataset_id": ds2}).status_code == 404
    assert client.post("/models/vr/1/retrain", json={"dataset_id": "inconnu"}).status_code == 404


# ---------- rapport imprimable ----------
def test_report_html(client):
    import json, report, storage
    df = messy_df()
    df["fuite"] = np.where(df["churn"] == "oui", "A<b>", "B")              # fuite, avec du HTML à échapper
    ds = upload(client, df, sep=";", decimal=",")
    r = client.post("/train", json={"dataset_id": ds, "target": "churn", "algorithm": "auto", "task": "classification",
                                    "model_name": "rap", "auto": {"algorithms": ["random_forest", "decision_tree"], "cv": 3},
                                    "threshold": {"method": "f1"}})
    assert wait_job(client, r.json()["job_id"], timeout=120)["status"] == "done"
    client.post("/models/rap/1/promote")
    r = client.get("/models/rap/1/report")
    assert r.status_code == 200 and r.headers["content-type"].startswith("text/html")
    page = r.text
    assert page.startswith("<!DOCTYPE html>") and "Rapport — rap v1" in page
    for part in ("Identité", "Résultats sur le jeu de test", "Matrice de confusion", "Seuil de décision",
                 "Importance des variables", "Choix automatique", "Colonnes utilisées", "Limites et points",
                 "version promue", "fuite"):
        assert part in page, part
    assert "A<b>" not in page and "A&lt;b&gt;" in page                         # valeurs échappées
    assert "donne presque la réponse" in page                                   # la fuite est signalée
    assert "nan" not in page.lower().replace("nantes", "")
    # régression, chronologique ; vieille fiche minimale ; inconnue
    dfv, _ = sales_df()
    dsv = upload(client, dfv, name="v.csv", sep=";", decimal=",")
    r = client.post("/train", json={"dataset_id": dsv, "target": "ventes", "algorithm": "ridge", "task": "regression",
                                    "model_name": "rapv", "split": {"method": "chronological", "time_column": "date_vente"}})
    assert wait_job(client, r.json()["job_id"])["status"] == "done"
    page = client.get("/models/rapv/1/report").text
    assert "R²" in page and "Découpage chronologique" in page and "Matrice" not in page
    old = {"name": "vieux", "version": 1, "algorithm": "knn", "task": "classification", "target": "y",
           "metrics": {"accuracy": 0.6, "majority_baseline": 0.58}, "features": [], "created_at": "2025-01-01T00:00:00"}
    page = report.render(old)
    assert "dépasse à peine" in page and "antérieur à l'alerte de dérive" in page
    assert client.get("/models/rap/9/report").status_code == 404
    assert report.num(0.935) == "0,935" and report.num(53674.5) == "53 674" and report.num(None) == "—"


# ---------- API simple ----------
def test_simple_api_uses_promoted_or_latest(client):
    ds = upload(client)
    for _ in range(2):
        assert wait_job(client, train(client, ds, "churn", name="api").json()["job_id"])["status"] == "done"
    info = client.get("/models/api").json()
    assert info["version"] == 2 and info["promoted"] is False and info["task"] == "classification"
    assert set(info["classes"]) == {"oui", "non"}
    assert {c["name"] for c in info["columns"]} == set(info["example"]["row"])
    # l'exemple fourni marche tel quel
    r = client.post("/predict/api", json=info["example"])
    assert r.status_code == 200, r.text
    out = r.json()
    assert out["version"] == 2 and out["prediction"] in ("oui", "non")
    assert abs(sum(out["probabilities"].values()) - 1) < 1e-6 and "predictions" not in out
    client.post("/models/api/1/promote")
    rows = [{"age": "52,5", "income": "", "city": "Lyon", "flag": "True"}, {"age": 30, "city": "Atlantis", "flag": False}]
    out = client.post("/predict/api", json={"rows": rows}).json()
    assert out["version"] == 1 and len(out["predictions"]) == 2 and len(out["probabilities"]) == 2
    assert any("Atlantis" in w for w in out["warnings"])                    # catégorie inconnue : avertissement
    assert client.post("/predict/api?version=2", json={"rows": rows}).json()["version"] == 2
    assert client.get("/models/api", params={"version": 2}).json()["version"] == 2


def test_simple_api_errors(client):
    import main
    ds = upload(client)
    assert wait_job(client, train(client, ds, "churn", name="api").json()["job_id"])["status"] == "done"
    row = client.get("/models/api").json()["example"]["row"]
    for body, msg in (({}, "soit"), ({"row": row, "rows": [row]}, "soit"), ({"rows": []}, "vide"),
                      ({"row": {"age": "abc"}}, "")):
        r = client.post("/predict/api", json=body)
        assert r.status_code == 400 and msg in r.json()["detail"], (body, r.json())
    main.API_MAX_ROWS, old = 2, main.API_MAX_ROWS
    try:
        r = client.post("/predict/api", json={"rows": [row] * 3})
        assert r.status_code == 400 and "Trop de lignes" in r.json()["detail"]
    finally:
        main.API_MAX_ROWS = old
    assert client.post("/predict/inconnu", json={"row": row}).status_code == 404
    assert client.get("/models/inconnu").status_code == 404
    assert client.post("/predict/api?version=7", json={"row": row}).status_code == 404
    client.delete("/models/api/1")                                    # dossier vide : modèle introuvable
    assert client.get("/models/api").status_code == 404


# ---------- texte libre en mots-clés ----------
def reviews_df(n=400, seed=3):
    """Avis clients : le texte annonce la résiliation ; un identifiant, des vides, accents et ponctuation."""
    rng = np.random.default_rng(seed)
    bad = ["Service client injoignable, je vais résilier !", "Trop cher, je pars à la concurrence.",
           "Facture erronée encore une fois... très déçu", "Panne réseau depuis 3 jours, inadmissible"]
    good = ["Très satisfait du service, rien à signaler.", "Conseiller efficace et aimable",
            "Bon rapport qualité prix, merci", "Installation rapide, tout fonctionne bien"]
    churn = rng.random(n) < 0.35
    texts = [f"{rng.choice(bad if c else good)} (réf {i})" for i, c in enumerate(churn)]
    noise = rng.random(n) < 0.08                                  # quelques avis trompeurs
    texts = [f"{rng.choice(good if c else bad)} (réf {i})" if z else t for i, (t, c, z) in enumerate(zip(texts, churn, noise))]
    df = pd.DataFrame({"client_id": [f"C{i:05d}" for i in range(n)], "age": rng.integers(18, 80, n),
                       "avis": texts, "churn": np.where(churn, "oui", "non")})
    df.loc[rng.choice(n, 25, replace=False), "avis"] = np.nan
    return df


def test_free_text_stays_off_by_default(client):
    ds = upload(client, reviews_df(), sep=";")
    cols = {c["name"]: c for c in client.get(f"/datasets/{ds}", params={"target": "churn"}).json()["columns"]}
    assert cols["avis"]["text_candidate"] is True and "texte libre" in cols["avis"]["auto_ignore"]
    assert cols["client_id"]["text_candidate"] is False and "identifiant" in cols["client_id"]["auto_ignore"]
    job = wait_job(client, train(client, ds, "churn", name="sans").json()["job_id"])
    card = client.get("/models/sans/1").json()
    assert [f["name"] for f in card["features"]] == ["age"]                    # comportement inchangé


def test_free_text_used_when_checked(client):
    import storage
    ds = upload(client, reviews_df(), sep=";")
    for algo in ("logistic_regression", "hist_gradient_boosting"):
        r = client.post("/train", json={"dataset_id": ds, "target": "churn", "algorithm": algo, "task": "classification",
                                        "model_name": f"txt-{algo}", "params": {}, "text_columns": ["avis"]})
        job = wait_job(client, r.json()["job_id"], timeout=120); assert job["status"] == "done", job["error"]
        card = client.get(f"/models/txt-{algo}/1").json()
        f = next(f for f in card["features"] if f["name"] == "avis")
        assert f["type"] == "text" and f["example"]
        assert card["metrics"]["accuracy"] > 0.8 > card["metrics"]["majority_baseline"]   # les mots aident nettement
        assert card["distribution"]["avis"]["type"] == "text"
        assert card["feature_importance"]["items"][0]["name"] == "avis"
    pipe = storage.load_pipeline("txt-logistic_regression", 1)
    vocab = pipe.named_steps["pre"].named_transformers_["text0"].named_steps["tfidf"].vocabulary_
    assert "resilier" in vocab and len(vocab) <= 500                          # accents retirés
    rows = [{"age": 40, "avis": "Je vais RÉSILIER, service injoignable"}, {"age": 40, "avis": "Très satisfait, merci"},
            {"age": 40, "avis": ""}, {"age": 40, "avis": "mots jamais vus zorglub"}]
    out = client.post("/predict/txt-logistic_regression/1", json={"rows": rows}).json()
    assert out["predictions"][:2] == ["oui", "non"]
    assert any("texte vide" in w for w in out["warnings"]) and not any("zorglub" in w for w in out["warnings"])
    r = client.post("/explain/txt-logistic_regression/1", json={"row": rows[0]})
    assert r.status_code == 200 and r.json()["contributions"][0]["name"] == "avis"
    assert client.get("/models/txt-logistic_regression/1/report").text.count("texte libre, lu en mots-clés") == 1
    # comparaison, choix automatique, réentraînement, export / import
    assert cv_compare(client, ["txt-logistic_regression/1", "txt-hist_gradient_boosting/1"], cv=3)["results"][0]["metrics"]["accuracy"]["mean"] > 0.8
    r = client.post("/train", json={"dataset_id": ds, "target": "churn", "algorithm": "auto", "task": "classification",
                                    "model_name": "txt-auto", "auto": {"algorithms": ["logistic_regression", "random_forest"], "cv": 3},
                                    "text_columns": ["avis"]})
    assert wait_job(client, r.json()["job_id"], timeout=120)["status"] == "done"
    ds2 = upload(client, reviews_df(seed=9), name="avis2.csv")
    job = wait_job(client, client.post("/models/txt-logistic_regression/1/retrain", json={"dataset_id": ds2}).json()["job_id"])
    assert job["status"] == "done", job["error"]
    assert client.get("/models/txt-logistic_regression/2").json()["features"][1]["type"] == "text"
    z = client.get("/models/txt-logistic_regression/1/export").content
    r = client.post("/models/import", files={"file": ("m.zip", z)}, data={"trusted": "true", "name": "txt-importe"})
    assert r.status_code == 201, r.text


def test_free_text_errors(client):
    df = reviews_df()
    df["vide_de_mots"] = "-"
    df.loc[0, "vide_de_mots"] = "?"
    ds = upload(client, df, sep=";")
    base = {"dataset_id": ds, "target": "churn", "algorithm": "random_forest", "task": "classification",
            "model_name": "e", "params": {}}
    for cols, extra, msg in ((["inconnue"], {}, "absente"), (["churn"], {}, "prédire"), (["age"], {}, "nombres"),
                             (["avis"], {"exclude_columns": ["avis"]}, "à la fois"), (["vide_de_mots"], {}, "aucun mot")):
        r = client.post("/train", json={**base, "text_columns": cols, **extra})
        assert r.status_code == 400 and msg in r.json()["detail"], (cols, r.json())


# ---------- régression logistique : C passé au modèle sous la forme alpha = 1/C ----------
def test_logistic_regression_uses_alpha_without_deprecation():
    import warnings
    import registry, trainer
    est, used = registry.build_estimator("logistic_regression", "classification", {"C": "4"})
    assert used["C"] == 4.0 and est.get_params()["alpha"] == 0.25 and est.get_params()["C"] == "deprecated"
    with pytest.raises(ValueError, match="strictement positif"):
        registry.build_estimator("logistic_regression", "classification", {"C": "0"})
    assert registry.model_search_space("logistic_regression")["alpha"] == [100.0, 10.0, 1.0, 0.1, 0.01]
    df = messy_df()
    with warnings.catch_warnings():
        warnings.filterwarnings("error", message=".*'C' was deprecated.*")
        _, card = trainer.train(df, "churn", "logistic_regression", {"C": "4"}, "classification", 0.2)
        assert card["params"]["C"] == 4.0
        _, card = trainer.train(df, "churn", "logistic_regression", {}, "classification", 0.2,
                                search={"n_iter": 5, "cv": 3})
    assert set(card["search"]["best_params"]) == {"C"} and card["search"]["best_params"]["C"] in (0.01, 0.1, 1.0, 10.0, 100.0)
    assert all(set(t["params"]) == {"C"} for t in card["search"]["top"])
    # même résultat qu'avec l'ancien C (sklearn le garantit : alpha = 1/C)
    est_old, _ = registry.build_estimator("logistic_regression", "classification", {"C": "1"})
    assert est_old.get_params()["alpha"] == 1.0


# ---------- lecture des CSV par morceaux ----------
def test_csv_read_in_chunks_matches_whole_file(client, monkeypatch):
    import storage
    df = messy_df(n=500)
    df["code"] = [str(i) if i < 300 else f"X{i}" for i in range(500)]     # nombres puis texte : redevient du texte
    data = df.to_csv(index=False, sep=";", decimal=",").encode("cp1252")
    whole = storage.read_csv_bytes(data)
    monkeypatch.setattr(storage, "CHUNK_ROWS", 64)
    parts = storage.read_csv_bytes(data)
    assert list(parts.columns) == list(whole.columns) and len(parts) == 500
    for c in whole.columns:
        assert parts[c].isna().tolist() == whole[c].isna().tolist(), c
        assert parts[c].dropna().astype(str).tolist() == whole[c].dropna().astype(str).tolist(), c
    assert parts["income"].dtype.kind == "f" and parts["code"].dropna().map(type).eq(str).all()
    assert parts["code"].dtype == whole["code"].dtype
    # envoi d'un fichier découpé en petits morceaux, puis entraînement et prédiction CSV
    ds = upload(client, df, sep=";", decimal=",", encoding="cp1252")
    assert client.get(f"/datasets/{ds}").json()["n_rows"] == 500
    assert wait_job(client, train(client, ds, "churn", name="morceaux").json()["job_id"])["status"] == "done"
    csv_bytes = df.drop(columns="churn").to_csv(index=False, sep=";", decimal=",").encode()
    r = client.post("/predict-csv/morceaux/1", files={"file": ("p.csv", csv_bytes)})
    assert r.status_code == 200 and len(r.json()["rows"]) == 500


def test_csv_errors_unchanged(client):
    for data in (b"", b"\n\n", b"   \n"):
        r = client.post("/datasets", files={"file": ("x.csv", data)})
        assert r.status_code == 400 and "illisible" in r.json()["detail"]


# ---------- cache des modèles chargés ----------
def test_model_cache(client, monkeypatch):
    import storage
    storage.forget_models()
    ds = upload(client)
    assert wait_job(client, train(client, ds, "churn", name="cache").json()["job_id"])["status"] == "done"
    row = {"age": 40, "income": 30000, "city": "Lyon", "flag": "True"}
    before = dict(storage.cache_stats)
    for _ in range(5):
        assert client.post("/predict/cache/1", json={"rows": [row]}).status_code == 200
    client.post("/predict/cache", json={"row": row})
    client.post("/explain/cache/1", json={"row": row})
    assert storage.cache_stats["loads"] - before["loads"] == 1 and storage.cache_stats["hits"] - before["hits"] == 6
    # fichier remplacé (même chemin) : relu
    import joblib, time
    path = storage.MODELS / "cache" / "v1" / "model.joblib"
    pipe = joblib.load(path); time.sleep(0.02); joblib.dump(pipe, path)
    client.post("/predict/cache/1", json={"rows": [row]})
    assert storage.cache_stats["loads"] - before["loads"] == 2
    # renommage puis nouveau modèle sous l'ancien nom : jamais l'ancien modèle servi
    client.patch("/models/cache", json={"new_name": "cache2"})
    assert not any("cache" + os.sep + "v1" in k[0] for k in storage._cache)
    assert client.post("/predict/cache2/1", json={"rows": [row]}).status_code == 200
    assert client.post("/predict/cache/1", json={"rows": [row]}).status_code == 404
    client.delete("/models/cache2/1")
    assert not storage._cache and client.post("/predict/cache2/1", json={"rows": [row]}).status_code == 404
    # taille limitée, et cache désactivable
    monkeypatch.setattr(storage, "MODEL_CACHE_SIZE", 1)
    for n in ("k1", "k2"):
        assert wait_job(client, train(client, ds, "churn", name=n).json()["job_id"])["status"] == "done"
        client.post(f"/predict/{n}/1", json={"rows": [row]})
    assert len(storage._cache) == 1
    monkeypatch.setattr(storage, "MODEL_CACHE_SIZE", 0)
    storage.forget_models()
    client.post("/predict/k1/1", json={"rows": [row]})
    assert not storage._cache


# ---------- un job vu terminé est déjà enregistré sur le disque ----------
def test_job_state_on_disk_before_visible(client, monkeypatch):
    """Cause de l'échec rare de test_finished_jobs_survive_restart : l'état « terminé » était visible
    avant d'être écrit ; un redémarrage à cet instant comptait le job comme interrompu."""
    import json, threading, time, jobs
    real_save = jobs._save

    def slow_save(job):                  # disque lent : élargit la fenêtre où l'erreur se produisait
        time.sleep(0.3)
        real_save(job)
    monkeypatch.setattr(jobs, "_save", slow_save)
    ds = upload(client)
    for name in ("lent1", "lent2"):
        job_id = train(client, ds, "churn", algo="decision_tree", name=name).json()["job_id"]
        seen = wait_job(client, job_id)
        on_disk = json.loads((jobs.jobs_dir() / f"{job_id}.json").read_text(encoding="utf-8"))
        assert seen["status"] == "done" and on_disk["status"] == "done" and on_disk["result"] == seen["result"]
    assert simulate_restart() == 0
    # écritures concurrentes du même job : la dernière visible est la dernière écrite
    job_id = train(client, ds, "churn", algo="decision_tree", name="lent3").json()["job_id"]
    threads = [threading.Thread(target=jobs.mark_retried, args=(job_id, f"x{i}")) for i in range(5)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    final = wait_job(client, job_id)
    on_disk = json.loads((jobs.jobs_dir() / f"{job_id}.json").read_text(encoding="utf-8"))
    assert on_disk["status"] == final["status"] == "done" and on_disk["retried_as"] == final["retried_as"]


# ---------- import d'un classeur Excel ----------
def make_xlsx(sheets: dict) -> bytes:
    """sheets : nom -> liste de lignes (la 1re = en-tête). Une liste vide donne une feuille vide."""
    import openpyxl
    wb = openpyxl.Workbook()
    wb.remove(wb.active)
    for name, rows in sheets.items():
        ws = wb.create_sheet(name)
        for row in rows:
            ws.append(row)
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def messy_rows(n=200):
    import datetime as dt
    df = messy_df(n=n)
    rows = [list(df.columns) + ["", "inscrit_le"]]          # colonne sans nom et vide : retirée
    for i, r in enumerate(df.itertuples(index=False)):
        vals = [None if (isinstance(v, float) and np.isnan(v)) else (v.item() if hasattr(v, "item") else v) for v in r]
        rows.append(vals + [None, dt.date(2024, 1, 1) + dt.timedelta(days=i)])
        if i % 50 == 10:
            rows.append([None] * (len(df.columns) + 2))     # ligne vide au milieu
    return rows


def test_excel_import_with_sheet_choice(client):
    data = make_xlsx({"Notes": [], "Clients": messy_rows(), "Résumé": [["total", "n"], [1, 2], [3, 4]]})
    files = lambda: {"file": ("Classeur Ventes.xlsx", data)}
    r = client.post("/datasets/excel-sheets", files=files())
    assert r.status_code == 200
    assert r.json()["sheets"] == [{"name": "Clients", "n_rows": 200, "n_cols": 10}, {"name": "Résumé", "n_rows": 2, "n_cols": 2}]
    r = client.post("/datasets", files=files())
    assert r.status_code == 400 and "plusieurs feuilles (Clients, Résumé)" in r.json()["detail"]
    r = client.post("/datasets", files=files(), params={"sheet": "Inconnue"})
    assert r.status_code == 400 and "introuvable" in r.json()["detail"]
    r = client.post("/datasets", files=files(), params={"sheet": "Notes"})      # feuille vide
    assert r.status_code == 400 and "introuvable ou vide" in r.json()["detail"]
    r = client.post("/datasets", files=files(), params={"sheet": "Clients"})
    assert r.status_code == 200 and r.json()["id"] == "classeur-ventes-clients"
    info = client.get("/datasets/classeur-ventes-clients", params={"target": "churn"}).json()
    kinds = {c["name"]: c["kind"] for c in info["columns"]}
    assert info["n_rows"] == 200 and "colonne_9" not in kinds and set(kinds) >= {"age", "income", "city", "flag", "churn", "inscrit_le"}
    assert kinds["inscrit_le"] == "date" and kinds["income"] == "numeric" and kinds["city"] == "categorical"
    raw = (storage_dir(client) / "datasets" / "classeur-ventes-clients.csv").read_text(encoding="utf-8")
    assert "2024-01-01" in raw and "00:00:00" not in raw
    job = wait_job(client, train(client, "classeur-ventes-clients", "churn", name="excel").json()["job_id"])
    assert job["status"] == "done", job["error"]
    # prédire depuis un classeur d'une seule feuille, sans choisir
    rows = messy_rows(60)
    target_i = rows[0].index("churn")
    one = make_xlsx({"A prédire": [[v for j, v in enumerate(r) if j != target_i] for r in rows]})
    r = client.post("/predict-csv/excel/1", files={"file": ("p.xlsx", one)})
    assert r.status_code == 200, r.text
    assert len(r.json()["rows"]) == 60


def test_excel_errors(client):
    one = make_xlsx({"Feuil1": messy_rows(60)})
    r = client.post("/datasets", files={"file": ("export.csv", one)})       # .xlsx renommé en .csv : reconnu
    assert r.status_code == 200 and r.json()["id"] == "export"
    r = client.post("/datasets", files={"file": ("vieux.xls", b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1" + b"\0" * 100)})
    assert r.status_code == 400 and ".xls" in r.json()["detail"] and ".xlsx" in r.json()["detail"]
    r = client.post("/datasets", files={"file": ("abime.xlsx", b"PK\x03\x04pas vraiment un zip")})
    assert r.status_code == 400 and "illisible" in r.json()["detail"]
    r = client.post("/datasets", files={"file": ("vide.xlsx", make_xlsx({"Feuil1": []}))})
    assert r.status_code == 400 and "vide" in r.json()["detail"]
    r = client.post("/datasets/excel-sheets", files={"file": ("a.csv", b"a,b\n1,2\n")})
    assert r.status_code == 400 and "pas un classeur" in r.json()["detail"]
    r = client.post("/datasets", files={"file": ("sans-entete.xlsx", make_xlsx({"F": [[None, None], [1, 2], [3, 4]]}))})
    assert r.status_code == 400
    assert not list((storage_dir(client) / "datasets").glob("vieux*")) and not list((storage_dir(client) / "datasets").glob("abime*"))


def storage_dir(client):
    import storage
    return storage.MODELS.parent


# ---------- historique des performances ----------
def test_model_history(client):
    ds = upload(client)
    for algo in ("decision_tree", "random_forest", "logistic_regression"):
        assert wait_job(client, train(client, ds, "churn", algo=algo, name="Suivi").json()["job_id"])["status"] == "done"
    client.post("/models/suivi/2/promote")
    h = client.get("/models/Suivi/history").json()
    assert h["name"] == "suivi" and h["metric"] == "accuracy" and h["comparable"] is True
    assert [v["version"] for v in h["versions"]] == [1, 2, 3]
    assert [v["algorithm"] for v in h["versions"]] == ["decision_tree", "random_forest", "logistic_regression"]
    scores = {v["version"]: v["score"] for v in h["versions"]}
    assert h["best_version"] == max(scores, key=scores.get)
    assert all(0 <= s <= 1 for s in scores.values()) and h["versions"][1]["promoted"] is True
    assert "même jeu de test" in h["note"]
    # réentraînement sur d'autres données : plus comparable ; version supprimée : absente
    df2 = messy_df(n=300, seed=5)
    ds2 = upload(client, df2, name="clients-mars.csv")
    r = client.post("/models/suivi/3/retrain", json={"dataset_id": ds2})
    assert wait_job(client, r.json()["job_id"])["status"] == "done"
    client.delete("/models/suivi/1")
    h = client.get("/models/suivi/history").json()
    assert [v["version"] for v in h["versions"]] == [2, 3, 4] and h["versions"][-1]["retrained_from"] == 3
    assert h["versions"][-1]["dataset"] == ds2 and h["comparable"] is False and "Comparer" in h["note"]
    # même nom, autre type de problème : pas de score commun
    assert wait_job(client, train(client, ds, "income", algo="ridge", task="regression", name="suivi").json()["job_id"])["status"] == "done"
    h = client.get("/models/suivi/history").json()
    assert h["metric"] is None and h["best_version"] is None and "type de problème" in h["note"]
    assert client.get("/models/inconnu/history").status_code == 404
    assert client.get("/models/suivi/2").status_code == 200              # la route de version marche toujours


# ---------- catégories très rares ----------
def test_rare_categories_reported_before_training(client):
    rng = np.random.default_rng(3)
    n = 300
    df = pd.DataFrame({
        "ville": rng.choice(["Paris", "Lyon", "Lille"], n).astype(object),
        "offre": rng.choice(["base", "plus"], n).astype(object),
        "age": rng.integers(18, 80, n),
        "churn": rng.choice(["oui", "non"], n).astype(object),
        "id": [f"X{i}" for i in range(n)],                       # identifiant : ignoré, jamais cité
    })
    df.loc[0:1, "ville"] = "Brest"                              # 2 lignes
    df.loc[2:4, "ville"] = " Nice "                             # 3 lignes (espaces : même catégorie)
    df.loc[5, "ville"] = np.nan
    df.loc[6:8, "churn"] = "peut-être"                          # classe rare de la cible
    df.loc[9, "ville"] = "Rennes"; df.loc[9, "churn"] = np.nan  # ligne sans cible : non comptée
    ds = upload(client, df, sep=";")
    info = client.get(f"/datasets/{ds}", params={"target": "churn"}).json()
    rare = info["rare"]
    assert rare["min_count"] == 5 and [c["name"] for c in rare["columns"]] == ["ville"]
    v = rare["columns"][0]
    assert v["categories"] == [{"value": "Brest", "count": 2}, {"value": "Nice", "count": 3}]
    assert v["n_rare"] == 2 and v["rows"] == 5 and v["n_categories"] == 5
    assert rare["target"] == {"min_count": 10, "classes": [{"value": "peut-être", "count": 3}], "n_rare": 1}
    # régression : pas de classes ; sans cible : toutes les lignes comptent (Rennes apparaît)
    info = client.get(f"/datasets/{ds}", params={"target": "age"}).json()
    assert info["rare"]["target"] is None
    info = client.get(f"/datasets/{ds}").json()
    assert {"value": "Rennes", "count": 1} in info["rare"]["columns"][0]["categories"]
    # rien n'est bloqué : l'entraînement se fait normalement
    assert wait_job(client, train(client, ds, "churn", name="rares").json()["job_id"])["status"] == "done"
    # jeu sans catégorie rare : rien à signaler
    ds2 = upload(client, messy_df(), name="propre.csv")
    assert client.get(f"/datasets/{ds2}", params={"target": "churn"}).json()["rare"] == {"min_count": 5, "columns": [], "target": None}


# ---------- base de données : import des fichiers d'avant ----------
def test_files_imported_into_database_without_touching_them(client, tmp_path):
    """Un dossier de stockage d'avant la base : fiches, compteurs, version promue et jobs sont recopiés en
    base au premier démarrage ; aucun fichier n'est modifié ; un second import ne duplique rien."""
    import hashlib, json, db, jobs, storage
    ds = upload(client)
    for name in ("ancien", "ancien", "autre"):
        train_ok(client, ds, name=name)
    client.post("/models/ancien/2/promote")
    client.delete("/models/autre/1")                                  # compteur d'« autre » : 2
    (storage.MODELS / "abime" / "v1").mkdir(parents=True)
    (storage.MODELS / "abime" / "v1" / "card.json").write_text("{pas du json", encoding="utf-8")
    # nouvelle installation : même dossier, base vide (comme une version d'avant la base)
    with storage._db().begin() as c:
        for t in (db.model_versions, db.model_names, db.jobs):
            c.execute(t.delete())
    with jobs._lock:
        jobs._jobs.clear()
    before = {p: hashlib.sha256(p.read_bytes()).hexdigest() for p in storage.MODELS.parent.rglob("*")
              if p.is_file() and not p.name.startswith("mlhub.db")}
    assert client.get("/models").json() == []                         # base vide : rien tant que pas importé
    done = db.import_files(storage.MODELS.parent)
    assert done["models"] == 2 and done["jobs"] >= 3
    assert db.import_files(storage.MODELS.parent) == {"models": 0, "jobs": 0}
    after = {p: hashlib.sha256(p.read_bytes()).hexdigest() for p in storage.MODELS.parent.rglob("*")
             if p.is_file() and not p.name.startswith("mlhub.db")}
    assert after == before                                            # aucun fichier modifié
    cards = client.get("/models").json()
    assert sorted((c["name"], c["version"], c["promoted"]) for c in cards) == [("ancien", 1, False), ("ancien", 2, True)]
    assert simulate_restart() == 0 and len(client.get("/jobs").json()) >= 3
    assert train_ok(client, ds, name="autre")["version"] == 2         # numéro jamais réutilisé
    assert train_ok(client, ds, name="ancien")["version"] == 3


def test_database_is_the_reference(client):
    import json, storage
    ds = upload(client)
    train_ok(client, ds, name="ref")
    p = storage.MODELS / "ref" / "v1" / "card.json"
    copy = json.loads(p.read_text(encoding="utf-8"))
    assert copy["name"] == "ref" and copy["version"] == 1 and "promoted" not in copy   # copie à jour
    p.unlink()                                                        # copie perdue : le modèle reste
    assert client.get("/models/ref/1").json()["target"] == "churn"
    r = client.post("/predict/ref/1", json={"rows": [{"age": 40, "income": 30000, "city": "Lyon", "flag": "True"}]})
    assert r.status_code == 200
    client.patch("/models/ref", json={"new_name": "ref2"})            # renommage : base et copies suivent
    assert client.get("/models/ref2/1").json()["name"] == "ref2" and client.get("/models/ref/1").status_code == 404
    assert (storage.MODELS / "ref2" / "v1" / "model.joblib").exists()


def test_database_url_and_sqlite_location(monkeypatch, tmp_path):
    import db
    monkeypatch.delenv("DATABASE_URL", raising=False)
    assert db.url_for(tmp_path).startswith("sqlite:///") and db.url_for(tmp_path).endswith("/mlhub.db")
    monkeypatch.setenv("DATABASE_URL", "postgresql+psycopg://u:secret@hote:5432/mlhub")
    assert db.url_for(tmp_path) == "postgresql+psycopg://u:secret@hote:5432/mlhub"
    assert "secret" not in db.describe(db.url_for(tmp_path))


def test_routes_under_api_v1_and_openapi_docs(client):
    from fastapi.testclient import TestClient
    from main import app
    raw = TestClient(app)
    assert raw.get("/api/v1/algorithms").status_code == 200
    assert raw.get("/api/v1/docs").status_code == 200
    spec = raw.get("/api/v1/openapi.json").json()
    assert "/api/v1/train" in spec["paths"]
    assert all(p.startswith("/api/v1/") for p in spec["paths"])


def test_legacy_paths_redirect_to_api_v1(client):
    from fastapi.testclient import TestClient
    from main import app
    raw = TestClient(app)
    r = raw.get("/algorithms?task=regression", follow_redirects=False)
    assert r.status_code == 308 and r.headers["location"] == "/api/v1/algorithms?task=regression"
    r = raw.post("/v1/predict/x", json={"row": {}}, follow_redirects=False)
    assert r.status_code == 308 and r.headers["location"] == "/api/v1/predict/x"
    # la redirection 308 garde la méthode et le corps : un ancien programme obtient la vraie réponse
    assert raw.post("/v1/predict/inconnu", json={"row": {"a": 1}}).status_code == 404
    assert raw.get("/algorithms", params={"task": "regression"}).json() == client.get(
        "/algorithms", params={"task": "regression"}).json()


def test_card_has_plot_data_classification(client):
    ds = upload(client)
    res = train_ok(client, ds, name="graphes")
    card = client.get(f"/models/{res['name']}/{res['version']}").json()
    pl = card["plots"]
    assert len(pl["roc"]) == 1 and pl["roc"][0]["label"] == "oui"      # binaire : la seconde classe
    roc = pl["roc"][0]
    assert abs(roc["auc"] - card["metrics"]["roc_auc"]) < 1e-3
    assert roc["points"][0] == [0.0, 0.0] and roc["points"][-1] == [1.0, 1.0] and len(roc["points"]) <= 60
    rec = [p[0] for p in pl["pr"][0]["points"]]
    assert rec == sorted(rec) and 0 < pl["pr"][0]["base_rate"] < 1
    html = client.get(f"/models/{res['name']}/{res['version']}/report").text
    assert "Courbes ROC" in html and "<svg" in html


def test_card_has_plot_data_regression(client):
    rng = np.random.default_rng(3)
    n = 1200
    df = pd.DataFrame({"x": rng.normal(size=n), "z": rng.normal(size=n)})
    df["y"] = 3 * df.x - df.z + rng.normal(0, 0.5, n)
    ds = upload(client, df, name="reg.csv")
    res = train_ok(client, ds, target="y", task="regression", algo="ridge", name="reg-graphes")
    card = client.get(f"/models/{res['name']}/{res['version']}").json()
    pl = card["plots"]
    assert len(pl["scatter"]) == 240 and pl["n_points"] == 240        # 20 % de test, sous la limite de 300
    r = pl["residuals"]
    assert sum(r["counts"]) == 240 and len(r["edges"]) == len(r["counts"]) + 1
    assert "Prédit contre réel" in client.get(f"/models/{res['name']}/{res['version']}/report").text


def test_plot_data_multiclass_and_old_cards(client):
    import plots
    from sklearn.linear_model import LogisticRegression
    rng = np.random.default_rng(0)
    X = pd.DataFrame({"a": rng.normal(size=300)})
    y = pd.Series(np.where(X.a < -0.5, "A", np.where(X.a < 0.5, "B", "C")))
    m = LogisticRegression().fit(X, y)
    pl = plots.compute(m, X, y, m.predict(X), "classification")
    assert [c["label"] for c in pl["roc"]] == ["A", "B", "C"]
    # modèle sans probabilités ou fiche ancienne : pas de graphiques, rien ne casse
    from sklearn.svm import LinearSVC
    assert plots.compute(LinearSVC().fit(X, y), X, y, None, "classification") is None
    import report
    assert report.plots_html({"task": "classification"}) == ""
