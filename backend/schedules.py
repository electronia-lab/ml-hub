"""Réentraînements planifiés (table `schedules`).

Une planification réentraîne un modèle à intervalle régulier (tous les N jours, à une heure donnée, dans le fuseau
horaire de la personne qui l'a créée), avec les réglages de sa version promue (sinon la plus récente), comme
« Réentraîner… » dans la fiche. Les données viennent :
- soit toujours du même dataset (`source = "dataset"`) ;
- soit du plus récent import du même fichier (`source = "latest"` : « ventes », « ventes-2 », « ventes-3 »…
  donnent « ventes-3 ») ; avec `only_new`, le passage est sauté si aucun nouvel import n'est arrivé depuis.

Un fil du serveur (`start`) regarde toutes les 30 s les planifications arrivées à échéance. Chacune est
« réservée » en base avant d'être lancée (la date du passage suivant ne change que si elle n'a pas bougé
entre-temps) : deux serveurs sur la même base ne la lancent pas deux fois. Un passage manqué (serveur arrêté)
n'est pas rattrapé : la planification repart à la prochaine heure prévue. Le réentraînement est un job
ordinaire (suivi, annulation, journal d'activité) ; la nouvelle version porte `retrained_from.schedule`.
"""
import logging
import os
import re
import threading
import time
from datetime import datetime, timedelta, timezone
from typing import Callable, Optional
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import sqlalchemy as sa

import db
import storage

log = logging.getLogger("mlhub.schedules")
SOURCES = ("dataset", "latest")
MAX_DAYS = 365
_stop = threading.Event()
_thread = None


def _db():
    return db.engine(storage.MODELS.parent)


def _zone(tz: str):
    try:
        return ZoneInfo(tz)
    except (ZoneInfoNotFoundError, ValueError):
        return timezone.utc


def next_run(every_days: int, hour: int, tz: str, after: float, planned: Optional[float] = None) -> float:
    """Prochain passage (horodatage) strictement après `after`. `planned` : passage précédent prévu ; le suivant
    tombe `every_days` jours plus tard à la même heure locale (changements d'heure compris). Sans `planned`, ou
    si ce suivant est déjà passé (serveur arrêté), on prend la prochaine heure prévue après `after`."""
    zone = _zone(tz)
    if planned is not None:
        d = datetime.fromtimestamp(planned, zone).date() + timedelta(days=every_days)
        t = datetime(d.year, d.month, d.day, hour, tzinfo=zone).timestamp()
        if t > after:
            return t
    now = datetime.fromtimestamp(after, zone)
    t = datetime(now.year, now.month, now.day, hour, tzinfo=zone)
    if t.timestamp() <= after:
        d = now.date() + timedelta(days=1)
        t = datetime(d.year, d.month, d.day, hour, tzinfo=zone)
    return t.timestamp()


def family(ds_id: str) -> str:
    return re.sub(r"-\d+$", "", ds_id)


def latest_of(ds_id: str) -> Optional[str]:
    """Le plus récent import du même fichier que `ds_id` (lui compris), ou None s'il n'en reste aucun."""
    base = family(ds_id)
    same = [p for p in storage.DATASETS.glob("*.csv") if p.stem == base or re.fullmatch(re.escape(base) + r"-\d+", p.stem)]
    if not same:
        return None
    return max(same, key=lambda p: (p.stat().st_mtime, p.stem)).stem


def validate(cfg: dict) -> dict:
    out = {}
    source = cfg.get("source", "dataset")
    if source not in SOURCES:
        raise ValueError("Source des données : « dataset » (toujours le même) ou « latest » (le plus récent import).")
    ds = str(cfg.get("dataset_id") or "").strip()
    if not ds:
        raise ValueError("Choisis le dataset à utiliser.")
    if not (storage.DATASETS / f"{ds}.csv").exists():
        raise FileNotFoundError(f"Dataset '{ds}' introuvable.")
    try:
        every = int(cfg.get("every_days", 7))
        hour = int(cfg.get("hour", 3))
    except (TypeError, ValueError):
        raise ValueError("La fréquence (en jours) et l'heure doivent être des nombres entiers.") from None
    if not 1 <= every <= MAX_DAYS:
        raise ValueError(f"La fréquence doit être comprise entre 1 et {MAX_DAYS} jours.")
    if not 0 <= hour <= 23:
        raise ValueError("L'heure doit être comprise entre 0 et 23.")
    tz = str(cfg.get("tz") or "UTC")[:60]
    if _zone(tz) is timezone.utc and tz != "UTC":
        raise ValueError(f"Fuseau horaire inconnu : {tz}.")
    out.update(source=source, dataset_id=ds, every_days=every, hour=hour, tz=tz,
               only_new=bool(cfg.get("only_new", True)), enabled=bool(cfg.get("enabled", True)))
    return out


def _row(r) -> dict:
    d = dict(r._mapping)
    if d.get("last_job_id"):
        import jobs
        j = jobs.get(d["last_job_id"])
        d["last_job"] = {"status": j["status"], "error": j.get("error"), "result": j.get("result")} if j else None
    return d


def list_for(name: Optional[str] = None) -> list[dict]:
    q = sa.select(db.schedules).order_by(db.schedules.c.id)
    if name is not None:
        q = q.where(db.schedules.c.model_name == storage.slug(name))
    with _db().connect() as c:
        return [_row(r) for r in c.execute(q)]


def get(sched_id: int) -> dict:
    with _db().connect() as c:
        r = c.execute(sa.select(db.schedules).where(db.schedules.c.id == sched_id)).first()
    if r is None:
        raise LookupError(sched_id)
    return _row(r)


