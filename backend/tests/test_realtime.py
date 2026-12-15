"""Temps réel : mesures d'un robot par WebSocket et MQTT, stockage, inférence à la volée, commandes."""
import json
import struct
import time

import pytest
from starlette.websockets import WebSocketDisconnect

import auth
import realtime
from mqtt_broker import Broker
from test_api import messy_df, train_ok, upload

WS = "/api/v1/realtime/ws"


@pytest.fixture(autouse=True)
def robotics_on(monkeypatch):
    monkeypatch.setenv("MLHUB_ROBOTICS", "1")


def test_robotics_off_by_default(client, monkeypatch):
    monkeypatch.delenv("MLHUB_ROBOTICS")
    r = client.get("/realtime/status")
    assert r.status_code == 404 and "MLHUB_ROBOTICS" in r.json()["detail"]
    assert client.post("/realtime/devices/duck/command", json={"name": "stop"}).status_code == 404
    with client.websocket_connect(f"{WS}?device=duck") as ws:
        assert "MLHUB_ROBOTICS" in ws.receive_json()["detail"]
    monkeypatch.setenv("MLHUB_MQTT_HOST", "127.0.0.1")
    realtime.start()                                   # rien ne démarre : partie robotique éteinte
    assert realtime.bridge.status()["state"] == "disabled"


def row_of(df):
    return {k: (None if v != v else v) for k, v in df.drop(columns=["churn"]).iloc[0].to_dict().items()}


def wait_for(cond, timeout=10.0):
    t0 = time.time()
    while time.time() - t0 < timeout:
        if cond():
            return True
        time.sleep(0.02)
    return False


def test_flatten_and_binary_frames():
    assert realtime.flatten({"acc": {"x": 1, "y": [2, 3]}, "ok": True, "nan": float("nan")}) == \
        {"acc.x": 1, "acc.y.0": 2, "acc.y.1": 3, "ok": True, "nan": None}
    frame = bytes([3]) + b"imu" + struct.pack("<3f", 0.5, -1.0, 9.75)
    assert realtime.decode_binary("duck", frame) == ("imu", {"v0": 0.5, "v1": -1.0, "v2": 9.75})
    realtime.set_schema("duck", "imu", ["ax", "ay", "az"])
    assert realtime.decode_binary("duck", frame)[1] == {"ax": 0.5, "ay": -1.0, "az": 9.75}
    for bad in (b"", bytes([9]) + b"imu", bytes([3]) + b"imu" + b"\x00\x01"):
        with pytest.raises(ValueError):
            realtime.decode_binary("duck", bad)
    with pytest.raises(ValueError):
        realtime.check_device("duck/1")
    with pytest.raises(ValueError):
        realtime.check_stream("imu//raw")


def test_websocket_stream_storage_and_dashboard(client):
    with client.websocket_connect(f"{WS}?device=duck") as ws:
        hello = ws.receive_json()
        assert hello["type"] == "hello" and hello["device"] == "duck"
        ws.send_json({"type": "sample", "stream": "imu", "data": {"acc": {"x": 0.1, "z": 9.8}}, "ts": 1700000000123})
        ws.send_json({"type": "samples", "items": [{"stream": "imu", "data": {"acc": {"x": 0.2, "z": 9.7}}},
                                                   {"stream": "moteurs/gauche", "data": [12, 13]}], "ack": True})
        assert ws.receive_json() == {"type": "ack", "count": 2}
        ws.send_json({"type": "schema", "stream": "imu", "fields": ["acc.x", "acc.z"]})
        assert ws.receive_json()["fields"] == ["acc.x", "acc.z"]
        ws.send_bytes(bytes([3]) + b"imu" + struct.pack("<2f", 0.25, 9.5))
        ws.send_json({"type": "ping", "id": 7})
        assert ws.receive_json()["type"] == "pong"
        ws.send_json({"type": "sample", "stream": "imu"})          # erreur : la connexion reste ouverte
        err = ws.receive_json()
        assert err["type"] == "error" and "data" in err["detail"]
        ws.send_text("pas du json")
        assert ws.receive_json()["type"] == "error"
        st = client.get("/realtime/status").json()
        duck = st["devices"][0]
        assert duck["device"] == "duck" and duck["online"] and duck["websocket_connections"] == 1
        assert duck["received"] == 4 and duck["errors"] == 2
        imu = next(s for s in duck["streams"] if s["name"] == "imu")
        assert imu["values"] == {"acc.x": 0.25, "acc.z": 9.5} and imu["history"]["acc.x"] == [0.1, 0.2, 0.25]
    st = client.get("/realtime/status").json()
    assert st["devices"][0]["websocket_connections"] == 0

    page = client.get("/realtime/samples", params={"device": "duck", "stream": "imu"}).json()
    assert [i["data"]["acc.x"] for i in page["items"]] == [0.25, 0.2, 0.1]       # plus récentes d'abord
    assert page["items"][-1]["ts"] == pytest.approx(1700000000.123) and page["items"][0]["source"] == "ws"
    assert {(s["stream"], s["count"]) for s in page["streams"]} == {("imu", 3), ("moteurs/gauche", 1)}

    # dataset CSV prêt à entraîner
    r = client.post("/realtime/datasets", json={"device": "duck", "stream": "imu"})
    assert r.status_code == 201, r.text
    ds = r.json()
    assert ds["n_rows"] == 3 and {"at", "acc.x", "acc.z"} <= set(ds["columns"])
    info = client.get(f"/datasets/{ds['id']}").json()
    assert info["n_rows"] == 3
    r = client.post("/realtime/datasets", json={"device": "inconnu"})
    assert r.status_code == 400 and "Aucune mesure" in r.json()["detail"]

    assert client.delete("/realtime/samples", params={"device": "duck", "stream": "imu"}).json() == {"deleted": 3}
    assert client.get("/realtime/samples").json()["streams"] == [{"device": "duck", "stream": "moteurs/gauche",
                                                                  "count": 1}]


