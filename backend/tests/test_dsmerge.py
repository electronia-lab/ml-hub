"""Fusion de deux datasets par horodatage (POST /datasets/merge)."""
import io

import pandas as pd

from conftest import wait_job


def put(client, name, df):
    r = client.post("/datasets", files={"file": (name, df.to_csv(index=False).encode("utf-8"))})
    assert r.status_code == 200, r.text
    return r.json()["id"]


def read(client, ds_id):
    import storage
    return pd.read_csv(storage.DATASETS / f"{ds_id}.csv")


def imu_joints(client, offset_s=0.0):
    # IMU à 100 Hz, articulations à 50 Hz décalées de 2 ms : chaque ligne IMU paire a sa voisine à 2 ms
    imu = pd.DataFrame({"timestamp": [1.000 + i * 0.010 for i in range(20)],
                        "gyro_x": [0.1 * i for i in range(20)], "temp": 30.0})
    joints = pd.DataFrame({"timestamp": [1.002 + offset_s + i * 0.020 for i in range(10)],
                           "hip": [float(i) for i in range(10)], "temp": 40.0})
    return put(client, "duck-imu.csv", imu), put(client, "duck-joints.csv", joints)


def test_merge_nearest_within_tolerance(client):
    left, right = imu_joints(client)
    r = client.post("/datasets/merge", json={"left": left, "right": right})
    assert r.status_code == 201, r.text
    out = r.json()
    assert out["id"] == "duck-imu-joints"
    assert out["left_on"] == out["right_on"] == "timestamp" and out["tolerance_ms"] == 5.0
    assert out["n_rows"] == 20 and out["n_matched"] == 10 and out["n_unmatched"] == 10
    # même nom de colonne de temps : celle de gauche reste « timestamp », celle de droite devient timestamp_y ;
    # les autres colonnes communes prennent _x et _y
    assert out["columns"] == ["timestamp", "gyro_x", "temp_x", "timestamp_y", "hip", "temp_y"]
    df = read(client, out["id"])
    assert len(df) == 20
    assert df.loc[0, "hip"] == 0 and abs(df.loc[0, "timestamp_y"] - 1.002) < 1e-9
    assert pd.isna(df.loc[1, "hip"])                    # 1.010 : voisine la plus proche à 8 ms, hors tolérance
    assert (df["temp_x"] == 30).all() and set(df["temp_y"].dropna()) == {40}
    # disponible aussitôt pour l'entraînement
    assert out["id"] in client.get("/datasets").json()
    assert client.get(f"/datasets/{out['id']}").json()["n_rows"] == 20


def test_merge_tolerance_and_direction(client):
    left, right = imu_joints(client)
    wide = client.post("/datasets/merge", json={"left": left, "right": right, "tolerance_ms": 10, "name": "large"})
    assert wide.status_code == 201 and wide.json()["id"] == "large" and wide.json()["n_matched"] == 20
    back = client.post("/datasets/merge", json={"left": left, "right": right, "tolerance_ms": 10,
                                                 "direction": "backward", "name": "arriere"}).json()
    df = read(client, back["id"])
    assert pd.isna(df.loc[0, "hip"])                    # 1.000 : aucune ligne de droite antérieure
    assert df.loc[1, "hip"] == 0                        # 1.010 → ligne de droite de 1.002


def test_merge_without_overlap_is_refused(client):
    left, right = imu_joints(client, offset_s=100.0)
    r = client.post("/datasets/merge", json={"left": left, "right": right})
    assert r.status_code == 400
    assert "ne se chevauchent pas" in r.json()["detail"] and "duck-imu" in r.json()["detail"]
    assert client.get("/datasets").json() == sorted([left, right])      # aucun dataset créé


def test_merge_conflicting_columns_and_custom_time_columns(client):
    a = pd.DataFrame({"t_imu": [0, 1, 2], "value": [1, 2, 3], "id": ["a", "b", "c"]})
    b = pd.DataFrame({"t_joint": [0, 1, 2], "value": [7, 8, 9], "id": ["x", "y", "z"]})
    left, right = put(client, "a.csv", a), put(client, "b.csv", b)
    r = client.post("/datasets/merge", json={"left": left, "right": right, "left_on": "t_imu",
                                             "right_on": "t_joint"})
    assert r.status_code == 201, r.text
    assert r.json()["columns"] == ["t_imu", "value_x", "id_x", "t_joint", "value_y", "id_y"]
    df = read(client, r.json()["id"])
    assert list(df["value_y"]) == [7, 8, 9] and list(df["id_x"]) == ["a", "b", "c"]
    # colonne qui existerait deux fois après les suffixes
    c = pd.DataFrame({"ts": [0, 1], "v": [1, 2], "v_x": [3, 4]})
    d = pd.DataFrame({"ts": [0, 1], "v": [5, 6]})
    r = client.post("/datasets/merge", json={"left": put(client, "c.csv", c), "right": put(client, "d.csv", d)})
    assert r.status_code == 400 and "v_x" in r.json()["detail"]


