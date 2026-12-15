"""Tests A/B : une part des prédictions de l'API simple (sans numéro de version) va à une version candidate.

Un test par modèle à la fois. Pendant le test, `POST /api/v1/predict/{name}` sans `?version=` envoie chaque
appel au candidat avec la probabilité `share`, sinon à la version de contrôle (la version par défaut au
lancement). Avec `ab_key` (identifiant d'un client, d'un dossier…), le tirage est stable : la même clé va
toujours au même bras. La réponse indique le bras (`ab_test: {id, arm, version}`).

Par bras, on compte les appels, les lignes, le temps de calcul et la répartition des prédictions (classes,
ou moyenne et écart-type). Quand la vraie valeur est connue plus tard, le programme la renvoie
(`POST /api/v1/ab-tests/{id}/feedback`) : on calcule alors l'exactitude (classification) ou l'erreur absolue
moyenne et la RMSE (régression) de chaque bras sur ces cas réels. Les compteurs sont gardés en mémoire et
écrits en base toutes les 20 prédictions, à chaque lecture et à l'arrêt du test (un arrêt brutal du serveur
peut perdre les derniers appels).
"""
import hashlib
import math
import random
import threading
import time
from datetime import datetime
from typing import Optional

import sqlalchemy as sa

import db
import storage

ARMS = ("control", "candidate")
FLUSH_EVERY = 20
t = db.ab_tests
_lock = threading.Lock()
_live: dict = {}     # id → {"row": dict, "dirty": int}  (tests en cours, compteurs à jour)


def _db():
    return db.engine(storage.MODELS.parent)


def _now():
    return datetime.now().isoformat(timespec="seconds")


def _empty_arm() -> dict:
    return {"requests": 0, "rows": 0, "ms": 0.0, "errors": 0, "classes": {}, "n": 0, "sum": 0.0, "sumsq": 0.0,
            "fb_n": 0, "fb_correct": 0, "fb_abs": 0.0, "fb_sq": 0.0}


def _load_running(name: str) -> Optional[dict]:
    with _db().connect() as c:
        r = c.execute(sa.select(t).where(t.c.model_name == storage.slug(name), t.c.status == "running")).first()
    return dict(r._mapping) if r else None


def _flush(test_id: int):
    with _lock:
        live = _live.get(test_id)
        if not live or not live["dirty"]:
            return
        stats = {a: dict(v, classes=dict(v["classes"])) for a, v in live["row"]["stats"].items()}
        live["dirty"] = 0
    with _db().begin() as c:
        c.execute(t.update().where(t.c.id == test_id).values(stats=stats))


def flush_all():
    for test_id in list(_live):
        _flush(test_id)


def _summary(row: dict, task: Optional[str]) -> dict:
    out = {k: row[k] for k in ("id", "model_name", "control_version", "candidate_version", "share", "status",
                               "outcome", "started_at", "stopped_at", "created_by")}
    arms = {}
    for arm in ARMS:
        s = row["stats"].get(arm) or _empty_arm()
        a = {"version": row[f"{arm}_version"], "requests": s["requests"], "rows": s["rows"], "errors": s["errors"],
             "ms_per_request": s["ms"] / s["requests"] if s["requests"] else None, "feedback": s["fb_n"]}
        if task == "classification":
            total = sum(s["classes"].values())
            a["classes"] = {k: v / total for k, v in sorted(s["classes"].items(), key=lambda kv: -kv[1])} if total else {}
            a["accuracy"] = s["fb_correct"] / s["fb_n"] if s["fb_n"] else None
        else:
            n = s["n"]
            a["mean"] = s["sum"] / n if n else None
            a["std"] = math.sqrt(max(0.0, s["sumsq"] / n - (s["sum"] / n) ** 2)) if n else None
            a["mae"] = s["fb_abs"] / s["fb_n"] if s["fb_n"] else None
            a["rmse"] = math.sqrt(s["fb_sq"] / s["fb_n"]) if s["fb_n"] else None
        arms[arm] = a
    out["arms"] = arms
    return out


