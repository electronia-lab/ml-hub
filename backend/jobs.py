"""Exécution des entraînements (et comparaisons) en arrière-plan.

Chaque job est enregistré dans storage/jobs/<id>.json à chaque changement d'état. Au démarrage du
serveur (restore), les jobs terminés retrouvent leur statut ; ceux qui étaient en attente ou en cours
ont été interrompus par l'arrêt : ils passent en erreur avec `interrupted: true`. Ils ne sont pas
relancés automatiquement (un job qui aurait fait tomber le serveur recommencerait) : POST /jobs/{id}/retry
les relance à la demande.

Annulation : un job en attente est annulé tout de suite. Un job en cours tourne dans un processus de
calcul séparé (worker.py), qui est tué dans le dixième de seconde : le calcul s'arrête net et rien n'est
enregistré. L'enregistrement du modèle et l'annulation
s'excluent (verrou) : soit le modèle est enregistré et l'annulation est refusée, soit rien n'est écrit.
"""
from contextlib import contextmanager
import json
import logging
import os
import threading
import time
import uuid
from concurrent.futures import ThreadPoolExecutor

import sqlalchemy as sa

import db
import storage
import worker

log = logging.getLogger("mlhub.jobs")
_executor = ThreadPoolExecutor(max_workers=2)
_lock = threading.Lock()
_jobs: dict[str, dict] = {}
KEEP = 200   # nombre de jobs conservés sur disque (les plus anciens sont effacés)
INTERRUPTED = "Interrompu par un redémarrage du serveur : relance l'opération."
CANCELLED = "Annulé à ta demande : rien n'a été enregistré."
CRASHED = ("Le calcul s'est arrêté brutalement (mémoire insuffisante ?) : rien n'a été enregistré. "
           "Essaie avec moins de lignes, moins d'arbres ou sans recherche automatique.")
FINISHED = ("done", "error", "cancelled")
_commit_lock = threading.Lock()   # l'enregistrement final et l'annulation ne se croisent jamais
# Chaque changement d'état est écrit sur le disque AVANT d'être visible (GET /jobs/{id}), et les écritures
# passent une par une : le fichier d'un job n'a jamais de retard sur ce que l'API a montré, et deux
# écritures du même job (fin du calcul et annulation, par exemple) ne peuvent plus arriver dans le
# désordre. Ordre des verrous : _commit_lock, puis _disk_lock, puis _lock.
_disk_lock = threading.Lock()
# Fonctions appelées avec l'état final de chaque job terminé par son exécution (webhooks…) ; une erreur de
# l'une d'elles est notée dans les logs, sans changer le job.
_on_finish = []


def on_finish(fn):
    _on_finish.append(fn)


def _finished(job_id: str):
    job = get(job_id)
    for fn in list(_on_finish):
        try:
            fn(job)
        except Exception:
            log.exception("Job %s : notification de fin impossible", job_id)


class Cancelled(Exception):
    pass


class Control:
    """Passé à la fonction du job : `check()` aux points de contrôle, `commit()` autour de l'écriture finale."""
    PROGRESS_EVERY = 0.5   # secondes au moins entre deux écritures de la progression (même étape)

    def __init__(self, job_id: str):
        self.job_id = job_id
        self._last = (None, 0.0)   # étape et moment de la dernière progression enregistrée

    def cancelled(self) -> bool:
        with _lock:
            return bool(_jobs[self.job_id].get("cancel_requested"))

    def check(self):
        if self.cancelled():
            raise Cancelled()

    def progress(self, data: dict):
        """Avancement du calcul (essais d'une recherche…), visible dans GET /jobs/{id} sous `progress`.
        Les mises à jour rapprochées d'une même étape sont espacées ; rien n'est écrit après la fin du job
        ou une demande d'annulation."""
        now = time.monotonic()
        phase = data.get("phase")
        if phase == self._last[0] and now - self._last[1] < self.PROGRESS_EVERY:
            return
        self._last = (phase, now)
        _change(self.job_id, lambda j: {"progress": data}
                if j and j["status"] == "running" and not j.get("cancel_requested") and not j.get("committed")
                else None)

    @contextmanager
    def commit(self):
        with _commit_lock:
            self.check()
            yield
            with _lock:
                _jobs[self.job_id]["committed"] = True


