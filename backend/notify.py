"""Webhooks : appel HTTP (POST JSON) vers des adresses choisies par un administrateur (table `webhooks`).

Événements :
- `train.succeeded` : un entraînement (y compris réentraînement, ensemble, passage planifié) a créé une version ;
- `train.failed` : un entraînement s'est terminé en erreur ou a été annulé ;
- `drift.alert` : une alerte de dérive a été enregistrée (driftwatch.py) ;
- `ping` : envoi d'essai (bouton « Tester »).

Corps envoyé : `{"event", "sent_at", "data"}`. En-têtes : `X-MLHub-Event` et `X-MLHub-Signature`
(`sha256=` suivi du HMAC-SHA256 du corps avec le secret du webhook), pour que le destinataire vérifie que
l'appel vient bien de ce serveur. Les envois partent en arrière-plan (jamais d'attente pour l'entraînement ou
la prédiction), avec un second essai 5 s plus tard si le destinataire ne répond pas ou répond 5xx. Le résultat
du dernier envoi est gardé (code HTTP ou erreur) ; un échec est noté `webhook_failed` dans le journal d'activité.
Seuls les administrateurs configurent les webhooks : le serveur appelle les adresses indiquées, y compris sur le
réseau local. En mode public (`MLHUB_PUBLIC=1`, ou `MLHUB_WEBHOOK_ALLOW_PRIVATE=0`), les adresses privées, locales
et réservées sont refusées, à l'enregistrement comme à chaque envoi, et les redirections ne sont pas suivies
(security.py).
"""
import hashlib
import hmac
import json
import logging
import secrets
import threading
import time
from concurrent.futures import ThreadPoolExecutor, wait
from datetime import datetime
from typing import Optional
from urllib import error, request
from urllib.parse import urlparse

import sqlalchemy as sa

import audit
import db
import security
import storage

log = logging.getLogger("mlhub.notify")
EVENTS = {"train.succeeded": "Entraînement réussi", "train.failed": "Entraînement en échec ou annulé",
          "drift.alert": "Alerte de dérive"}
TIMEOUT = 10
RETRY_DELAY = 5
_executor = ThreadPoolExecutor(max_workers=2, thread_name_prefix="mlhub-webhook")
_pending = set()
_pending_lock = threading.Lock()


def _db():
    return db.engine(storage.MODELS.parent)


def _public(r) -> dict:
    return dict(r._mapping)


def validate(cfg: dict, partial: bool = False) -> dict:
    out = {}
    if not partial or "name" in cfg:
        name = str(cfg.get("name") or "").strip()
        if not name:
            raise ValueError("Donne un nom au webhook.")
        out["name"] = name[:100]
    if not partial or "url" in cfg:
        url = str(cfg.get("url") or "").strip()
        u = urlparse(url)
        if u.scheme not in ("http", "https") or not u.hostname:
            raise ValueError("L'adresse doit commencer par http:// ou https:// et nommer un serveur.")
        if len(url) > 1000:
            raise ValueError("Adresse trop longue (1000 caractères au plus).")
        security.check_webhook_url(url)
        out["url"] = url
    if not partial or "events" in cfg:
        events = list(dict.fromkeys(cfg.get("events") or []))
        unknown = [e for e in events if e not in EVENTS]
        if unknown or not events:
            raise ValueError("Choisis au moins un événement parmi : " + ", ".join(EVENTS) + ".")
        out["events"] = events
    if "enabled" in cfg:
        out["enabled"] = bool(cfg["enabled"])
    return out


def list_hooks() -> list[dict]:
    with _db().connect() as c:
        return [_public(r) for r in c.execute(sa.select(db.webhooks).order_by(db.webhooks.c.id))]


def get(hook_id: int) -> dict:
    with _db().connect() as c:
        r = c.execute(sa.select(db.webhooks).where(db.webhooks.c.id == hook_id)).first()
    if r is None:
        raise LookupError(hook_id)
    return _public(r)


def create(cfg: dict, user: Optional[str]) -> dict:
    v = validate(cfg)
    v.setdefault("enabled", True)
    with _db().begin() as c:
        hook_id = c.execute(db.webhooks.insert().values(
            secret="whsec_" + secrets.token_urlsafe(24), created_by=user,
            created_at=datetime.now().isoformat(timespec="seconds"), **v)).inserted_primary_key[0]
    return get(hook_id)


def update(hook_id: int, cfg: dict) -> dict:
    get(hook_id)
    v = validate(cfg, partial=True)
    if cfg.get("new_secret"):
        v["secret"] = "whsec_" + secrets.token_urlsafe(24)
    if v:
        with _db().begin() as c:
            c.execute(db.webhooks.update().where(db.webhooks.c.id == hook_id).values(**v))
    return get(hook_id)


