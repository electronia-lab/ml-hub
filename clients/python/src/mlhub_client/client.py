"""Client de l'API v1 de ML Hub, sans dépendance (bibliothèque standard : urllib).

    from mlhub_client import Client
    hub = Client("http://127.0.0.1:8080", api_key="mlh_...")
    hub.models()
    result = hub.train("clients", target="churn", algorithm="auto", task="classification", model_name="churn")
    hub.predict("churn", row={"age": 42, "ville": "Lyon"})

Authentification : clé d'API (en-tête X-API-Key) ou connexion par nom et mot de passe (jeton). Sans
authentification côté serveur (MLHUB_AUTH éteint), rien n'est à fournir. Chaque erreur de l'API lève
MLHubError avec le code HTTP et le message du serveur (en français).
"""
import json
import mimetypes
import os
import time
import uuid
from pathlib import Path
from typing import Any, Optional
from urllib import error, parse, request

API_PREFIX = "/api/v1"


class MLHubError(Exception):
    """Erreur renvoyée par l'API (status : code HTTP ; None si le serveur est injoignable)."""

    def __init__(self, status: Optional[int], message: str):
        super().__init__(f"{status} : {message}" if status else message)
        self.status = status
        self.message = message


class JobFailed(MLHubError):
    """Le job (entraînement…) s'est terminé en erreur ou a été annulé. `job` : son état complet."""

    def __init__(self, job: dict):
        super().__init__(None, f"Job {job.get('id')} {job.get('status')} : {job.get('error') or 'sans détail'}")
        self.job = job


def _message(detail: Any) -> str:
    if isinstance(detail, list):   # erreurs de validation (422) : [{loc, msg}, ...]
        return "; ".join(f"{'.'.join(str(x) for x in d.get('loc', [])[1:])} : {d.get('msg')}" for d in detail)
    return str(detail)