def jobs_dir():
    # Placé à côté de storage/models (suit MLHUB_STORAGE et les dossiers temporaires des tests).
    return storage.MODELS.parent / "jobs"


def _save(job: dict):
    """Enregistre l'état du job : en base (référence), puis en copie dans jobs/<id>.json (écriture atomique :
    un arrêt brutal ne laisse jamais un fichier à moitié écrit)."""
    data = storage._json_safe(job)
    try:
        with storage._db().begin() as c:
            values = {"status": str(job["status"]), "created_at": float(job["created_at"]), "data": data}
            if not c.execute(db.jobs.update().where(db.jobs.c.id == job["id"]).values(**values)).rowcount:
                c.execute(db.jobs.insert().values(id=job["id"], **values))
    except Exception:  # le job continue même si la base refuse l'écriture
        log.exception("Impossible d'enregistrer le job %s dans la base", job["id"])
    d = jobs_dir()
    try:
        d.mkdir(parents=True, exist_ok=True)
        tmp = d / f"{job['id']}.json.tmp"
        tmp.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
        os.replace(tmp, d / f"{job['id']}.json")
    except OSError:
        log.exception("Impossible d'enregistrer le job %s", job["id"])


def _change(job_id: str, change):
    """`change(job)` renvoie les champs à modifier (None : rien à faire) ou lève une exception.
    Le nouvel état est écrit sur le disque, puis rendu visible. Renvoie le nouvel état (ou None)."""
    with _disk_lock:
        with _lock:
            fields = change(_jobs.get(job_id))
            if fields is None:
                return None
            new = {**_jobs[job_id], **fields}
        _save(new)
        with _lock:
            _jobs[job_id].update(fields)
        return new


def _prune():
    with _disk_lock, _lock:
        old = sorted(_jobs.values(), key=lambda j: j["created_at"], reverse=True)[KEEP:]
        gone = [j["id"] for j in old if j["status"] in FINISHED]
        for job_id in gone:
            _jobs.pop(job_id, None)
            (jobs_dir() / f"{job_id}.json").unlink(missing_ok=True)
        if gone:
            with storage._db().begin() as c:
                c.execute(db.jobs.delete().where(db.jobs.c.id.in_(gone)))


def restore() -> int:
    """Recharge les jobs enregistrés (à appeler au démarrage). Renvoie le nombre de jobs interrompus."""
    d = jobs_dir()
    interrupted = 0
    eng = storage._db()
    db.import_files(storage.MODELS.parent)    # jobs/*.json pas encore en base (versions d'avant la base)
    with eng.connect() as c:
        saved = [r.data for r in c.execute(sa.select(db.jobs.c.data))]
    for job in saved:
        if not isinstance(job, dict) or "id" not in job:
            continue
        job_id = job["id"]
        with _disk_lock:
            if job.get("status") in ("queued", "running"):
                job.update(status="error", error=INTERRUPTED, interrupted=True, finished_at=time.time())
                _save(job)
                interrupted += 1
            with _lock:
                _jobs.setdefault(job_id, job)
    for p in d.glob("*.json.tmp") if d.exists() else []:   # écriture coupée par un arrêt brutal
        p.unlink(missing_ok=True)
    _prune()
    return interrupted