def test_websocket_realtime_inference(client):
    df = messy_df()
    train_ok(client, upload(client, df), name="equilibre")
    row = row_of(df)
    with client.websocket_connect(f"{WS}?device=duck") as ws:
        ws.receive_json()
        ws.send_json({"type": "predict", "id": "a1", "model": "equilibre", "row": row})
        out = ws.receive_json()
        assert out["type"] == "prediction" and out["id"] == "a1" and out["version"] == 1
        assert out["prediction"] in ("oui", "non") and out["latency_ms"] >= 0
        assert set(out["probabilities"]) == {"oui", "non"}
        ws.send_json({"type": "predict", "id": "a2", "model": "absent", "row": row})
        err = ws.receive_json()
        assert err["type"] == "error" and err["id"] == "a2"
        ws.send_json({"type": "predict", "id": "a3", "model": "equilibre", "row": {"age": "pas un nombre"}})
        assert ws.receive_json()["type"] == "error"
    duck = client.get("/realtime/status").json()["devices"][0]
    assert duck["predictions"] == 1 and duck["last_prediction"]["model"] == "equilibre"


def test_command_to_connected_robot(client):
    r = client.post("/realtime/devices/duck/command", json={"name": "stop"})
    assert r.status_code == 409 and "injoignable" in r.json()["detail"]
    with client.websocket_connect(f"{WS}?device=duck") as ws:
        ws.receive_json()
        r = client.post("/realtime/devices/duck/command", json={"name": "marcher", "data": {"vitesse": 0.3}})
        assert r.status_code == 200 and r.json()["websocket"] == 1
        cmd = ws.receive_json()
        assert cmd["type"] == "command" and cmd["name"] == "marcher" and cmd["data"] == {"vitesse": 0.3}
        assert cmd["id"] == r.json()["id"]


def test_store_disabled(client, monkeypatch):
    monkeypatch.setenv("MLHUB_REALTIME_STORE", "0")
    with client.websocket_connect(f"{WS}?device=duck") as ws:
        ws.receive_json()
        ws.send_json({"type": "sample", "stream": "imu", "data": {"x": 1}, "ack": True})
        ws.receive_json()
    assert client.get("/realtime/samples").json()["items"] == []
    assert client.get("/realtime/status").json()["devices"][0]["received"] == 1


