"""Alertes de dérive : surveille les lignes envoyées à la prédiction (table `drift_alerts`).

Chaque prédiction est comparée à la répartition des données d'entraînement (drift.compare, indice PSI) :
- un lot d'au moins 30 lignes (fichier CSV, ou `rows` de l'API) est jugé à lui seul ;
- les petits envois (une ligne à la fois, typiquement) sont cumulés en mémoire, par version, dans une fenêtre
  des 500 dernières lignes, jugée toutes les 200 nouvelles lignes (source « flux »). La fenêtre est perdue au
  redémarrage ; elle ne quitte jamais la mémoire du serveur.

Quand une colonne au moins atteint le niveau d'alerte (`MLHUB_DRIFT_ALERT` : `forte`, par défaut, PSI ≥ 0,25 ;
`moderee` : dès 0,1 ; `off` : jamais), une alerte est enregistrée avec les colonnes en cause, notée
`drift_alert` dans le journal d'activité, et montrée dans la fiche jusqu'à ce qu'on la marque comme vue. Une
même version ne reçoit pas plus d'une alerte non vue du même niveau par 24 heures. La surveillance ne fait
jamais échouer une prédiction.
"""
import logging
import os
import threading
from collections import deque
from datetime import datetime, timedelta
from typing import Optional

import sqlalchemy as sa

import audit
import db
import drift
import storage
import trainer

log = logging.getLogger("mlhub.driftwatch")
WINDOW = 500          # lignes gardées par version pour le flux
EVAL_EVERY = 200      # nouvelles lignes du flux entre deux jugements
DEDUP_HOURS = 24
RANK = {"stable": 0, "modérée": 1, "forte": 2}
_windows: dict = {}   # (nom, version) → {"rows": deque, "new": int}
_lock = threading.Lock()
_listeners = []       # fonctions appelées avec chaque alerte enregistrée (webhooks…)


def _db():
    return db.engine(storage.MODELS.parent)


def min_level() -> Optional[int]:
    v = os.environ.get("MLHUB_DRIFT_ALERT", "forte").strip().lower()
    if v in ("off", "0", "non", "no", "false"):
        return None
    return 1 if v in ("moderee", "modérée", "moderate") else 2


def _alert_from(card: dict, report: dict, source: str, user: Optional[str]):
    lvl = min_level()
    if lvl is None or report.get("skipped"):
        return None
    cols = [c for c in report["columns"] if RANK[c["level"]] >= lvl]
    if not cols:
        return None
    level = max((c["level"] for c in cols), key=RANK.get)
    name, version = card["name"], card["version"]
    since = (datetime.now() - timedelta(hours=DEDUP_HOURS)).isoformat(timespec="seconds")
    t = db.drift_alerts.c
    with _db().begin() as c:
        if c.execute(sa.select(t.id).where(t.model_name == name, t.version == version, t.level == level,
                                           t.acknowledged_at.is_(None), t.at >= since)).first():
            return None   # déjà signalé récemment et pas encore vu
        cols = [{k: col.get(k) for k in ("name", "level", "psi", "share", "detail")} for col in cols]
        from storage import _json_safe
        alert = {"at": datetime.now().isoformat(timespec="seconds"), "model_name": name, "version": version,
                 "level": level, "n_rows": int(report["n_rows"]), "source": source, "username": user,
                 "columns": _json_safe(cols)}
        alert["id"] = c.execute(db.drift_alerts.insert().values(**alert)).inserted_primary_key[0]
    audit.record("drift_alert", user, f"{name} v{version}", None,
                 {"level": level, "columns": [x["name"] for x in cols], "rows": alert["n_rows"], "source": source})
    for fn in list(_listeners):
        try:
            fn(alert)
        except Exception:
            log.exception("Alerte de dérive : notification impossible")
    return alert


def observe(card: dict, rows: list[dict], user: Optional[str] = None, report: Optional[dict] = None,
            source: Optional[str] = None, frame=None):
    """Après une prédiction réussie. `report` : comparaison déjà calculée pour ces lignes (fichier CSV).
    Renvoie l'alerte créée, ou None. Ne lève jamais d'exception."""
    try:
        if min_level() is None or not rows:
            return None
        if report is not None or len(rows) >= drift.MIN_ROWS:
            if report is None:
                report = drift.compare(card, trainer.rows_frame(card, rows) if frame is None else frame)
            return _alert_from(card, report, source or "lot", user)
        key = (card["name"], card["version"])
        with _lock:
            w = _windows.setdefault(key, {"rows": deque(maxlen=WINDOW), "new": 0})
            w["rows"].extend(rows)
            w["new"] += len(rows)
            if w["new"] < EVAL_EVERY or len(w["rows"]) < drift.MIN_ROWS:
                return None
            w["new"] = 0
            window = list(w["rows"])
        return _alert_from(card, drift.compare(card, trainer.rows_frame(card, window)), "flux", user)
    except Exception:
        log.exception("Surveillance de la dérive impossible pour %s v%s", card.get("name"), card.get("version"))
        return None


def forget(name: str, version: Optional[int] = None):
    """Version supprimée ou modèle renommé : la fenêtre en mémoire n'a plus de sens."""
    with _lock:
        for k in [k for k in _windows if k[0] == name and (version is None or k[1] == version)]:
            _windows.pop(k, None)


def alerts(name: Optional[str] = None, include_seen: bool = False, limit: int = 50) -> list[dict]:
    t = db.drift_alerts.c
    q = sa.select(db.drift_alerts).order_by(t.id.desc()).limit(max(1, min(int(limit), 500)))
    if name is not None:
        q = q.where(t.model_name == storage.slug(name))
    if not include_seen:
        q = q.where(t.acknowledged_at.is_(None))
    with _db().connect() as c:
        return [dict(r._mapping) for r in c.execute(q)]


def acknowledge(name: str, user: Optional[str]) -> int:
    """Marque comme vues toutes les alertes du modèle. Renvoie leur nombre."""
    t = db.drift_alerts.c
    with _db().begin() as c:
        return c.execute(db.drift_alerts.update().where(t.model_name == storage.slug(name),
                                                        t.acknowledged_at.is_(None))
                         .values(acknowledged_at=datetime.now().isoformat(timespec="seconds"),
                                 acknowledged_by=user)).rowcount


def rename_model(old: str, new: str):
    with _db().begin() as c:
        c.execute(db.drift_alerts.update().where(db.drift_alerts.c.model_name == storage.slug(old))
                  .values(model_name=storage.slug(new)))
    forget(storage.slug(old))


def delete_for_model(name: str, version: Optional[int] = None):
    t = db.drift_alerts.c
    q = db.drift_alerts.delete().where(t.model_name == storage.slug(name))
    if version is not None:
        q = q.where(t.version == version)
    with _db().begin() as c:
        c.execute(q)
    forget(storage.slug(name), version)