def _task(name: str, version: int) -> Optional[str]:
    try:
        return storage.load_card(name, version)["task"]
    except FileNotFoundError:
        return None


def list_for(name: str) -> list[dict]:
    with _db().connect() as c:
        ids = [r.id for r in c.execute(sa.select(t.c.id).where(t.c.model_name == storage.slug(name),
                                                                t.c.status == "running"))]
    for i in ids:
        _flush(i)
    with _db().connect() as c:
        rows = [dict(r._mapping) for r in c.execute(
            sa.select(t).where(t.c.model_name == storage.slug(name)).order_by(t.c.id.desc()))]
    return [_summary(r, _task(r["model_name"], r["control_version"])) for r in rows]


def get(test_id: int) -> dict:
    _flush(test_id)
    with _db().connect() as c:
        r = c.execute(sa.select(t).where(t.c.id == test_id)).first()
    if r is None:
        raise LookupError(test_id)
    r = dict(r._mapping)
    return _summary(r, _task(r["model_name"], r["control_version"]))


def start(name: str, candidate: int, share: float, control: Optional[int], user: Optional[str]) -> dict:
    control = control if control is not None else storage.resolve_version(name)
    cards = [storage.load_card(name, v) for v in (control, candidate)]   # FileNotFoundError → 404
    if control == candidate:
        raise ValueError("La version candidate doit être différente de la version de contrôle "
                         f"(v{control}, la version par défaut).")
    if cards[0]["task"] != cards[1]["task"] or cards[0]["target"] != cards[1]["target"]:
        raise ValueError("Les deux versions doivent prédire la même cible, avec le même type de problème.")
    try:
        share = float(share)
    except (TypeError, ValueError):
        raise ValueError("Part du candidat invalide.")
    if not 0.01 <= share <= 0.99:
        raise ValueError("La part envoyée au candidat doit être entre 1 % et 99 %.")
    if _load_running(name):
        raise ValueError(f"Un test A/B est déjà en cours sur « {cards[0]['name']} » : arrête-le d'abord.")
    row = {"model_name": cards[0]["name"], "control_version": control, "candidate_version": candidate,
           "share": share, "status": "running", "started_at": _now(), "created_by": user,
           "stats": {a: _empty_arm() for a in ARMS}}
    with _db().begin() as c:
        row["id"] = c.execute(t.insert().values(**row)).inserted_primary_key[0]
    return get(row["id"])


def stop(test_id: int, outcome: str = "stopped") -> dict:
    _flush(test_id)
    with _lock:
        _live.pop(test_id, None)
    with _db().begin() as c:
        r = c.execute(sa.select(t).where(t.c.id == test_id)).first()
        if r is None:
            raise LookupError(test_id)
        if r.status != "running":
            raise ValueError("Ce test A/B est déjà arrêté.")
        c.execute(t.update().where(t.c.id == test_id).values(status="stopped", outcome=outcome, stopped_at=_now()))
    return get(test_id)


def route(name: str, ab_key: Optional[str] = None):
    """Version à utiliser pour un appel sans numéro : (version, bras, id du test) ou None sans test en cours."""
    slug = storage.slug(name)
    with _lock:
        live = next((l for l in _live.values() if l["row"]["model_name"] == slug), None)
    if live is None:
        row = _load_running(name)
        if row is None:
            return None
        with _lock:
            live = _live.setdefault(row["id"], {"row": row, "dirty": 0})
    row = live["row"]
    if ab_key:
        h = int(hashlib.sha256(f"{row['id']}:{ab_key}".encode()).hexdigest()[:8], 16) / 0xFFFFFFFF
    else:
        h = random.random()
    arm = "candidate" if h < row["share"] else "control"
    return row[f"{arm}_version"], arm, row["id"]