def submit(fn, meta: dict) -> str:
    job_id = uuid.uuid4().hex[:12]
    job = {"id": job_id, "status": "queued", "meta": meta,
           "created_at": time.time(), "started_at": None,
           "finished_at": None, "result": None, "error": None, "cancel_requested": False}
    with _disk_lock:
        _save(dict(job))
        with _lock:
            _jobs[job_id] = job

    def run():
        # annulé pendant l'attente : on n'y touche plus
        if _change(job_id, lambda j: None if j["status"] == "cancelled"
                   else {"status": "running", "started_at": time.time()}) is None:
            return
        try:
            result = fn(Control(job_id))
            _update(job_id, status="done", result=result, finished_at=time.time())
        except Cancelled:
            _update(job_id, status="cancelled", error=CANCELLED, finished_at=time.time())
        except ValueError as e:
            _update(job_id, status="error", error=str(e), finished_at=time.time())
        except worker.Crashed:
            log.error("Job %s : le processus de calcul s'est arrêté brutalement", job_id)
            _update(job_id, status="error", finished_at=time.time(), error=CRASHED)
        except Exception as e:  # erreur inattendue : on garde la trace complète dans les logs
            log.exception("Job %s en échec", job_id)
            _update(job_id, status="error", finished_at=time.time(),
                    error=f"Erreur interne ({type(e).__name__}) : {e}")
        _finished(job_id)

    _executor.submit(run)
    _prune()
    return job_id


def max_queued() -> int:
    """MLHUB_MAX_QUEUED : jobs en attente au plus (20 par défaut, 0 : sans limite). Au-delà, refus (429)."""
    try:
        return max(0, int(os.environ.get("MLHUB_MAX_QUEUED", "20")))
    except ValueError:
        return 20


def queue_full() -> bool:
    n = max_queued()
    if not n:
        return False
    with _lock:
        return sum(1 for j in _jobs.values() if j["status"] == "queued") >= n


def _update(job_id: str, **fields):
    _change(job_id, lambda j: fields)


def clear_finished() -> int:
    """Efface l'historique des jobs terminés (réussis ou en échec). Les jobs en cours sont gardés."""
    with _lock:
        done = [j["id"] for j in _jobs.values() if j["status"] in FINISHED]
        for job_id in done:
            _jobs.pop(job_id, None)
    for job_id in done:
        (jobs_dir() / f"{job_id}.json").unlink(missing_ok=True)
    return len(done)


def cancel(job_id: str) -> dict:
    """Annule un job en attente, ou demande l'arrêt d'un job en cours. LookupError : inconnu ;
    ValueError : déjà terminé (ou modèle déjà enregistré)."""
    def change(job):
        if not job:
            raise LookupError(job_id)
        if job["status"] in FINISHED or job.get("committed"):
            raise ValueError("Ce job est déjà terminé : il n'y a plus rien à annuler.")
        if job["status"] == "queued":
            return dict(status="cancelled", error=CANCELLED, cancel_requested=True, finished_at=time.time())
        return {"cancel_requested": True}

    with _commit_lock:
        return _change(job_id, change)


def retry_request(job_id: str) -> dict:
    """Renvoie la méta d'un job interrompu ou annulé, pour le relancer. LookupError / ValueError sinon."""
    job = get(job_id)
    if not job:
        raise LookupError(job_id)
    if not (job["status"] == "cancelled" or job.get("interrupted")):
        raise ValueError("Seul un job interrompu par un redémarrage ou annulé peut être relancé.")
    if job.get("retried_as"):
        raise ValueError("Ce job a déjà été relancé.")
    if not (job.get("meta") or {}).get("request"):
        raise ValueError("Ce job est trop ancien pour être relancé (sa demande n'a pas été gardée) : relance-le à la main.")
    return job["meta"]


def mark_retried(job_id: str, new_id: str):
    _change(job_id, lambda j: {"retried_as": new_id} if j else None)


def get(job_id: str):
    with _lock:
        job = _jobs.get(job_id)
        return dict(job) if job else None


def recent(limit: int = 20):
    with _lock:
        return sorted(_jobs.values(), key=lambda j: j["created_at"], reverse=True)[:limit]
