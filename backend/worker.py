"""Processus de calcul : les entraînements et validations croisées tournent hors du serveur.

Pourquoi : un thread ne peut pas être arrêté de force, un processus si. L'annulation coupe donc le calcul
immédiatement, même au milieu d'une longue recherche d'hyperparamètres ; un calcul qui ferait planter
Python (mémoire épuisée…) n'emporte plus le serveur avec lui.

Fonctionnement : POOL_SIZE processus sont démarrés au premier job puis réutilisés (démarrer Python et
scikit-learn prend plusieurs secondes sous Windows). Chacun reçoit une tâche (nom de fonction + arguments),
calcule et renvoie le résultat. Le serveur ne fait qu'attendre : à l'annulation, il tue le processus et
ses sous-processus (validation croisée en parallèle), puis en démarre un neuf. L'enregistrement du modèle
reste fait par le serveur, jamais par un processus qu'on pourrait tuer en pleine écriture.
"""
import importlib
import logging
import multiprocessing as mp
import os
import queue
import signal
import subprocess
import sys
import threading
import traceback

log = logging.getLogger("mlhub.worker")

POOL_SIZE = 2
POLL = 0.1          # secondes entre deux regards sur l'annulation
TEST_HOOK = None    # tests seulement : ("module:fonction", argument) appelé dans le processus avant la tâche
# MLHUB_INPROCESS=1 : calcul dans le serveur lui-même, annulation aux points de contrôle seulement
# (ancien fonctionnement ; utilisé par les tests, qui remplacent des fonctions du serveur).
INPROCESS = os.environ.get("MLHUB_INPROCESS") == "1"

_ctx = mp.get_context("spawn")
_free: "queue.Queue[_Worker]" = queue.Queue()
_all: set = set()
_lock = threading.Lock()
_started = False


class Crashed(Exception):
    """Le processus de calcul s'est arrêté sans répondre."""


# ---------- côté processus de calcul ----------
def _train_task(df, req: dict, checkpoint=None, progress=None):
    """`df` : le tableau, ou le chemin de la copie figée du dataset (relue ici : le serveur ne garde pas le
    tableau en mémoire pendant l'attente, et ne le recopie pas vers le processus de calcul)."""
    import trainer
    if isinstance(df, str):
        import storage
        df = storage.read_csv_source(df)
    return trainer.train(df, req["target"], req["algorithm"], req["params"], req["task"], req["test_size"],
                         req["exclude_columns"], req["balance_classes"], req.get("search"), req.get("split"),
                         checkpoint=checkpoint, threshold=req.get("threshold"), auto=req.get("auto"),
                         text_cols=req.get("text_columns"), progress=progress)


def _cv_task(df, cards, k, mode, dataset_id, checkpoint=None, progress=None):
    import crossval
    return crossval.run(df, cards, k, mode, dataset_id, checkpoint=checkpoint)


TASKS = {"train": _train_task, "cv": _cv_task}


def _loop(conn):
    if os.name != "nt":
        os.setpgrp()            # son propre groupe : on peut le tuer avec ses sous-processus
    import trainer, crossval    # noqa: F401  chargés une fois pour toutes
    while True:
        try:
            msg = conn.recv()
        except (EOFError, OSError):
            return
        name, args, hook = msg
        try:
            if hook:
                mod, fn = hook[0].split(":")
                getattr(importlib.import_module(mod), fn)(hook[1])
            # progression (essais d'une recherche Optuna…) : envoyée au serveur pendant le calcul
            conn.send(("ok", TASKS[name](*args, progress=lambda data: conn.send(("progress", data)))))
        except ValueError as e:
            conn.send(("value_error", str(e)))
        except Exception as e:   # erreur inattendue : trace complète dans les logs du serveur
            conn.send(("error", f"{type(e).__name__} : {e}", traceback.format_exc()))


# ---------- côté serveur ----------
class _Worker:
    def __init__(self):
        self.conn, child = _ctx.Pipe()
        self.proc = _ctx.Process(target=_loop, args=(child,), daemon=True, name="mlhub-calcul")
        self.proc.start()
        child.close()

    def kill(self):
        pid = self.proc.pid
        try:
            if os.name == "nt":
                subprocess.run(["taskkill", "/T", "/F", "/PID", str(pid)], capture_output=True, timeout=30)
            else:
                os.killpg(pid, signal.SIGKILL)
        except (OSError, subprocess.SubprocessError, ProcessLookupError):
            pass
        self.proc.kill()
        self.proc.join(5)
        self.conn.close()


def _spawn():
    w = _Worker()
    with _lock:
        _all.add(w)
    _free.put(w)


def _ensure_started():
    global _started
    with _lock:
        if _started:
            return
        _started = True
    for _ in range(POOL_SIZE):
        _spawn()


def _replace(w: _Worker):
    with _lock:
        _all.discard(w)
    w.kill()
    threading.Thread(target=_spawn, daemon=True).start()


def run(name: str, args: tuple, cancelled, progress=None):
    """Exécute la tâche dans un processus de calcul. `cancelled()` est consulté toutes les POLL secondes :
    s'il devient vrai, le processus est tué et jobs.Cancelled levée. ValueError : erreur prévisible
    (message en français) ; Crashed : le processus est mort ; RuntimeError : erreur inattendue.
    `progress(data)` : appelé dans le serveur à chaque avancement signalé par la tâche (dict JSON)."""
    def forward(data):
        if progress:
            try:
                progress(data)
            except Exception:   # un suivi impossible n'arrête pas le calcul
                log.exception("Progression non enregistrée")
    from jobs import Cancelled
    if INPROCESS:
        def check():
            if cancelled():
                raise Cancelled()
        return TASKS[name](*args, checkpoint=check, progress=forward)
    _ensure_started()
    w = None
    while w is None:             # attend un processus libre (en démarrage après une annulation)
        if cancelled():
            raise Cancelled()
        try:
            w = _free.get(timeout=POLL)
        except queue.Empty:
            continue
        if not w.proc.is_alive():
            _replace(w)
            w = None
    try:
        w.conn.send((name, args, TEST_HOOK))
        while True:
            while not w.conn.poll(POLL):
                if cancelled():
                    _replace(w)
                    w = None
                    raise Cancelled()
                if not w.proc.is_alive():
                    _replace(w)
                    w = None
                    raise Crashed()
            msg = w.conn.recv()
            if msg[0] != "progress":
                break
            if cancelled():   # plus de suivi une fois l'annulation demandée : le processus va être tué
                continue
            forward(msg[1])
    except (EOFError, OSError, BrokenPipeError):
        if w is not None:
            _replace(w)
        raise Crashed()
    _free.put(w)
    if msg[0] == "ok":
        return msg[1]
    if msg[0] == "value_error":
        raise ValueError(msg[1])
    log.error("Calcul en échec :\n%s", msg[2])   # trace complète pour le diagnostic
    raise RuntimeError(msg[1])


def shutdown():
    global _started
    with _lock:
        workers = list(_all)
        _all.clear()
        _started = False
    while not _free.empty():
        try:
            _free.get_nowait()
        except queue.Empty:
            break
    for w in workers:
        w.kill()