def delete(hook_id: int):
    get(hook_id)
    with _db().begin() as c:
        c.execute(db.webhooks.delete().where(db.webhooks.c.id == hook_id))


def sign(secret: str, body: bytes) -> str:
    return "sha256=" + hmac.new(secret.encode("utf-8"), body, hashlib.sha256).hexdigest()


class _NoRedirect(request.HTTPRedirectHandler):
    """Mode public : une redirection pourrait renvoyer vers une adresse interne ; elle n'est pas suivie."""

    def redirect_request(self, *args, **kwargs):
        return None


_no_redirect = request.build_opener(_NoRedirect)


def _post(hook: dict, event: str, body: bytes):
    """Un envoi : (code HTTP ou None, message d'erreur ou None)."""
    try:
        security.check_webhook_url(hook["url"])    # nom résolu de nouveau : il a pu changer depuis l'enregistrement
    except ValueError as e:
        return None, str(e)
    opener = request.urlopen if security.webhook_private_allowed() else _no_redirect.open
    req = request.Request(hook["url"], data=body, method="POST", headers={
        "Content-Type": "application/json", "User-Agent": "ML-Hub-Webhook/1",
        "X-MLHub-Event": event, "X-MLHub-Signature": sign(hook["secret"], body)})
    try:
        with opener(req, timeout=TIMEOUT) as r:
            return r.status, None
    except error.HTTPError as e:
        return e.code, f"réponse {e.code} {e.reason}"
    except (error.URLError, OSError) as e:
        reason = getattr(e, "reason", e)
        return None, f"pas de réponse : {reason}"


def deliver(hook: dict, event: str, data: dict, retry: bool = True) -> dict:
    """Envoie l'événement et note le résultat. Renvoie {status, error}."""
    from storage import _json_safe
    body = json.dumps({"event": event, "sent_at": datetime.now().isoformat(timespec="seconds"),
                       "data": _json_safe(data)}, ensure_ascii=False).encode("utf-8")
    status, err = _post(hook, event, body)
    if retry and (status is None or status >= 500):
        time.sleep(RETRY_DELAY)
        status, err = _post(hook, event, body)
    ok = status is not None and 200 <= status < 300
    if status is not None and not ok and err is None:
        err = f"réponse {status}"
    with _db().begin() as c:
        c.execute(db.webhooks.update().where(db.webhooks.c.id == hook["id"]).values(
            last_at=datetime.now().isoformat(timespec="seconds"), last_event=event, last_status=status,
            last_error=None if ok else (err or "échec")[:500]))
    if not ok and event != "ping":
        audit.record("webhook_failed", None, hook["name"], status, {"event": event, "error": err})
    return {"status": status, "error": None if ok else err}


def emit(event: str, data: dict):
    """Envoie l'événement à chaque webhook actif qui l'a choisi, en arrière-plan. Ne lève jamais d'exception."""
    try:
        hooks = [h for h in list_hooks() if h["enabled"] and event in (h["events"] or [])]
    except Exception:
        log.exception("Webhooks illisibles : événement %s non envoyé", event)
        return
    for h in hooks:
        fut = _executor.submit(_safe_deliver, h, event, data)
        with _pending_lock:
            _pending.add(fut)
        fut.add_done_callback(lambda f: _discard(f))


def _discard(f):
    with _pending_lock:
        _pending.discard(f)


def _safe_deliver(hook, event, data):
    try:
        deliver(hook, event, data)
    except Exception:
        log.exception("Webhook %s : envoi impossible", hook.get("id"))


def flush(timeout: float = 30):
    """Attend la fin des envois en cours (tests, arrêt du serveur)."""
    with _pending_lock:
        pending = list(_pending)
    wait(pending, timeout=timeout)


def job_finished(job: dict):
    """Fin d'un job (jobs.on_finish) : seuls les entraînements sont notifiés."""
    meta = job.get("meta") or {}
    if meta.get("kind") != "train":
        return
    req = meta.get("request") or {}
    data = {"job_id": job["id"], "status": job["status"], "model_name": meta.get("model_name"),
            "algorithm": meta.get("algorithm"), "dataset": meta.get("dataset"), "target": req.get("target"),
            "user": meta.get("user"), "schedule": meta.get("schedule"),
            "started_at": job.get("started_at"), "finished_at": job.get("finished_at")}
    if job["status"] == "done":
        data["result"] = job.get("result")
        emit("train.succeeded", data)
    else:
        data["error"] = job.get("error")
        emit("train.failed", data)


def drift_alert(alert: dict):
    emit("drift.alert", alert)