def test_merge_milliseconds_and_dates(client):
    # horodatages en millisecondes Unix : reconnus d'office, la tolérance reste en ms
    a = pd.DataFrame({"ts": [1_700_000_000_000, 1_700_000_000_010], "x": [1, 2]})
    b = pd.DataFrame({"ts": [1_700_000_000_003, 1_700_000_000_014], "y": [5, 6]})
    r = client.post("/datasets/merge", json={"left": put(client, "ms-a.csv", a), "right": put(client, "ms-b.csv", b)})
    assert r.status_code == 201 and r.json()["n_matched"] == 2
    # compteur en millisecondes depuis le démarrage : unité à préciser
    a2 = pd.DataFrame({"ts": [0, 10, 20], "x": [1, 2, 3]})
    b2 = pd.DataFrame({"ts": [2, 13, 40], "y": [5, 6, 7]})
    body = {"left": put(client, "boot-a.csv", a2), "right": put(client, "boot-b.csv", b2), "unit": "ms"}
    out = client.post("/datasets/merge", json=body).json()
    assert out["n_matched"] == 2
    # dates ISO (colonne « at » des exports temps réel), fuseau compris
    a3 = pd.DataFrame({"at": ["2026-12-13T08:00:00.000", "2026-12-13T08:00:00.100"], "x": [1, 2]})
    b3 = pd.DataFrame({"at": ["2026-12-13T08:00:00.004+00:00", "2026-12-13T08:00:00.300+00:00"], "y": [5, 6]})
    out = client.post("/datasets/merge", json={"left": put(client, "d-a.csv", a3),
                                               "right": put(client, "d-b.csv", b3)}).json()
    assert out["n_matched"] == 1 and out["columns"] == ["at", "x", "at_y", "y"]


def test_merge_invalid_requests(client):
    left, right = imu_joints(client)
    bad = [({"left": left, "right": left}, 400, "différents"),
           ({"left": left, "right": "absent"}, 404, "introuvable"),
           ({"left": left, "right": right, "tolerance_ms": -1}, 400, "Tolérance"),
           ({"left": left, "right": right, "direction": "sideways"}, 400, "Sens"),
           ({"left": left, "right": right, "unit": "h"}, 400, "Unité"),
           ({"left": left, "right": right, "left_on": "nope"}, 400, "nope")]
    for body, code, text in bad:
        r = client.post("/datasets/merge", json=body)
        assert r.status_code == code and text in r.json()["detail"], (body, r.text)
    no_time = put(client, "sans-temps.csv", pd.DataFrame({"a": [1, 2], "b": [3, 4]}))
    r = client.post("/datasets/merge", json={"left": no_time, "right": right})
    assert r.status_code == 400 and "colonne de temps" in r.json()["detail"]
    text_time = put(client, "texte.csv", pd.DataFrame({"timestamp": ["a", "b"], "b": [3, 4]}))
    r = client.post("/datasets/merge", json={"left": text_time, "right": right})
    assert r.status_code == 400 and "ni un nombre ni une date" in r.json()["detail"]
    dates = put(client, "dates.csv", pd.DataFrame({"timestamp": ["2026-01-01", "2026-01-02"], "b": [3, 4]}))
    r = client.post("/datasets/merge", json={"left": dates, "right": right})
    assert r.status_code == 400 and "incompatibles" in r.json()["detail"]


def test_merged_dataset_trains(client):
    left, right = imu_joints(client)
    ds = client.post("/datasets/merge", json={"left": left, "right": right, "tolerance_ms": 10}).json()["id"]
    r = client.post("/train", json={"dataset_id": ds, "target": "hip", "task": "regression",
                                    "algorithm": "random_forest", "model_name": "duck-hip"})
    assert r.status_code == 202, r.text
    assert wait_job(client, r.json()["job_id"])["status"] == "done"
