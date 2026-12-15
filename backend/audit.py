"""Journal d'activité : qui a fait quoi, quand (table `audit_log`).

Enregistré par un middleware ASGI (`AuditMiddleware`) après chaque requête qui change quelque chose
(POST, PUT, PATCH, DELETE), chaque export de modèle, et chaque refus d'accès (401, 403), avec le compte connecté
(ou rien quand MLHUB_AUTH est éteint), l'action (nom de la route), la cible (paramètres du chemin), le code de
réponse et l'adresse du client. Une route peut ajouter des détails (par exemple le nombre de lignes prédites)
dans `request.state.audit`. Les connexions (réussies ou non) sont notées par la route elle-même, avec le nom
saisi. Les mots de passe, clés et contenus de fichiers ne sont jamais enregistrés.

Les lignes de plus de `MLHUB_AUDIT_DAYS` jours (365 par défaut, 0 : jamais effacées) sont supprimées de temps
en temps. Une erreur d'écriture du journal n'empêche jamais la requête d'aboutir.
"""
import logging
import os
import threading
import time
from datetime import datetime, timedelta
from typing import Optional

import sqlalchemy as sa
from anyio import to_thread

import db
import storage

log = logging.getLogger("mlhub.audit")

# Lectures (GET) notées quand même : sortie d'un modèle complet du serveur.
AUDITED_READS = {"export_model", "model_dataset"}   # téléchargements notés
# Routes POST qui ne changent rien (calculs de contrôle) : pas notées.
SKIPPED = {"excel_sheets", "leak_check", "explain_prediction", "auth_login"}
MAX_LIMIT = 500
_PRUNE_EVERY = 500
_count = 0
_count_lock = threading.Lock()
# Listes des comptes et des actions du journal (filtres de la page) : deux SELECT DISTINCT sur toute la
# table, gardés quelques secondes au lieu d'être recalculés à chaque page.
_FILTERS_TTL = 30.0
_filters: dict = {}          # url de la base → (instant, comptes, actions)
_filters_lock = threading.Lock()


def _db():
    return db.engine(storage.MODELS.parent)


def _keep_days() -> int:
    try:
        return max(0, int(os.environ.get("MLHUB_AUDIT_DAYS", "365")))
    except ValueError:
        return 365


def record(action: str, user: Optional[str] = None, target: Optional[str] = None, status: Optional[int] = None,
           details: Optional[dict] = None, client: Optional[str] = None):
    """Ajoute une ligne au journal. Ne lève jamais d'exception."""
    global _count
    try:
        from storage import _json_safe
        with _db().begin() as c:
            c.execute(db.audit_log.insert().values(
                at=datetime.now().isoformat(timespec="seconds"), username=user, action=action[:60],
                target=(target or "")[:300] or None, status=status, client=(client or "")[:100] or None,
                details=_json_safe(details) if details else None))
        with _count_lock:
            _count += 1
            prune_now = _count % _PRUNE_EVERY == 0
        if prune_now:
            prune()
        with _filters_lock:   # filtres en cache : on y ajoute ce qui vient d'être noté
            for key, (at, users, actions) in list(_filters.items()):
                _filters[key] = (at, sorted(set(users) | ({user} if user else set())),
                                 sorted(set(actions) | {action[:60]}))
    except Exception:
        log.exception("Journal d'activité : écriture impossible (%s)", action)


def prune() -> int:
    days = _keep_days()
    if not days:
        return 0
    limit = (datetime.now() - timedelta(days=days)).isoformat(timespec="seconds")
    with _db().begin() as c:
        return c.execute(db.audit_log.delete().where(db.audit_log.c.at < limit)).rowcount or 0


def entries(user: Optional[str] = None, action: Optional[str] = None, before: Optional[int] = None,
            limit: int = 100, refused: bool = False) -> dict:
    """Lignes les plus récentes d'abord. `before` : id de la dernière ligne déjà lue (page suivante)."""
    limit = max(1, min(int(limit), MAX_LIMIT))
    t = db.audit_log
    q = sa.select(t).order_by(t.c.id.desc()).limit(limit + 1)
    if user:
        q = q.where(t.c.username == user)
    if action:
        q = q.where(t.c.action == action)
    if before is not None:
        q = q.where(t.c.id < before)
    if refused:
        q = q.where(t.c.status.in_((401, 403, 429)))
    eng = _db()
    with eng.connect() as c:
        rows = list(c.execute(q))
    users, actions = _filter_values(eng)
    more = len(rows) > limit
    items = [{"id": r.id, "at": r.at, "user": r.username, "action": r.action, "target": r.target,
              "status": r.status, "client": r.client, "details": r.details} for r in rows[:limit]]
    return {"items": items, "more": more, "users": sorted(users), "actions": sorted(actions)}


def _filter_values(eng) -> tuple[list[str], list[str]]:
    key, now = str(eng.url), time.monotonic()
    with _filters_lock:
        hit = _filters.get(key)
        if hit and now - hit[0] < _FILTERS_TTL:
            return hit[1], hit[2]
    t = db.audit_log
    with eng.connect() as c:
        users = [r.username for r in c.execute(sa.select(t.c.username).distinct()) if r.username]
        actions = [r.action for r in c.execute(sa.select(t.c.action).distinct())]
    with _filters_lock:
        _filters[key] = (now, users, actions)
    return users, actions


def _target(path_params: dict) -> Optional[str]:
    if not path_params:
        return None
    if "name" in path_params:
        v = path_params.get("version")
        return f"{path_params['name']}" + (f" v{v}" if v is not None else "")
    if "hook_id" in path_params:
        return f"webhook {path_params['hook_id']}"
    if "sched_id" in path_params:
        return f"planification {path_params['sched_id']}"
    return ", ".join(f"{k}={v}" for k, v in path_params.items())


class AuditMiddleware:
    """Middleware ASGI : note la requête une fois la réponse envoyée (voir l'en-tête du module)."""

    def __init__(self, inner):
        self.inner = inner

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.inner(scope, receive, send)
        status = {}

        async def send_wrapper(message):
            if message["type"] == "http.response.start":
                status["code"] = message["status"]
            await send(message)

        try:
            await self.inner(scope, receive, send_wrapper)
        finally:
            # Écriture en base hors de la boucle asyncio : un INSERT (ou un ménage du journal) ne bloque
            # jamais les autres requêtes. La réponse est déjà partie.
            await to_thread.run_sync(self._after, scope, status.get("code"))

    @staticmethod
    def _after(scope, code):
        endpoint = scope.get("endpoint")
        if endpoint is None or code is None:
            return
        name = getattr(endpoint, "__name__", "?")
        method = scope.get("method", "GET")
        refused = code in (401, 403, 429)
        if name in SKIPPED and not refused:
            return
        if method in ("GET", "HEAD", "OPTIONS") and name not in AUDITED_READS and not refused:
            return
        state = scope.get("state") or {}
        if state.get("audit_skip"):
            return
        user = state.get("user")
        client = scope.get("client")
        record(name, user["username"] if user else None, _target(scope.get("path_params") or {}), code,
               state.get("audit"), client[0] if client else None)
