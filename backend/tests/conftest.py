import os
import sys
import time
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
os.environ.setdefault("MLHUB_INPROCESS", "1")   # calcul dans le processus des tests (voir test_worker.py)
# Base des tests : SQLite dans le dossier temporaire de chaque test. Pour les passer sur PostgreSQL :
# MLHUB_TEST_DATABASE_URL=postgresql+psycopg://... (base vidée avant chaque test). Jamais DATABASE_URL.
os.environ.pop("DATABASE_URL", None)
TEST_DB = os.environ.get("MLHUB_TEST_DATABASE_URL")

import storage  # noqa: E402
from main import app  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

BASE_URL = "http://testserver/api/v1"


@pytest.fixture()
def client(tmp_path, monkeypatch):
    (tmp_path / "datasets").mkdir()
    (tmp_path / "models").mkdir()
    monkeypatch.setattr(storage, "DATASETS", tmp_path / "datasets")
    monkeypatch.setattr(storage, "MODELS", tmp_path / "models")
    # copies figées des datasets : dans le dossier du test aussi (sinon le ménage des copies, qui efface celles
    # que la base du test ne cite pas, visait le vrai storage/datasets/.versions)
    monkeypatch.setattr(storage, "SNAPSHOTS", tmp_path / "datasets" / ".versions")
    if TEST_DB:
        import db
        monkeypatch.setenv("DATABASE_URL", TEST_DB)
        db.reset_for_tests(storage.MODELS.parent)
    import jobs
    import ratelimit
    with jobs._lock:
        jobs._jobs.clear()        # comme au démarrage : la mémoire des jobs suit la base du test
    ratelimit.reset()             # compteurs de débit et d'échecs de connexion propres à chaque test
    import realtime
    realtime.reset()              # robots, connexions et mesures en attente du module temps réel
    # base_url : les chemins des tests (« /train », « /models/... ») visent /api/v1/...
    yield TestClient(app, base_url=BASE_URL)
    # Aucun job ne doit survivre au test : sinon il écrirait dans le vrai storage/ une fois
    # les dossiers temporaires rendus.
    import jobs
    t0 = time.time()
    while any(j["status"] in ("queued", "running") for j in jobs.recent(10_000)):
        if time.time() - t0 > 120:
            raise TimeoutError("Un job du test tourne encore")
        time.sleep(0.05)


def wait_job(client, job_id, timeout=60):
    t0 = time.time()
    while time.time() - t0 < timeout:
        j = client.get(f"/jobs/{job_id}").json()
        if j["status"] in ("done", "error", "cancelled"):
            return j
        time.sleep(0.1)
    raise TimeoutError("job trop long")


def train(client, ds, target, algo="random_forest", task="classification", name="m", params=None):
    r = client.post("/train", json={"dataset_id": ds, "target": target, "algorithm": algo,
                                    "task": task, "model_name": name, "params": params or {}})
    return r