def create(name: str, cfg: dict, user: Optional[str]) -> dict:
    name = storage.slug(name)
    card = storage.load_card(name, storage.resolve_version(name))   # le modèle doit exister (sinon 404)
    if card.get("external"):
        raise ValueError("Ce modèle a été entraîné ailleurs puis importé : ML Hub ne peut pas le réentraîner.")
    v = validate(cfg)
    v["next_run_at"] = next_run(v["every_days"], v["hour"], v["tz"], time.time())
    with _db().begin() as c:
        sched_id = c.execute(db.schedules.insert().values(
            model_name=name, created_by=user, created_at=datetime.now().isoformat(timespec="seconds"), **v
        )).inserted_primary_key[0]
    return get(sched_id)


def update(sched_id: int, cfg: dict) -> dict:
    cur = get(sched_id)
    v = validate({**{k: cur[k] for k in ("source", "dataset_id", "every_days", "hour", "tz", "only_new", "enabled")},
                  **cfg})
    if any(v[k] != cur[k] for k in ("every_days", "hour", "tz")) or (v["enabled"] and not cur["enabled"]):
        v["next_run_at"] = next_run(v["every_days"], v["hour"], v["tz"], time.time())
    with _db().begin() as c:
        c.execute(db.schedules.update().where(db.schedules.c.id == sched_id).values(**v))
    return get(sched_id)


def delete(sched_id: int):
    get(sched_id)
    with _db().begin() as c:
        c.execute(db.schedules.delete().where(db.schedules.c.id == sched_id))


def rename_model(old: str, new: str):
    with _db().begin() as c:
        c.execute(db.schedules.update().where(db.schedules.c.model_name == storage.slug(old))
                  .values(model_name=storage.slug(new)))


def delete_for_model(name: str) -> int:
    with _db().begin() as c:
        return c.execute(db.schedules.delete().where(db.schedules.c.model_name == storage.slug(name))).rowcount


def dataset_for(s: dict) -> str:
    """Dataset du passage ; ValueError (avec la raison) s'il n'y a rien à faire ou rien de possible."""
    if s["source"] == "latest":
        ds = latest_of(s["dataset_id"])
        if ds is None:
            raise FileNotFoundError(f"Aucun import de « {family(s['dataset_id'])} » ne reste.")
        if s["only_new"] and s.get("last_dataset") == ds:
            raise SkipRun(f"Pas de nouvelles données depuis le dernier passage ({ds}).")
        return ds
    if not (storage.DATASETS / f"{s['dataset_id']}.csv").exists():
        raise FileNotFoundError(f"Dataset '{s['dataset_id']}' introuvable.")
    return s["dataset_id"]


class SkipRun(Exception):
    """Passage sauté volontairement (pas de nouvelles données) : ce n'est pas une erreur."""


def _finish(sched_id: int, **values):
    with _db().begin() as c:
        c.execute(db.schedules.update().where(db.schedules.c.id == sched_id).values(last_run_at=time.time(), **values))


def run(s: dict, launch: Callable[[dict, str], str]) -> dict:
    """Un passage : choisit le dataset et lance le réentraînement (`launch(planification, dataset)` → job_id)."""
    try:
        ds = dataset_for(s)
        job_id = launch(s, ds)
    except SkipRun as e:
        _finish(s["id"], last_status="skipped", last_message=str(e)[:500])
    except (ValueError, LookupError, OSError) as e:   # FileNotFoundError compris
        _finish(s["id"], last_status="error", last_message=str(e)[:500])
    except Exception as e:   # jamais d'arrêt du fil pour une planification
        log.exception("Planification %s en échec", s["id"])
        _finish(s["id"], last_status="error", last_message=f"Erreur interne ({type(e).__name__}) : {e}"[:500])
    else:
        _finish(s["id"], last_status="launched", last_message=None, last_dataset=ds, last_job_id=job_id)
    return get(s["id"])


def run_due(launch: Callable[[dict, str], str], now: Optional[float] = None) -> int:
    """Lance les planifications arrivées à échéance. Renvoie le nombre de passages faits."""
    now = time.time() if now is None else now
    t = db.schedules.c
    with _db().connect() as c:
        due = [dict(r._mapping) for r in c.execute(
            sa.select(db.schedules).where(t.enabled.is_(True), t.next_run_at <= now).order_by(t.next_run_at))]
    n = 0
    for s in due:
        nxt = next_run(s["every_days"], s["hour"], s["tz"], now, planned=s["next_run_at"])
        with _db().begin() as c:   # réservation : un seul serveur lance ce passage
            claimed = c.execute(db.schedules.update().where(t.id == s["id"], t.next_run_at == s["next_run_at"])
                                .values(next_run_at=nxt)).rowcount
        if claimed:
            run(s, launch)
            n += 1
    return n


def _loop(launch, every: float):
    while not _stop.wait(every):
        try:
            run_due(launch)
        except Exception:
            log.exception("Planifications : vérification impossible")


def start(launch: Callable[[dict, str], str]):
    """Démarre le fil des planifications (MLHUB_SCHEDULER=0 pour ne pas le démarrer)."""
    global _thread
    if os.environ.get("MLHUB_SCHEDULER", "1").strip().lower() in ("0", "false", "no", "off"):
        log.warning("Planifications désactivées (MLHUB_SCHEDULER=0).")
        return
    _stop.clear()
    _thread = threading.Thread(target=_loop, args=(launch, 30.0), name="mlhub-schedules", daemon=True)
    _thread.start()


def stop():
    _stop.set()