def test_websocket_auth(client, monkeypatch):
    monkeypatch.setenv("MLHUB_AUTH", "1")
    auth._touched.clear()
    with client.websocket_connect(f"{WS}?device=duck") as ws:
        err = ws.receive_json()
        assert err["type"] == "error" and "Authentification requise" in err["detail"]
        with pytest.raises(WebSocketDisconnect) as e:
            ws.receive_json()
        assert e.value.code == 1008
    user = auth.create_user("robot", "lecteur")
    key = auth.create_key(user["id"], "duck")["key"]
    with client.websocket_connect(f"{WS}?device=duck", headers={"X-API-Key": key}) as ws:
        assert ws.receive_json()["type"] == "hello"
    with client.websocket_connect(f"{WS}?device=duck&api_key={key}") as ws:      # sans en-tête possible
        assert ws.receive_json()["type"] == "hello"
    auth.create_user("pilote", "admin", "motdepasse-solide")
    token = auth.login("pilote", "motdepasse-solide")["access_token"]
    with client.websocket_connect(f"{WS}?device=duck&token={token}") as ws:
        assert ws.receive_json()["type"] == "hello"
    # lecteur : voit le tableau de bord, ne commande pas le robot
    h = {"X-API-Key": key}
    assert client.get("/realtime/status", headers=h).status_code == 200
    assert client.post("/realtime/devices/duck/command", json={"name": "stop"}, headers=h).status_code == 403
    assert client.get("/realtime/samples", headers=h).status_code == 403


def test_invalid_device_name_refused(client):
    with client.websocket_connect(f"{WS}?device=a/b") as ws:
        assert "Nom de robot invalide" in ws.receive_json()["detail"]


class FakeMqtt:
    def __init__(self):
        self.sent = []

    def publish(self, topic, payload, qos=0, retain=False):
        self.sent.append((topic, json.loads(payload), qos))

        class Info:
            rc = 0
        return Info()


@pytest.fixture()
def fake_bridge(monkeypatch):
    b = realtime.bridge
    fake = FakeMqtt()
    monkeypatch.setattr(b, "client", fake)
    monkeypatch.setattr(b, "state", "connected")
    monkeypatch.setattr(b, "prefix", "mlhub")
    monkeypatch.setattr(b, "_pool", None)
    monkeypatch.delenv("MLHUB_MQTT_MODELS", raising=False)
    monkeypatch.delenv("MLHUB_AUTH", raising=False)
    return fake


def test_mqtt_messages(client, fake_bridge):
    b = realtime.bridge
    b.handle("mlhub/duck/sensors/imu", json.dumps({"data": {"gyro": {"z": 0.5}}, "ts": 12.5}).encode())
    b.handle("mlhub/duck/sensors/imu", json.dumps({"gyro": {"z": 0.6}}).encode())      # objet seul
    b.handle("mlhub/duck/schema", json.dumps({"stream": "pieds", "fields": ["g", "d"]}).encode())
    b.handle("mlhub/duck/bin/pieds", struct.pack("<2f", 1.5, 2.5))                   # binaire
    b.handle("mlhub/duck/sensors/imu", b"{pas du json")                               # ignoré, compté
    b.handle("mlhub/mlhub/status", b"online")                                           # notre propre statut
    b.handle("autre/duck/sensors/imu", b"{}")                                           # hors préfixe
    duck = client.get("/realtime/status").json()["devices"][0]
    assert duck["sources"] == ["mqtt"] and duck["received"] == 3 and duck["errors"] == 1
    streams = {s["name"]: s for s in duck["streams"]}
    assert streams["imu"]["values"] == {"gyro.z": 0.6} and streams["pieds"]["values"] == {"g": 1.5, "d": 2.5}
    items = client.get("/realtime/samples", params={"device": "duck"}).json()["items"]
    assert len(items) == 3 and {i["source"] for i in items} == {"mqtt"} and items[-1]["ts"] == 12.5

    r = client.post("/realtime/devices/duck/command", json={"name": "danser"})
    assert r.status_code == 200 and r.json()["mqtt"] is True and r.json()["websocket"] == 0
    topic, payload, qos = fake_bridge.sent[-1]
    assert topic == "mlhub/duck/cmd" and payload["name"] == "danser" and qos == 1


def test_mqtt_inference_and_allowed_models(client, fake_bridge, monkeypatch):
    df = messy_df()
    train_ok(client, upload(client, df), name="equilibre")
    b = realtime.bridge
    b.handle("mlhub/duck/predict", json.dumps({"id": 1, "model": "equilibre", "row": row_of(df)}).encode())
    topic, out, _ = fake_bridge.sent[-1]
    assert topic == "mlhub/duck/prediction" and out["type"] == "prediction" and out["id"] == 1
    assert out["prediction"] in ("oui", "non")
    # avec MLHUB_AUTH, MQTT ne porte pas de compte : modèles listés dans MLHUB_MQTT_MODELS seulement
    monkeypatch.setenv("MLHUB_AUTH", "1")
    b.handle("mlhub/duck/predict", json.dumps({"id": 2, "model": "equilibre", "row": row_of(df)}).encode())
    assert fake_bridge.sent[-1][1]["type"] == "error" and "MLHUB_MQTT_MODELS" in fake_bridge.sent[-1][1]["detail"]
    monkeypatch.setenv("MLHUB_MQTT_MODELS", "autre, equilibre")
    b.handle("mlhub/duck/predict", json.dumps({"id": 3, "model": "equilibre", "row": row_of(df)}).encode())
    assert fake_bridge.sent[-1][1]["type"] == "prediction"