def record(test_id: int, arm: str, task: str, preds: Optional[list], started: float, error: bool = False):
    """Compte un appel routé par `route` (après la prédiction, réussie ou non)."""
    with _lock:
        live = _live.get(test_id)
        if live is None:
            return
        s = live["row"]["stats"].setdefault(arm, _empty_arm())
        s["requests"] += 1
        s["ms"] += (time.perf_counter() - started) * 1000
        if error:
            s["errors"] += 1
        else:
            s["rows"] += len(preds)
            if task == "classification":
                for p in preds:
                    s["classes"][str(p)] = s["classes"].get(str(p), 0) + 1
            else:
                for p in preds:
                    if isinstance(p, (int, float)) and math.isfinite(p):
                        s["n"] += 1
                        s["sum"] += p
                        s["sumsq"] += p * p
        live["dirty"] += 1
        due = live["dirty"] >= FLUSH_EVERY
    if due:
        _flush(test_id)


def feedback(test_id: int, items: list[dict]) -> dict:
    """Vraies valeurs connues après coup : [{arm, prediction, actual}]. Renvoie le test à jour."""
    test = get(test_id)
    if test["status"] != "running":
        raise ValueError("Ce test A/B est arrêté : il ne reçoit plus de retours.")
    task = _task(test["model_name"], test["control_version"])
    if not items:
        raise ValueError("Envoie au moins un retour : {arm, prediction, actual}.")
    if len(items) > 10_000:
        raise ValueError("10 000 retours au plus par appel.")
    parsed = []
    for i, it in enumerate(items, 1):
        arm = it.get("arm")
        if arm not in ARMS:
            raise ValueError(f"Retour {i} : « arm » doit valoir control ou candidate.")
        if "prediction" not in it or "actual" not in it or it["actual"] is None:
            raise ValueError(f"Retour {i} : « prediction » et « actual » sont attendus.")
        if task != "classification":
            try:
                p, a = float(it["prediction"]), float(it["actual"])
            except (TypeError, ValueError):
                raise ValueError(f"Retour {i} : nombres attendus pour une régression.")
            if not (math.isfinite(p) and math.isfinite(a)):
                raise ValueError(f"Retour {i} : nombres finis attendus.")
            parsed.append((arm, p, a))
        else:
            parsed.append((arm, str(it["prediction"]), str(it["actual"])))
    with _lock:
        live = _live.setdefault(test_id, {"row": _raw(test_id), "dirty": 0})
        for arm, p, a in parsed:
            s = live["row"]["stats"].setdefault(arm, _empty_arm())
            s["fb_n"] += 1
            if task == "classification":
                s["fb_correct"] += int(p == a)
            else:
                s["fb_abs"] += abs(p - a)
                s["fb_sq"] += (p - a) ** 2
        live["dirty"] += 1
    return get(test_id)


def _raw(test_id: int) -> dict:
    with _db().connect() as c:
        return dict(c.execute(sa.select(t).where(t.c.id == test_id)).first()._mapping)


def on_version_deleted(name: str, version: Optional[int] = None):
    """Version (ou modèle) supprimée : le test qui l'utilise s'arrête."""
    row = _load_running(name)
    if row and (version is None or version in (row["control_version"], row["candidate_version"])):
        stop(row["id"], "version_deleted")


def rename_model(old: str, new: str):
    flush_all()
    with _lock:
        for k in [k for k, l in _live.items() if l["row"]["model_name"] == storage.slug(old)]:
            _live.pop(k)
    with _db().begin() as c:
        c.execute(t.update().where(t.c.model_name == storage.slug(old)).values(model_name=storage.slug(new)))


def delete_for_model(name: str):
    on_version_deleted(name)
    with _db().begin() as c:
        c.execute(t.delete().where(t.c.model_name == storage.slug(name)))


def reset_memory():
    with _lock:
        _live.clear()