class Client:
    """Accès à un serveur ML Hub. `url` : adresse du serveur (avec ou sans /api/v1) ; par défaut MLHUB_URL,
    sinon http://127.0.0.1:8080. `api_key` : par défaut MLHUB_API_KEY."""

    def __init__(self, url: Optional[str] = None, api_key: Optional[str] = None, token: Optional[str] = None,
                 timeout: float = 60):
        url = (url or os.environ.get("MLHUB_URL") or "http://127.0.0.1:8080").rstrip("/")
        self.base = url if url.endswith(API_PREFIX) else url + API_PREFIX
        self.api_key = api_key or os.environ.get("MLHUB_API_KEY") or None
        self.token = token
        self.timeout = timeout

    # ---------- transport ----------
    def _headers(self) -> dict:
        h = {"Accept": "application/json", "User-Agent": "mlhub-client"}
        if self.api_key:
            h["X-API-Key"] = self.api_key
        elif self.token:
            h["Authorization"] = f"Bearer {self.token}"
        return h

    def _call(self, method: str, path: str, body: Any = None, params: Optional[dict] = None,
              data: Optional[bytes] = None, content_type: Optional[str] = None) -> Any:
        url = self.base + path
        q = {k: v for k, v in (params or {}).items() if v is not None}
        if q:
            url += "?" + parse.urlencode(q)
        headers = self._headers()
        if body is not None:
            data, content_type = json.dumps(body).encode("utf-8"), "application/json"
        if content_type:
            headers["Content-Type"] = content_type
        req = request.Request(url, data=data, method=method, headers=headers)
        try:
            with request.urlopen(req, timeout=self.timeout) as r:
                raw = r.read()
        except error.HTTPError as e:
            raw = e.read()
            try:
                msg = _message(json.loads(raw).get("detail", raw.decode("utf-8", "replace")))
            except (ValueError, AttributeError):
                msg = raw.decode("utf-8", "replace") or e.reason
            raise MLHubError(e.code, msg) from None
        except error.URLError as e:
            raise MLHubError(None, f"Serveur ML Hub injoignable ({self.base}) : {e.reason}") from None
        if not raw:
            return None
        return json.loads(raw)

    # ---------- connexion ----------
    def status(self) -> dict:
        """État de l'authentification : {enabled, user}."""
        return self._call("GET", "/auth/status")

    def login(self, username: str, password: str) -> dict:
        """Connexion par nom et mot de passe : le jeton obtenu sert aux appels suivants (12 h par défaut)."""
        out = self._call("POST", "/auth/login", {"username": username, "password": password})
        self.token, self.api_key = out["access_token"], None
        return out

    # ---------- modèles ----------
    def models(self) -> list:
        """Toutes les versions de tous les modèles (fiches)."""
        return self._call("GET", "/models")

    def model(self, name: str, version: Optional[int] = None) -> dict:
        """Ce qu'attend un modèle (colonnes, exemple de ligne) ; version promue, sinon la plus récente."""
        return self._call("GET", f"/models/{parse.quote(name)}", params={"version": version})

    def card(self, name: str, version: int) -> dict:
        """Fiche complète d'une version (métriques, paramètres, colonnes…)."""
        return self._call("GET", f"/models/{parse.quote(name)}/{int(version)}")

    # ---------- données ----------
    def datasets(self) -> list:
        return self._call("GET", "/datasets")

    def upload_dataset(self, path, sheet: Optional[str] = None) -> str:
        """Importe un CSV ou un classeur Excel (.xlsx). Renvoie l'identifiant du dataset."""
        path = Path(path)
        boundary = uuid.uuid4().hex
        ctype = mimetypes.guess_type(path.name)[0] or "application/octet-stream"
        name = path.name.replace('"', "")
        data = (f'--{boundary}\r\nContent-Disposition: form-data; name="file"; filename="{name}"\r\n'
                f"Content-Type: {ctype}\r\n\r\n").encode("utf-8") + path.read_bytes() + \
            f"\r\n--{boundary}--\r\n".encode("utf-8")
        out = self._call("POST", "/datasets", params={"sheet": sheet}, data=data,
                         content_type=f"multipart/form-data; boundary={boundary}")
        return out["id"]

    # ---------- entraînement ----------
    def train(self, dataset_id: str, target: str, algorithm: str, task: str, model_name: str,
              params: Optional[dict] = None, wait: bool = True, timeout: Optional[float] = None,
              **options) -> Any:
        """Lance un entraînement. `algorithm` : un identifiant de GET /algorithms, ou "auto".
        `options` : autres champs de POST /train (test_size, exclude_columns, balance_classes, search, split,
        threshold, auto, text_columns). Avec wait=True (défaut), attend la fin et renvoie
        {name, version, algorithm} ; sinon renvoie l'identifiant du job."""
        body = {"dataset_id": dataset_id, "target": target, "algorithm": algorithm, "task": task,
                "model_name": model_name, "params": params or {}, **options}
        job_id = self._call("POST", "/train", body)["job_id"]
        return self.wait(job_id, timeout) if wait else job_id

    def job(self, job_id: str) -> dict:
        return self._call("GET", f"/jobs/{parse.quote(job_id)}")

    def cancel(self, job_id: str) -> dict:
        return self._call("POST", f"/jobs/{parse.quote(job_id)}/cancel")

    def wait(self, job_id: str, timeout: Optional[float] = None, poll: float = 1.0) -> Any:
        """Attend la fin d'un job et renvoie son résultat ; JobFailed s'il échoue ou est annulé,
        TimeoutError au-delà de `timeout` secondes (le job continue sur le serveur)."""
        t0 = time.monotonic()
        while True:
            j = self.job(job_id)
            if j["status"] == "done":
                return j["result"]
            if j["status"] in ("error", "cancelled", "interrupted"):
                raise JobFailed(j)
            if timeout is not None and time.monotonic() - t0 > timeout:
                raise TimeoutError(f"Le job {job_id} n'est pas terminé après {timeout} s.")
            time.sleep(poll)

    # ---------- prédiction ----------
    def predict(self, name: str, row: Optional[dict] = None, rows: Optional[list] = None,
                version: Optional[int] = None) -> dict:
        """Prédit une ligne (`row`) ou plusieurs (`rows`) avec la version promue (sinon la plus récente),
        ou `version`. Renvoie {model, version, prediction(s), probabilities, warnings}."""
        if (row is None) == (rows is None):
            raise ValueError("Donne soit row (une ligne), soit rows (une liste de lignes).")
        body = {"row": row} if row is not None else {"rows": list(rows)}
        return self._call("POST", f"/predict/{parse.quote(name)}", body, params={"version": version})