def test_mqtt_bridge_with_real_broker(client, monkeypatch):
    """Vrai client paho-mqtt contre un petit broker local : abonnements, mesures, prédiction, commande, statut."""
    import paho.mqtt.client as mqtt
    df = messy_df()
    train_ok(client, upload(client, df), name="equilibre")
    broker = Broker()
    monkeypatch.setenv("MLHUB_MQTT_HOST", "127.0.0.1")
    monkeypatch.setenv("MLHUB_MQTT_PORT", str(broker.port))
    monkeypatch.setenv("MLHUB_MQTT_PREFIX", "robots")
    monkeypatch.delenv("MLHUB_MQTT_MODELS", raising=False)
    monkeypatch.delenv("MLHUB_AUTH", raising=False)
    bridge = realtime.MqttBridge()
    monkeypatch.setattr(realtime, "bridge", bridge)
    robot = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id="duck")
    got = []
    robot.on_message = lambda _c, _u, m: got.append((m.topic, json.loads(m.payload)))
    try:
        assert bridge.start()
        assert wait_for(lambda: bridge.state == "connected"), bridge.status()
        assert client.get("/realtime/status").json()["mqtt"]["state"] == "connected"
        robot.connect("127.0.0.1", broker.port)
        robot.loop_start()
        robot.subscribe([("robots/duck/prediction", 0), ("robots/duck/cmd", 1)])
        time.sleep(0.2)
        robot.publish("robots/duck/sensors/imu", json.dumps({"ax": 0.1, "az": 9.8}))
        robot.publish("robots/duck/predict", json.dumps({"id": "p1", "model": "equilibre", "row": row_of(df)}))
        assert wait_for(lambda: any(t == "robots/duck/prediction" for t, _ in got)), got
        pred = next(p for t, p in got if t == "robots/duck/prediction")
        assert pred["type"] == "prediction" and pred["id"] == "p1"
        assert wait_for(lambda: client.get("/realtime/status").json()["devices"])
        assert client.post("/realtime/devices/duck/command", json={"name": "stop"}).json()["mqtt"] is True
        assert wait_for(lambda: any(t == "robots/duck/cmd" for t, _ in got)), got
        assert ("robots/mlhub/status", b"online") in broker.log
    finally:
        robot.loop_stop()
        robot.disconnect()
        bridge.stop()
        broker.close()
    assert ("robots/mlhub/status", b"offline") in broker.log
    assert bridge.status()["state"] == "disabled"


def test_mqtt_bridge_unreachable_broker(monkeypatch):
    import socket
    with socket.socket() as sock:                      # port libre, rien n'y écoute
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    monkeypatch.setenv("MLHUB_MQTT_HOST", "127.0.0.1")
    monkeypatch.setenv("MLHUB_MQTT_PORT", str(port))
    b = realtime.MqttBridge()
    try:
        assert b.start()
        assert wait_for(lambda: b.state == "disconnected"), b.status()
        assert "injoignable" in b.status()["error"]
    finally:
        b.stop()
    assert b.status()["state"] == "disabled"


def test_mqtt_bridge_off_without_host(monkeypatch):
    monkeypatch.delenv("MLHUB_MQTT_HOST", raising=False)
    b = realtime.MqttBridge()
    assert b.start() is False and b.status()["enabled"] is False
    assert b.publish_command("duck", {"name": "x"}) is False


def test_old_samples_pruned(client, monkeypatch):
    import db
    import storage
    with db.engine(storage.MODELS.parent).begin() as c:
        c.execute(db.robot_samples.insert(), [
            {"at": "2000-01-01T00:00:00.000", "device": "duck", "stream": "imu", "source": "ws", "ts": None,
             "data": {"x": 1}},
            {"at": "2999-01-01T00:00:00.000", "device": "duck", "stream": "imu", "source": "ws", "ts": None,
             "data": {"x": 2}}])
    monkeypatch.setenv("MLHUB_REALTIME_DAYS", "30")
    assert realtime.prune() == 1
    monkeypatch.setenv("MLHUB_REALTIME_DAYS", "0")
    assert realtime.prune() == 0
