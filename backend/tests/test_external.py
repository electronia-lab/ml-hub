"""Import d'un modèle scikit-learn entraîné ailleurs (.joblib / .pkl)."""
import io
import json
import pickle

import joblib
from sklearn.compose import ColumnTransformer
from sklearn.impute import SimpleImputer
from sklearn.linear_model import LogisticRegression
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import OneHotEncoder

from test_api import messy_df, upload


def outside_pipeline():
    df = messy_df(300, seed=9).dropna(subset=["churn"])
    X, y = df[["age", "income", "city"]], df["churn"]
    pre = ColumnTransformer([("num", SimpleImputer(), ["age", "income"]),
                             ("cat", make_pipeline(SimpleImputer(strategy="most_frequent"),
                                                   OneHotEncoder(handle_unknown="ignore")), ["city"])])
    return make_pipeline(pre, LogisticRegression(max_iter=2000)).fit(X, y)


class NoNames:
    """Modèle maison sans feature_names_in_ (comme beaucoup de modèles entraînés à la main)."""
    def __init__(self, inner):
        self.inner, self.classes_ = inner, inner.classes_

    def predict(self, X):
        return self.inner.predict(X)

    def predict_proba(self, X):
        return self.inner.predict_proba(X)


def send(client, content, filename="modele.joblib", trusted="true", **form):
    data = {"trusted": trusted, "name": "venu-dailleurs", "dataset_id": form.pop("ds"), "target": "churn", **form}
    return client.post("/models/import-external", data=data, files={"file": (filename, content)})


def test_import_joblib_and_use_it(client):
    ds = upload(client)
    buf = io.BytesIO()
    joblib.dump(outside_pipeline(), buf)
    r = send(client, buf.getvalue(), ds=ds)
    assert r.status_code == 201, r.text
    assert r.json() == {"name": "venu-dailleurs", "version": 1, "algorithm": "external"}
    card = client.get("/models/venu-dailleurs/1").json()
    assert [f["name"] for f in card["features"]] == ["age", "income", "city"]   # feature_names_in_
    assert card["external"]["class"].endswith("Pipeline") and card["n_test"] > 300
    assert 0 <= card["metrics"]["accuracy"] <= 1 and "roc_auc" in card["metrics"]
    assert card["feature_importance"] and card["distribution"]
    assert {i["name"] for i in card["ignored_columns"]} >= {"flag"}
    row = json.loads(messy_df(200, 2)[["age", "income", "city"]].head(1).to_json(orient="records"))[0]
    out = client.post("/predict/venu-dailleurs", json={"row": row}).json()
    assert out["prediction"] in ("oui", "non") and out["probabilities"]
    assert client.post("/explain/venu-dailleurs/1", json={"row": row}).status_code == 200
    # pas de réentraînement : réglages inconnus
    r = client.post("/models/venu-dailleurs/1/retrain", json={"dataset_id": ds})
    assert r.status_code == 400 and "entraîné ailleurs" in r.json()["detail"]
    assert client.post("/models/venu-dailleurs/schedules", json={"dataset_id": ds}).status_code == 400
    # rapport imprimable
    assert client.get("/models/venu-dailleurs/1/report").status_code == 200


def test_import_pickle_with_columns(client):
    ds = upload(client)
    model = NoNames(outside_pipeline())    # modèle qui ne connaît pas le nom de ses colonnes
    r = send(client, pickle.dumps(model), "m.pkl", ds=ds, columns="age, income,city", task="classification")
    assert r.status_code == 201, r.text
    assert [f["name"] for f in client.get("/models/venu-dailleurs/1").json()["features"]] == ["age", "income", "city"]


def test_refusals(client):
    ds = upload(client)
    buf = io.BytesIO()
    joblib.dump(outside_pipeline(), buf)
    good = buf.getvalue()
    assert "confiance" in send(client, good, trusted="false", ds=ds).json()["detail"]
    assert send(client, good, "m.zip", ds=ds).status_code == 400
    assert send(client, b"pas un pickle", ds=ds).status_code == 400
    assert "predict" in send(client, pickle.dumps({"a": 1}), "d.pkl", ds=ds).json()["detail"]
    assert send(client, good, ds="inconnu").status_code == 404
    assert "absente" in send(client, good, ds=ds, target="nope").json()["detail"]
    # modèle sans prétraitement (attend des nombres) : erreur claire
    from sklearn.ensemble import RandomForestClassifier
    df = messy_df(200, 1).dropna(subset=["churn"])
    bare = RandomForestClassifier(n_estimators=5).fit(df[["income"]].fillna(0).assign(city=0), df["churn"])
    r = send(client, pickle.dumps(bare), "bare.pkl", ds=ds)
    assert r.status_code == 400 and "Pipeline complet" in r.json()["detail"]
    assert client.get("/models").json() == []
