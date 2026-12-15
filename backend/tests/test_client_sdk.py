"""SDK Python (clients/python) contre un vrai serveur HTTP (uvicorn dans un fil du test)."""
import socket
import sys
import threading
import time
from pathlib import Path

import pytest
import uvicorn

import auth
from main import app
from test_api import messy_df

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "clients" / "python" / "src"))
from mlhub_client import Client, JobFailed, MLHubError  # noqa: E402


@pytest.fixture()
def server(client):
    """Serveur réel sur un port libre, avec le stockage temporaire de la fixture `client`."""
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    srv = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning"))
    t = threading.Thread(target=srv.run, daemon=True)
    t.start()
    t0 = time.time()
    while not srv.started:
        if time.time() - t0 > 15:
            raise TimeoutError("serveur de test non démarré")
        time.sleep(0.05)
    yield f"http://127.0.0.1:{port}"
    srv.should_exit = True
    t.join(10)


def test_sdk_upload_train_predict(server, tmp_path):
    csv = tmp_path / "clients.csv"
    messy_df().to_csv(csv, index=False)
    hub = Client(server)
    assert hub.base.endswith("/api/v1")
    ds = hub.upload_dataset(csv)
    assert ds in hub.datasets()
    res = hub.train(ds, target="churn", algorithm="random_forest", task="classification", model_name="churn",
                    params={"n_estimators": 20}, timeout=120)
    assert res["name"] == "churn" and res["version"] == 1
    assert [m["name"] for m in hub.models()] == ["churn"]
    info = hub.model("churn")
    assert info["version"] == 1 and info["example"]["row"]
    assert hub.card("churn", 1)["metrics"]["accuracy"] > 0.5
    one = hub.predict("churn", row=info["example"]["row"])
    assert one["prediction"] in ("oui", "non") and one["probabilities"]
    many = hub.predict("churn", rows=[info["example"]["row"]] * 3, version=1)
    assert len(many["predictions"]) == 3
    # erreurs : message du serveur, code HTTP ; job en échec
    with pytest.raises(MLHubError) as e:
        hub.predict("inconnu", row={"a": 1})
    assert e.value.status == 404
    with pytest.raises(MLHubError) as e:
        hub.train(ds, target="absente", algorithm="random_forest", task="classification", model_name="x")
    assert e.value.status == 400 and "absente" in e.value.message
    with pytest.raises(MLHubError) as e:
        hub.train(ds, target="churn", algorithm="random_forest", task="classification", model_name="")
    assert e.value.status == 422 and "model_name" in e.value.message
    with pytest.raises(ValueError):
        hub.predict("churn")
    job_id = hub.train(ds, target="churn", algorithm="random_forest", task="classification", model_name="churn",
                       wait=False)
    assert hub.wait(job_id, timeout=120)["version"] == 2
    assert issubclass(JobFailed, MLHubError)


def test_sdk_api_key_and_login(server, monkeypatch):
    monkeypatch.setenv("MLHUB_AUTH", "1")
    auth._touched.clear()
    user = auth.create_user("alice", "admin", password="un-mot-de-passe-solide")
    key = auth.create_key(user["id"], "sdk")["key"]
    with pytest.raises(MLHubError) as e:
        Client(server).models()
    assert e.value.status == 401
    monkeypatch.setenv("MLHUB_API_KEY", key)
    assert Client(server).models() == []          # clé lue dans MLHUB_API_KEY
    monkeypatch.delenv("MLHUB_API_KEY")
    hub = Client(server + "/api/v1")
    hub.login("alice", "un-mot-de-passe-solide")
    assert hub.status()["user"]["username"] == "alice"
    with pytest.raises(MLHubError) as e:
        Client(server).login("alice", "faux")
    assert e.value.status == 401


def test_sdk_server_unreachable():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    with pytest.raises(MLHubError) as e:
        Client(f"http://127.0.0.1:{port}", timeout=5).models()
    assert e.value.status is None and "injoignable" in e.value.message
