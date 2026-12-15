"""Tests A/B : routage de l'API simple, clé stable, compteurs, retours, arrêt et promotion."""
import json

import pytest

import abtest
from test_api import messy_df, train_ok, upload


@pytest.fixture(autouse=True)
def fresh():
    abtest.reset_memory()
    yield
    abtest.reset_memory()


def rows(n=1, seed=1):
    return json.loads(messy_df(200, seed).drop(columns=["churn"]).head(n).to_json(orient="records"))


def two_versions(client):
    ds = upload(client)
    train_ok(client, ds, name="churn")
    train_ok(client, ds, name="churn")
    return ds


def test_routing_stats_feedback_and_promotion(client):
    two_versions(client)
    # sans test : la version par défaut (la plus récente)
    assert "ab_test" not in client.post("/predict/churn", json={"row": rows()[0]}).json()
    t = client.post("/models/churn/ab-tests", json={"candidate_version": 1, "share": 0.3}).json()
    assert t["control_version"] == 2 and t["candidate_version"] == 1 and t["status"] == "running"
    assert client.post("/models/churn/ab-tests", json={"candidate_version": 1}).status_code == 400  # un seul
    seen = {"control": 0, "candidate": 0}
    data = rows(40, seed=3)
    for r in data:
        out = client.post("/predict/churn", json={"row": r}).json()
        ab = out["ab_test"]
        assert out["version"] == ab["version"] == (1 if ab["arm"] == "candidate" else 2)
        seen[ab["arm"]] += 1
        client.post(f"/ab-tests/{t['id']}/feedback",
                    json={"items": [{"arm": ab["arm"], "prediction": out["prediction"], "actual": "oui"}]})
    assert seen["candidate"] > 0 and seen["control"] > 0
    # ?version= explicite : hors test
    assert "ab_test" not in client.post("/predict/churn", params={"version": 1}, json={"row": data[0]}).json()
    # clé stable : toujours le même bras
    arms = {client.post("/predict/churn", json={"row": data[0], "ab_key": "client-42"}).json()["ab_test"]["arm"]
            for _ in range(10)}
    assert len(arms) == 1
    got = client.get("/models/churn/ab-tests").json()[0]
    total = got["arms"]["control"]["requests"] + got["arms"]["candidate"]["requests"]
    assert total == 50
    a = got["arms"]["candidate"]
    assert a["rows"] == a["requests"] and a["feedback"] >= 1
    assert abs(sum(a["classes"].values()) - 1) < 1e-9 and 0 <= a["accuracy"] <= 1
    assert a["ms_per_request"] > 0
    # retours invalides
    assert client.post(f"/ab-tests/{t['id']}/feedback", json={"items": [{"arm": "x", "prediction": 1, "actual": 1}]}).status_code == 400
    assert client.post(f"/ab-tests/{t['id']}/feedback", json={"items": []}).status_code == 400
    # arrêt avec promotion : le candidat devient la version par défaut, plus de routage
    r = client.post(f"/ab-tests/{t['id']}/stop", json={"promote": True}).json()
    assert r["status"] == "stopped" and r["outcome"] == "promoted"
    out = client.post("/predict/churn", json={"row": data[0]}).json()
    assert out["version"] == 1 and "ab_test" not in out
    assert client.post(f"/ab-tests/{t['id']}/stop", json={}).status_code == 400
    assert client.get("/ab-tests/999").status_code == 404


def test_regression_and_validation(client):
    df = messy_df(300, seed=2)
    df["income2"] = df["income"].fillna(0) * 2
    ds = upload(client, df)
    for _ in range(2):
        r = client.post("/train", json={"dataset_id": ds, "target": "income2", "task": "regression",
                                        "algorithm": "random_forest", "params": {"n_estimators": 10},
                                        "model_name": "rev", "exclude_columns": ["income"]})
        assert r.status_code == 202, r.text
        from conftest import wait_job
        assert wait_job(client, r.json()["job_id"])["status"] == "done"
    assert client.post("/models/rev/ab-tests", json={"candidate_version": 2}).status_code == 400   # = contrôle
    assert client.post("/models/rev/ab-tests", json={"candidate_version": 9}).status_code == 404
    assert client.post("/models/rev/ab-tests", json={"candidate_version": 1, "share": 1}).status_code == 400
    t = client.post("/models/rev/ab-tests", json={"candidate_version": 1, "share": 0.5}).json()
    feats = json.loads(messy_df(200, 4).drop(columns=["income"]).head(30).to_json(orient="records"))
    for r in feats:
        out = client.post("/predict/rev", json={"rows": [r, r]}).json()
        assert "ab_test" in out, out
        client.post(f"/ab-tests/{t['id']}/feedback", json={"items": [
            {"arm": out["ab_test"]["arm"], "prediction": out["predictions"][0], "actual": out["predictions"][0] + 10}]})
    got = client.get(f"/ab-tests/{t['id']}").json()
    arms = [a for a in got["arms"].values() if a["requests"]]
    assert arms and all(a["rows"] == 2 * a["requests"] and a["mean"] is not None for a in arms)
    assert all(abs(a["mae"] - 10) < 1e-6 and abs(a["rmse"] - 10) < 1e-6 for a in arms if a["feedback"])
    assert client.post(f"/ab-tests/{t['id']}/feedback", json={"items": [{"arm": "control", "prediction": "a", "actual": 1}]}).status_code == 400


def test_deleting_or_renaming(client):
    two_versions(client)
    t = client.post("/models/churn/ab-tests", json={"candidate_version": 1}).json()
    client.post("/predict/churn", json={"row": rows()[0]})
    client.patch("/models/churn", json={"new_name": "attrition"})
    assert client.get("/models/attrition/ab-tests").json()[0]["status"] == "running"
    assert "ab_test" in client.post("/predict/attrition", json={"row": rows()[0]}).json()
    client.delete("/models/attrition/1")
    got = client.get(f"/ab-tests/{t['id']}").json()
    assert got["status"] == "stopped" and got["outcome"] == "version_deleted"
    assert got["arms"]["control"]["requests"] + got["arms"]["candidate"]["requests"] == 2
    client.delete("/models/attrition")
    assert client.get("/models/attrition/ab-tests").json() == []
