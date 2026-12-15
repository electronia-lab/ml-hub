import json
import os
import re
import time
import logging
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any, Optional

import numpy as np
import pandas as pd
from fastapi import (APIRouter, Depends, FastAPI, File, Request, Form, HTTPException, Response, UploadFile,
                     WebSocket)
from fastapi.responses import FileResponse, HTMLResponse, RedirectResponse
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field, ValidationError
from starlette.concurrency import run_in_threadpool

import abtest
import audit
import auth
import autoselect
import crossval
import drift
import dsmerge
import comments
import driftwatch
import notify
import ensemble
import examples
import explain
import external
import history
import rare
import realtime
import schedules
import security
import jobs
import registry
import report
import storage
import textcols
import threshold
import trainer
import transfer
import worker
from validation import validate_rows

@asynccontextmanager
async def lifespan(_app):
    # base de données (PostgreSQL si DATABASE_URL, sinon SQLite) : créée et remplie depuis les fichiers
    # d'avant au premier démarrage, puis statuts des jobs d'avant le redémarrage
    security.check_startup()   # MLHUB_PUBLIC=1 : authentification et secret des jetons obligatoires
    n = jobs.restore()
    if n:
        logging.getLogger("mlhub").warning("%d job(s) interrompu(s) par le redémarrage.", n)
    auth.bootstrap()     # MLHUB_AUTH sans aucun compte : premier administrateur (MLHUB_ADMIN_PASSWORD)
    trainer.init_optuna_storage()   # MLHUB_OPTUNA_STORE=1 : tables d'Optuna, lues par optuna-dashboard
    schedules.start(scheduled_retrain)   # réentraînements planifiés (MLHUB_SCHEDULER=0 : désactivés)
    realtime.start()     # pont MQTT vers le broker du réseau local, si MLHUB_MQTT_HOST est défini
    yield
    realtime.stop()      # pont MQTT, puis dernières mesures écrites en base
    schedules.stop()
    notify.flush(10)     # derniers webhooks en cours d'envoi
    abtest.flush_all()   # compteurs des tests A/B
    worker.shutdown()    # arrête les processus de calcul avec le serveur


# Toutes les routes sont sous /api/v1 ; documentation interactive (OpenAPI) : /api/v1/docs.
API_PREFIX = "/api/v1"

app = FastAPI(title="ML Hub", version="1", lifespan=lifespan,
              docs_url=f"{API_PREFIX}/docs", redoc_url=f"{API_PREFIX}/redoc",
              openapi_url=f"{API_PREFIX}/openapi.json",
              swagger_ui_oauth2_redirect_url=f"{API_PREFIX}/docs/oauth2-redirect")
# Origines autorisées : serveur Vite de développement par défaut, aucune en mode public (MLHUB_CORS_ORIGINS).
app.add_middleware(CORSMiddleware, allow_origins=security.cors_origins(),
                   allow_methods=["*"], allow_headers=["*"])
# Routes protégées quand MLHUB_AUTH est activé (auth.py) : jeton de connexion ou clé d'API, puis droit du rôle
# (PREDICT : lecteur et plus ; TRAIN : data analyst et admin ; ADMIN). Ouvertes à tous sinon.
router = APIRouter(dependencies=[Depends(auth.authenticated)])
public = APIRouter()   # toujours accessibles : état de l'authentification, connexion
# WebSocket (hors description OpenAPI) : authentification et droit contrôlés dans la route (auth.websocket_user).
sockets = APIRouter()
PREDICT = [Depends(auth.need("predict"))]
TRAIN = [Depends(auth.need("train"))]
ADMIN = [Depends(auth.need("admin"))]


class LegacyPaths:
    """Anciennes adresses (sans /api/v1, ou /v1/... de l'API simple) : redirection permanente 308, qui garde
    la méthode et le corps de la requête. Les programmes qui appelaient /v1/predict/<nom> continuent de marcher.
    Middleware ASGI pur : les gros envois de fichiers ne sont pas mis en mémoire."""

    def __init__(self, inner):
        self.inner = inner

    async def __call__(self, scope, receive, send):
        path = scope.get("path", "")
        if scope["type"] != "http" or path in ("", "/") or path == API_PREFIX or path.startswith(API_PREFIX + "/"):
            return await self.inner(scope, receive, send)
        new = API_PREFIX + (path[3:] if path == "/v1" or path.startswith("/v1/") else path)
        query = scope.get("query_string", b"").decode("latin-1")
        await RedirectResponse(new + (f"?{query}" if query else ""), status_code=308)(scope, receive, send)


app.add_middleware(audit.AuditMiddleware)   # journal d'activité (audit.py)
app.add_middleware(LegacyPaths)
app.add_middleware(security.HiddenDocs, prefix=API_PREFIX)   # MLHUB_DOCS=0 (défaut en mode public) : pas de /docs


def _wrap(fn):
    try:
        return fn()
    except FileNotFoundError as e:
        raise HTTPException(404, str(e))
    except storage.TooLarge as e:
        raise HTTPException(413, str(e))
    except ValueError as e:
        raise HTTPException(400, str(e))


def _check_imports():
    """403 si l'import de modèles est fermé (MLHUB_ALLOW_IMPORT=0, défaut en mode public)."""
    if not security.imports_allowed():
        raise HTTPException(403, "L'import de modèles est désactivé sur ce serveur (MLHUB_ALLOW_IMPORT=0) : un "
                                 "fichier pickle exécute du code à son chargement.")


def _check_size(file: UploadFile, limit: Optional[int] = None):
    """413 si le fichier reçu dépasse la limite (MLHUB_MAX_UPLOAD_MB par défaut)."""
    limit = storage.max_upload_bytes() if limit is None else limit
    size = file.size
    if size is None:
        file.file.seek(0, 2)
        size = file.file.tell()
        file.file.seek(0)
    if limit and size > limit:
        raise HTTPException(413, str(storage.too_large(limit)))


# Les routes qui reçoivent un fichier sont de simples `def` : FastAPI les exécute dans un fil à part, si bien
# qu'une lecture de CSV, une conversion Excel ou un chargement de modèle ne bloque jamais les autres requêtes
# (une route `async def` qui calcule fige tout le serveur, healthcheck compris).


@router.get("/algorithms", dependencies=PREDICT)
def algorithms(task: str = "classification"):
    if task not in ("classification", "regression"):
        raise HTTPException(400, "task doit valoir 'classification' ou 'regression'.")
    return registry.list_algorithms(task)


@router.get("/datasets", dependencies=TRAIN)
def datasets():
    return storage.list_datasets()


def _excel_or_none(file: UploadFile, sheet: Optional[str]):
    """Classeur Excel : (CSV converti, feuille, plusieurs feuilles). CSV : None. 400 si illisible."""
    _check_size(file)
    try:
        if not storage.is_excel(file.filename, file.file):
            return None
        return storage.excel_to_csv(file.file, sheet)
    except ValueError as e:
        raise HTTPException(400, str(e))


@router.post("/datasets/excel-sheets", dependencies=PREDICT)
def excel_sheets(file: UploadFile = File(...)):
    """Feuilles non vides d'un classeur Excel, pour choisir celle à importer."""
    _check_size(file)
    try:
        if not storage.is_excel(file.filename, file.file):
            raise HTTPException(400, "Ce fichier n'est pas un classeur Excel (.xlsx).")
        return {"sheets": storage.excel_sheets(file.file)}
    except ValueError as e:
        raise HTTPException(400, str(e))


@router.post("/datasets", dependencies=TRAIN)
def upload_dataset(file: UploadFile = File(...), sheet: Optional[str] = None):
    excel = _excel_or_none(file, sheet)
    if excel:
        content, sheet_name, several = excel
        stem = Path(file.filename or "classeur").stem
        ds_id = _wrap(lambda: storage.save_dataset(f"{stem}-{sheet_name}" if several else stem, content))
    else:
        # copie sur le disque par morceaux : le fichier n'est jamais entièrement en mémoire
        ds_id = _wrap(lambda: storage.save_dataset(file.filename or "dataset.csv", file.file))
    try:
        storage.load_dataset(ds_id)
    except Exception as e:
        (storage.DATASETS / f"{ds_id}.csv").unlink(missing_ok=True)
        raise HTTPException(400, f"Fichier illisible : un CSV ou un classeur Excel (.xlsx) est attendu ({e}).")
    return {"id": ds_id}


@router.get("/datasets/{ds_id}", dependencies=TRAIN)
def dataset_info(ds_id: str, target: Optional[str] = None):
    def run():
        df = storage.load_dataset(ds_id)
        base = df.drop(columns=[target]) if target in df.columns else df
        auto = {i["name"]: i["reason"] for i in trainer.select_features(base)[1]}
        info = {
            "id": ds_id,
            "n_rows": len(df),
            "columns": [{"name": c, "kind": trainer.feature_kind(df[c]),
                         "n_unique": int(df[c].nunique()),
                         "n_missing": int(df[c].isna().sum()),
                         "auto_ignore": auto.get(c),
                         # texte libre écarté d'office, utilisable en mots-clés si l'utilisateur le coche
                         "text_candidate": auto.get(c) == trainer.TEXT_REASON} for c in df.columns],
            "preview": json.loads(df.head(5).to_json(orient="records")),
        }
        task = None
        if target and target in df.columns:
            task = info["suggested_task"] = trainer.detect_task(df[target].dropna())
            if df[target].nunique() <= 20:
                info["target_classes"] = threshold.classes_of(df[target])
        # catégories très rares parmi les colonnes catégorielles utilisables (signalées, jamais modifiées)
        cats = [c["name"] for c in info["columns"]
                if c["kind"] == "categorical" and not c["auto_ignore"] and c["name"] != target]
        info["rare"] = rare.check(df, target, task, cats)
        return info
    return _wrap(run)


class MergeRequest(BaseModel):
    left: str                                     # dataset de référence : une ligne du résultat par ligne
    right: str                                    # dataset dont la ligne la plus proche dans le temps est ajoutée
    tolerance_ms: float = 5.0                     # écart maximal entre les deux horodatages
    left_on: Optional[str] = None                 # colonne de temps (devinée si absente : timestamp, ts, time…)
    right_on: Optional[str] = None
    direction: str = "nearest"                    # nearest, backward (ligne de droite antérieure) ou forward
    unit: str = "auto"                            # horodatages numériques : auto, s, ms, us ou ns
    name: Optional[str] = Field(None, max_length=100)


@router.post("/datasets/merge", status_code=201, dependencies=TRAIN)
def merge_datasets(req: MergeRequest, request: Request):
    """Fusionne deux datasets par horodatage (merge_asof) en un nouveau dataset."""
    out = _wrap(lambda: dsmerge.merge_by_timestamp(req.left, req.right, req.tolerance_ms, req.left_on,
                                                   req.right_on, req.direction, req.unit, req.name))
    request.state.audit = {"dataset": out["id"], "rows": out["n_rows"], "matched": out["n_matched"]}
    return out


@router.delete("/datasets/{ds_id}", status_code=204, dependencies=TRAIN)
def delete_dataset(ds_id: str):
    _wrap(lambda: storage.delete_dataset(ds_id))


class SearchConfig(BaseModel):
    method: str = "random"              # random (RandomizedSearchCV) ou optuna (recherche bayésienne)
    n_iter: int = 20                    # combinaisons (random) ou essais Optuna
    cv: int = 5
    scoring: Optional[str] = None


class AutoConfig(BaseModel):
    algorithms: list[str] = []          # vide : tous les algorithmes de la tâche
    cv: int = 5
    scoring: Optional[str] = None


class SplitConfig(BaseModel):
    method: str = "random"              # random ou chronological
    time_column: Optional[str] = None   # obligatoire en chronologique


class ThresholdConfig(BaseModel):
    method: str                          # manual, f1, recall, cost (ou default : seuil standard)
    positive_class: Optional[str] = None
    value: Optional[float] = None        # manual
    min_recall: Optional[float] = None   # recall (entre 0 et 1)
    fn_cost: Optional[float] = None      # cost : coût d'un cas raté, une fausse alerte coûtant 1


class TrainRequest(BaseModel):
    dataset_id: str
    target: str
    algorithm: str
    task: str
    model_name: str = Field(min_length=1)
    params: dict[str, Any] = {}
    test_size: float = Field(0.2, gt=0.05, lt=0.6)
    exclude_columns: list[str] = []
    text_columns: list[str] = []          # texte libre à utiliser en mots-clés (sinon écarté)
    balance_classes: bool = False
    search: Optional[SearchConfig] = None
    split: Optional[SplitConfig] = None
    threshold: Optional[ThresholdConfig] = None
    auto: Optional[AutoConfig] = None   # algorithm = "auto" : choix de l'algorithme par validation croisée
    retrained_from: Optional[dict[str, Any]] = None   # rempli par POST /models/{name}/{version}/retrain


def _check_queue():
    if jobs.queue_full():
        raise HTTPException(429, f"Trop de calculs en attente ({jobs.max_queued()}) : attends qu'une partie se "
                                 "termine, ou annule ceux qui ne servent plus.", headers={"Retry-After": "30"})


def _who(request: Optional[Request]) -> Optional[str]:
    """Nom du compte connecté (MLHUB_AUTH), noté dans les jobs et les fiches ; None sans authentification."""
    user = getattr(request.state, "user", None) if request is not None else None
    return user["username"] if user else None


@router.post("/train", status_code=202, dependencies=TRAIN)
def train(req: TrainRequest, request: Request):
    """Valide la demande, puis lance l'entraînement en arrière-plan. Suivre avec GET /jobs/{id}."""
    return start_training(req, _who(request))


def start_training(req: TrainRequest, who: Optional[str], origin: Optional[dict] = None) -> dict:
    """Validation immédiate (400/404), puis job d'entraînement. `who` : compte noté dans la fiche et le job ;
    `origin` : informations en plus dans le job (planification…)."""
    _check_queue()

    def prepare():
        df = storage.load_dataset(req.dataset_id)
        trainer.validate_training(df, req.target, req.task, req.test_size)
        trainer.check_exclusions(df, req.target, req.exclude_columns)
        textcols.validate(df, req.target, req.exclude_columns, req.text_columns)
        if req.algorithm == autoselect.AUTO:
            autoselect.validate(req.task, req.auto.model_dump() if req.auto else None, req.balance_classes)
            if req.search:   # l'algorithme n'est pas encore connu : on vérifie les nombres
                trainer.validate_search("random_forest", req.task, req.search.model_dump())
        elif req.algorithm == ensemble.ENSEMBLE:
            if req.search:
                raise ValueError("La recherche de paramètres ne s'applique pas à un ensemble : "
                                 "chaque membre garde les paramètres indiqués.")
            ensemble.validate(req.task, req.params, req.balance_classes)
        else:
            registry.build_estimator(req.algorithm, req.task, req.params, req.balance_classes)
            if req.search:
                trainer.validate_search(req.algorithm, req.task, req.search.model_dump())
        trainer.validate_split(df, req.target, req.task, req.test_size, req.split.model_dump() if req.split else None)
        trainer.validate_threshold(df, req.target, req.task,
                                   "random_forest" if req.algorithm == autoselect.AUTO else req.algorithm,
                                   {} if req.algorithm == autoselect.AUTO else req.params, req.balance_classes,
                                   req.threshold.model_dump() if req.threshold else None)
        return df, storage.snapshot_dataset(req.dataset_id)   # fichier exact gardé pour cette version
    df, snap = _wrap(prepare)
    # Le processus de calcul relit la copie figée du dataset (même contenu, gardée tant que le job n'est pas
    # fini) : le serveur ne garde pas le tableau en mémoire pendant l'attente et ne le recopie pas.
    source = df if worker.INPROCESS else str(storage.snapshot_path(snap["sha256"]))
    del df

    def work(ctl):
        # Calcul dans un processus séparé : l'annulation le tue sur-le-champ (worker.py).
        pipe, card = worker.run("train", (source, req.model_dump()), ctl.cancelled, ctl.progress)
        card["dataset"] = req.dataset_id
        card["dataset_sha256"], card["dataset_bytes"] = snap["sha256"], snap["bytes"]
        if req.retrained_from:
            card["retrained_from"] = req.retrained_from
        if who:
            card["created_by"] = who
        with ctl.commit():   # rien n'est écrit si l'annulation est arrivée avant
            saved = storage.save_model(req.model_name, pipe, card)
        audit.record("model_saved", who, f"{saved['name']} v{saved['version']}", 200,
                     {"algorithm": saved["algorithm"], "dataset": req.dataset_id})
        return {"name": saved["name"], "version": saved["version"], "algorithm": saved["algorithm"]}

    job_id = jobs.submit(work, {"kind": "train", "request": req.model_dump(),
                                "model_name": req.model_name, "algorithm": req.algorithm,
                                "dataset": req.dataset_id, "dataset_sha256": snap["sha256"], "user": who,
                                **(origin or {})})
    return {"job_id": job_id}


class RetrainRequest(BaseModel):
    dataset_id: str


def retrain_request(card: dict, dataset_id: str) -> TrainRequest:
    """Demande d'entraînement qui reprend les réglages d'une version : mêmes colonnes, algorithme, paramètres
    retenus, pondération, part de test, découpage et objectif de seuil ; seules les lignes changent."""
    if card.get("external"):
        raise ValueError("Ce modèle a été entraîné ailleurs puis importé : ML Hub ne connaît pas ses réglages "
                         "d'entraînement et ne peut pas le réentraîner.")
    df = storage.load_dataset(dataset_id)
    target = card["target"]
    if target not in df.columns:
        raise ValueError(f"La colonne à prédire « {target} » est absente de ce dataset.")
    features = [f["name"] for f in card["features"]]
    missing = [c for c in features if c not in df.columns]
    if missing:
        raise ValueError("Colonnes utilisées par le modèle absentes de ce dataset : " + ", ".join(missing) + ".")
    split = card.get("split") or {}
    if split.get("method") == "chronological" and split.get("time_column") not in df.columns:
        raise ValueError(f"La colonne de temps « {split.get('time_column')} » est absente de ce dataset.")
    thr = card.get("threshold")
    spec = registry.ALGORITHMS.get(card["algorithm"], {}).get("params", {})
    if card["algorithm"] == ensemble.ENSEMBLE:   # la composition de l'ensemble est reprise telle quelle
        spec = {"members": None}
    return TrainRequest(
        dataset_id=dataset_id, target=target, algorithm=card["algorithm"], task=card["task"],
        model_name=card["name"], params={k: v for k, v in (card.get("params") or {}).items() if k in spec},
        test_size=card.get("test_size") or 0.2,
        exclude_columns=[c for c in df.columns if c != target and c not in features],
        text_columns=[f["name"] for f in card["features"] if f["type"] == "text"],
        balance_classes=bool(card.get("balance_classes")),
        split=SplitConfig(method="chronological", time_column=split["time_column"])
        if split.get("method") == "chronological" else None,
        threshold=ThresholdConfig(**{k: thr.get(k) for k in ("method", "positive_class", "value", "min_recall", "fn_cost")})
        if thr else None,
        retrained_from={"name": card["name"], "version": card["version"], "dataset": card.get("dataset")},
    )


@router.post("/models/{name}/{version}/retrain", status_code=202, dependencies=TRAIN)
def retrain(name: str, version: int, req: RetrainRequest, request: Request):
    """Nouvelle version du modèle, entraînée sur un autre dataset avec les mêmes réglages. Suivre avec GET /jobs/{id}."""
    card = _wrap(lambda: storage.load_card(name, version))
    return train(_wrap(lambda: retrain_request(card, req.dataset_id)), request)


class ModelRef(BaseModel):
    name: str
    version: int


class EnsembleMember(BaseModel):
    # Soit une version existante (son algorithme et ses paramètres retenus), soit un algorithme du registre.
    name: Optional[str] = None
    version: Optional[int] = None
    algorithm: Optional[str] = None
    params: dict[str, Any] = {}


class EnsembleRequest(BaseModel):
    model_name: str = Field(min_length=1)
    reference: ModelRef                  # données, cible, colonnes, pondération, part de test et découpage
    members: list[EnsembleMember]


def _same_split(a: dict, b: dict) -> bool:
    sa, sb = a.get("split") or {}, b.get("split") or {}
    return (sa.get("method", "random"), sa.get("time_column")) == (sb.get("method", "random"), sb.get("time_column")) \
        and abs((a.get("test_size") or 0.2) - (b.get("test_size") or 0.2)) < 1e-9


def ensemble_request(req: EnsembleRequest) -> TrainRequest:
    """Demande d'entraînement d'un ensemble : réglages de la version de référence, membres combinés.
    Les versions citées doivent venir du même dataset, de la même cible et du même découpage que la référence :
    l'ensemble est alors entraîné et mesuré sur exactement les mêmes lignes que chacune d'elles."""
    ref = storage.load_card(req.reference.name, req.reference.version)
    if not ref.get("dataset"):
        raise ValueError(f"{ref['name']} v{ref['version']} ne dit pas sur quel dataset il a été entraîné "
                         "(modèle importé) : choisis une autre version de référence.")
    members = []
    for m in req.members:
        if m.name is not None:
            if m.version is None:
                raise ValueError(f"Indique la version de « {m.name} ».")
            c = storage.load_card(m.name, m.version)
            where = f"{c['name']} v{c['version']}"
            if c["algorithm"] == ensemble.ENSEMBLE:
                raise ValueError(f"{where} est déjà un ensemble : un ensemble ne peut pas en contenir un autre.")
            if (c.get("dataset"), c["target"], c["task"]) != (ref["dataset"], ref["target"], ref["task"]):
                raise ValueError(f"{where} n'a pas été entraîné sur le même dataset avec la même cible que la référence.")
            if not _same_split(c, ref):
                raise ValueError(f"{where} n'a pas le même découpage entraînement / test que la référence.")
            members.append({"algorithm": c["algorithm"], "params": c.get("params") or {}})
        elif m.algorithm:
            members.append({"algorithm": m.algorithm, "params": m.params})
        else:
            raise ValueError("Chaque membre est une version (name, version) ou un algorithme (algorithm).")
    base = retrain_request(ref, ref["dataset"])
    return base.model_copy(update={
        "algorithm": ensemble.ENSEMBLE, "model_name": req.model_name,
        "params": ensemble.validate(ref["task"], {"members": members}, base.balance_classes),
        "threshold": None, "retrained_from": None})


@router.post("/ensembles", status_code=202, dependencies=TRAIN)
def create_ensemble(req: EnsembleRequest, request: Request):
    """Entraîne un modèle qui combine plusieurs modèles (vote ou moyenne). Suivre avec GET /jobs/{id}."""
    return train(_wrap(lambda: ensemble_request(req)), request)


# ---------- réentraînements planifiés (schedules.py) ----------
def scheduled_retrain(s: dict, dataset_id: str) -> str:
    """Un passage de planification : réentraîne la version promue (sinon la plus récente) sur `dataset_id`."""
    name = s["model_name"]
    card = storage.load_card(name, storage.resolve_version(name))
    req = retrain_request(card, dataset_id)
    req = req.model_copy(update={"retrained_from": {**req.retrained_from, "schedule": s["id"]}})
    try:
        job_id = start_training(req, s.get("created_by"), {"schedule": s["id"]})["job_id"]
    except HTTPException as e:   # demande refusée (données qui ne conviennent plus…) : raison notée
        raise ValueError(str(e.detail)) from None
    audit.record("scheduled_retrain", s.get("created_by"), name, 202,
                 {"schedule": s["id"], "dataset": dataset_id, "job": job_id})
    return job_id


# ---------- webhooks (administrateurs) ----------
# Fin de chaque entraînement et chaque alerte de dérive : envoi aux webhooks concernés (en arrière-plan).
jobs.on_finish(notify.job_finished)
driftwatch._listeners.append(notify.drift_alert)


class WebhookRequest(BaseModel):
    name: Optional[str] = None
    url: Optional[str] = None
    events: Optional[list[str]] = None
    enabled: Optional[bool] = None
    new_secret: Optional[bool] = None     # PATCH : tire un nouveau secret de signature


def _hook(fn):
    try:
        return _wrap(fn)
    except LookupError:
        raise HTTPException(404, "Webhook introuvable.")


@router.get("/webhooks", dependencies=ADMIN)
def list_webhooks():
    """Webhooks configurés et événements disponibles."""
    return {"events": notify.EVENTS, "items": notify.list_hooks()}


@router.post("/webhooks", status_code=201, dependencies=ADMIN)
def create_webhook(req: WebhookRequest, request: Request):
    return _wrap(lambda: notify.create(req.model_dump(exclude_none=True), _who(request)))


@router.patch("/webhooks/{hook_id}", dependencies=ADMIN)
def update_webhook(hook_id: int, req: WebhookRequest):
    return _hook(lambda: notify.update(hook_id, req.model_dump(exclude_none=True)))


@router.delete("/webhooks/{hook_id}", status_code=204, dependencies=ADMIN)
def delete_webhook(hook_id: int):
    _hook(lambda: notify.delete(hook_id))


@router.post("/webhooks/{hook_id}/test", dependencies=ADMIN)
def test_webhook(hook_id: int, request: Request):
    """Envoie un événement `ping` tout de suite (sans second essai) et renvoie le résultat."""
    return _hook(lambda: notify.deliver(notify.get(hook_id), "ping",
                                        {"message": "Essai depuis ML Hub", "user": _who(request)}, retry=False))


class ScheduleRequest(BaseModel):
    dataset_id: Optional[str] = None
    source: Optional[str] = None          # dataset (toujours le même) ou latest (le plus récent import)
    every_days: Optional[int] = None
    hour: Optional[int] = None            # heure locale de `tz`
    tz: Optional[str] = None              # fuseau horaire IANA, ex. Europe/Paris
    only_new: Optional[bool] = None
    enabled: Optional[bool] = None


def _sched(fn):
    try:
        return _wrap(fn)
    except LookupError:
        raise HTTPException(404, "Planification introuvable.")


@router.get("/schedules", dependencies=PREDICT)
def list_schedules():
    """Toutes les planifications, avec l'état du dernier job lancé."""
    return schedules.list_for()


@router.get("/models/{name}/schedules", dependencies=PREDICT)
def model_schedules(name: str):
    return schedules.list_for(name)


@router.post("/models/{name}/schedules", status_code=201, dependencies=TRAIN)
def create_schedule(name: str, req: ScheduleRequest, request: Request):
    """Planifie le réentraînement du modèle (version promue, sinon la plus récente) tous les N jours."""
    cfg = req.model_dump(exclude_none=True)
    return _wrap(lambda: schedules.create(name, cfg, _who(request)))


@router.patch("/schedules/{sched_id}", dependencies=TRAIN)
def update_schedule(sched_id: int, req: ScheduleRequest):
    return _sched(lambda: schedules.update(sched_id, req.model_dump(exclude_none=True)))


@router.delete("/schedules/{sched_id}", status_code=204, dependencies=TRAIN)
def delete_schedule(sched_id: int):
    _sched(lambda: schedules.delete(sched_id))


@router.post("/schedules/{sched_id}/run", dependencies=TRAIN)
def run_schedule(sched_id: int):
    """Lance le passage tout de suite (la date du passage suivant ne change pas)."""
    return _sched(lambda: schedules.run(schedules.get(sched_id), scheduled_retrain))


class LeakCheckRequest(BaseModel):
    target: str
    task: str
    test_size: float = Field(0.2, gt=0.05, lt=0.6)
    split: Optional[SplitConfig] = None


@router.post("/datasets/{ds_id}/leak-check", dependencies=TRAIN)
def leak_check(ds_id: str, req: LeakCheckRequest):
    """Score de chaque colonne seule pour prédire la cible : repère les colonnes qui donnent presque la réponse."""
    def run():
        df = storage.load_dataset(ds_id)
        return trainer.leak_check(df, req.target, req.task, req.test_size,
                                  req.split.model_dump() if req.split else None)
    return _wrap(run)


class CompareRequest(BaseModel):
    models: list[str]                 # « nom/version »
    cv: int = 5
    dataset_id: Optional[str] = None  # obligatoire si les modèles viennent de datasets différents


@router.post("/compare/cv", status_code=202, dependencies=TRAIN)
def compare_cv(req: CompareRequest, request: Request):
    """Valide la demande, puis lance la validation croisée en arrière-plan. Suivre avec GET /jobs/{id}."""
    _check_queue()
    df, cards, k, mode, ds = _wrap(lambda: crossval.prepare(req.models, req.cv, req.dataset_id))
    job_id = jobs.submit(lambda ctl: worker.run("cv", (df, cards, k, mode, ds), ctl.cancelled),
                         {"kind": "cv_compare", "request": req.model_dump(), "models": req.models, "dataset": ds,
                          "user": _who(request)})
    return {"job_id": job_id}


@router.get("/jobs", dependencies=TRAIN)
def list_jobs():
    return jobs.recent()


@router.delete("/jobs", dependencies=TRAIN)
def clear_jobs():
    """Efface l'historique des jobs terminés. Ne touche ni aux modèles ni aux jobs en cours."""
    return {"deleted": jobs.clear_finished()}


@router.post("/jobs/{job_id}/cancel", dependencies=TRAIN)
def cancel_job(job_id: str):
    """Annule un job en attente, ou arrête un job en cours au prochain point de contrôle (rien n'est enregistré)."""
    try:
        return jobs.cancel(job_id)
    except LookupError:
        raise HTTPException(404, "Job introuvable.")
    except ValueError as e:
        raise HTTPException(409, str(e))


@router.post("/jobs/{job_id}/retry", status_code=202, dependencies=TRAIN)
def retry_job(job_id: str, request: Request):
    """Relance un job interrompu par un redémarrage ou annulé, avec la même demande (revalidée avant)."""
    try:
        meta = jobs.retry_request(job_id)
    except LookupError:
        raise HTTPException(404, "Job introuvable.")
    except ValueError as e:
        raise HTTPException(409, str(e))
    try:
        if meta.get("kind") == "cv_compare":
            new = compare_cv(CompareRequest(**meta["request"]), request)
        else:
            new = train(TrainRequest(**meta["request"]), request)
    except ValidationError as e:
        raise HTTPException(400, f"La demande enregistrée n'est plus valide : {e.errors()[0].get('msg')}")
    jobs.mark_retried(job_id, new["job_id"])
    return new


@router.get("/jobs/{job_id}", dependencies=TRAIN)
def job_status(job_id: str):
    job = jobs.get(job_id)
    if not job:
        raise HTTPException(404, "Job introuvable (inconnu, ou trop ancien : seuls les 200 derniers sont gardés).")
    return job


@router.get("/models", dependencies=PREDICT)
def models():
    return storage.list_cards()


@router.get("/models/{name}/comments", dependencies=PREDICT)
def model_comments(name: str, version: Optional[int] = None):
    """Commentaires de toutes les versions du modèle (ou de ?version=N), du plus ancien au plus récent."""
    return comments.list_for(name, version)


@router.get("/models/{name}/ab-tests", dependencies=PREDICT)
def model_ab_tests(name: str):
    """Tests A/B du modèle, le plus récent d'abord, avec les compteurs de chaque version."""
    return abtest.list_for(name)


@router.get("/models/{name}/history", dependencies=PREDICT)
def model_history(name: str):
    """Performances de toutes les versions d'un modèle, dans l'ordre de création."""
    return _wrap(lambda: history.history(name))


@router.get("/models/{name}/drift-alerts", dependencies=PREDICT)
def model_drift_alerts(name: str, all: bool = False, limit: int = 50):
    """Alertes de dérive du modèle, les plus récentes d'abord (non vues seulement, sauf all=true)."""
    return driftwatch.alerts(name, all, limit)


@router.post("/models/{name}/drift-alerts/ack", dependencies=PREDICT)
def acknowledge_drift_alerts(name: str, request: Request):
    """Marque comme vues les alertes de dérive du modèle (elles restent dans l'historique)."""
    return {"acknowledged": driftwatch.acknowledge(name, _who(request))}


@router.get("/drift-alerts", dependencies=PREDICT)
def drift_alerts(all: bool = False, limit: int = 50):
    """Alertes de dérive de tous les modèles, les plus récentes d'abord."""
    return driftwatch.alerts(None, all, limit)


@router.get("/models/{name}/{version}", dependencies=PREDICT)
def model_card(name: str, version: int):
    return _wrap(lambda: storage.load_card(name, version))


@router.delete("/models/{name}", dependencies=TRAIN)
def delete_model_all(name: str):
    """Supprime toutes les versions d'un modèle ; ses numéros ne seront jamais réutilisés."""
    deleted = _wrap(lambda: storage.delete_all_versions(name))
    schedules.delete_for_model(name)   # plus rien à réentraîner
    abtest.delete_for_model(name)
    _prune_snapshots()
    driftwatch.delete_for_model(name)
    comments.delete_for_model(name)
    return {"deleted": deleted}


@router.delete("/models/{name}/{version}", status_code=204, dependencies=TRAIN)
def delete_model(name: str, version: int):
    _wrap(lambda: storage.delete_model(name, version))
    _prune_snapshots()
    abtest.on_version_deleted(name, version)
    driftwatch.delete_for_model(name, version)
    comments.delete_for_model(name, version)


@router.get("/models/{name}/{version}/export", dependencies=TRAIN)
def export_model(name: str, version: int):
    """Zip de la version : model.joblib + card.json."""
    filename, data = _wrap(lambda: transfer.export_zip(name, version))
    return Response(data, media_type="application/zip",
                    headers={"Content-Disposition": f'attachment; filename="{filename}"'})


@router.post("/models/import", status_code=201, dependencies=ADMIN)
def import_model(file: UploadFile = File(...), trusted: bool = Form(False),
                 name: Optional[str] = Form(None)):
    """Importe un zip exporté par ML Hub comme nouvelle version. `trusted` doit valoir true (risque pickle)."""
    _check_imports()
    _check_size(file)   # MLHUB_MAX_UPLOAD_MB ; le contenu de l'archive est ensuite limité par transfer.py
    content = file.file.read()
    return _wrap(lambda: transfer.import_zip(content, trusted, name))


@router.post("/models/import-external", status_code=201, dependencies=ADMIN)
def import_external_model(request: Request, file: UploadFile = File(...), trusted: bool = Form(False),
                          name: str = Form(...), dataset_id: str = Form(...), target: str = Form(...),
                          task: Optional[str] = Form(None), columns: Optional[str] = Form(None)):
    """Enregistre un modèle scikit-learn entraîné ailleurs (.joblib/.pkl) comme nouvelle version, évalué sur
    un dataset qui contient la colonne à prédire. `trusted` doit valoir true (le fichier exécute du code)."""
    _check_imports()
    content = file.file.read(external.MAX_BYTES + 1)
    cols = [c.strip() for c in columns.split(",") if c.strip()] if columns else None
    request.state.audit = {"file": (file.filename or "")[:100], "dataset": dataset_id}
    return _wrap(lambda: external.import_model(content, file.filename or "", trusted, name, dataset_id, target,
                                               task or None, cols, _who(request)))


class RenameRequest(BaseModel):
    new_name: str = Field(min_length=1)


@router.get("/models/{name}/{version}/report", response_class=HTMLResponse, dependencies=PREDICT)
def model_report(name: str, version: int):
    """Rapport imprimable de la version (page HTML autonome, à imprimer ou enregistrer en PDF)."""
    return HTMLResponse(report.render(_wrap(lambda: storage.load_card(name, version))))


@router.post("/models/{name}/{version}/promote", dependencies=TRAIN)
def promote_model(name: str, version: int):
    """Marque cette version comme celle proposée par défaut dans Prédire (une seule par modèle)."""
    return {"name": storage.slug(name), "promoted": _wrap(lambda: storage.promote(name, version))}


@router.post("/models/{name}/unpromote", dependencies=TRAIN)
def unpromote_model(name: str):
    """Retire la promotion : Prédire propose de nouveau la version la plus récente."""
    _wrap(lambda: storage.unpromote(name))
    return {"name": storage.slug(name), "promoted": None}


@router.patch("/models/{name}", dependencies=TRAIN)
def rename_model(name: str, req: RenameRequest):
    new = _wrap(lambda: storage.rename_model(name, req.new_name))
    schedules.rename_model(name, new)
    driftwatch.rename_model(name, new)
    comments.rename_model(name, new)
    abtest.rename_model(name, new)
    return {"name": new}


# ---------- données exactes de chaque version (versions des datasets) ----------
def _prune_snapshots():
    """Après une suppression de version : copies figées que plus rien ne cite (sauf entraînements en cours)."""
    busy = {j["meta"].get("dataset_sha256") for j in jobs.recent(10_000) if j["status"] not in jobs.FINISHED}
    try:
        storage.prune_snapshots(busy)
    except Exception:
        logging.getLogger("mlhub").exception("Ménage des copies de datasets impossible")


def _snapshot_of(name: str, version: int) -> tuple[dict, Path]:
    card = storage.load_card(name, version)
    if not card.get("dataset_sha256"):
        raise FileNotFoundError("Cette version ne garde pas l'empreinte de ses données d'entraînement "
                                "(modèle entraîné avant cette fonction).")
    return card, storage.snapshot_path(card["dataset_sha256"])


@router.get("/models/{name}/{version}/dataset", dependencies=TRAIN)
def model_dataset(name: str, version: int):
    """Le fichier CSV exact qui a entraîné cette version (même s'il a été supprimé de la liste des datasets)."""
    card, path = _wrap(lambda: _snapshot_of(name, version))
    return FileResponse(path, media_type="text/csv",
                        filename=f"{card['name']}-v{version}-{card.get('dataset') or 'donnees'}.csv")


@router.post("/models/{name}/{version}/dataset/restore", status_code=201, dependencies=TRAIN)
def restore_model_dataset(name: str, version: int):
    """Réimporte ce fichier comme nouveau dataset (pour réentraîner à l'identique). Renvoie son identifiant."""
    def run():
        card, _ = _snapshot_of(name, version)
        base = card.get("dataset") or card["name"]
        return {"dataset_id": storage.restore_snapshot(card["dataset_sha256"], re.sub(r"-\d+$", "", base))}
    return _wrap(run)


# ---------- tests A/B ----------
class AbTestRequest(BaseModel):
    candidate_version: int
    share: float = 0.1                       # part des appels envoyée au candidat
    control_version: Optional[int] = None    # par défaut : la version par défaut actuelle


class AbStopRequest(BaseModel):
    promote: bool = False                    # promouvoir le candidat en arrêtant le test


class AbFeedbackRequest(BaseModel):
    items: list[dict[str, Any]]              # [{arm, prediction, actual}]


def _ab(fn):
    try:
        return _wrap(fn)
    except LookupError:
        raise HTTPException(404, "Test A/B introuvable.")


@router.post("/models/{name}/ab-tests", status_code=201, dependencies=TRAIN)
def start_ab_test(name: str, req: AbTestRequest, request: Request):
    """Envoie une part des appels de l'API simple (sans ?version=) à une version candidate."""
    return _wrap(lambda: abtest.start(name, req.candidate_version, req.share, req.control_version, _who(request)))


@router.post("/ab-tests/{test_id}/stop", dependencies=TRAIN)
def stop_ab_test(test_id: int, req: AbStopRequest):
    """Arrête le test ; avec promote=true, la version candidate devient la version par défaut."""
    def run():
        test = abtest.get(test_id)
        if test["status"] != "running":
            raise ValueError("Ce test A/B est déjà arrêté.")
        if req.promote:
            storage.promote(test["model_name"], test["candidate_version"])
        return abtest.stop(test_id, "promoted" if req.promote else "stopped")
    return _ab(run)


@router.post("/ab-tests/{test_id}/feedback", dependencies=PREDICT)
def ab_test_feedback(test_id: int, req: AbFeedbackRequest):
    """Vraies valeurs connues après coup, pour comparer la justesse des deux versions."""
    return _ab(lambda: abtest.feedback(test_id, req.items))


@router.get("/ab-tests/{test_id}", dependencies=PREDICT)
def ab_test(test_id: int):
    return _ab(lambda: abtest.get(test_id))


# ---------- commentaires d'équipe sur les versions ----------
class CommentRequest(BaseModel):
    text: str


@router.post("/models/{name}/{version}/comments", status_code=201, dependencies=PREDICT)
def add_comment(name: str, version: int, req: CommentRequest, request: Request):
    return _wrap(lambda: comments.add(name, version, req.text, _who(request)))


@router.delete("/comments/{comment_id}", status_code=204, dependencies=PREDICT)
def delete_comment(comment_id: int, request: Request):
    """L'auteur ou un administrateur (tout le monde sans authentification)."""
    try:
        comments.delete(comment_id, getattr(request.state, "user", None))
    except LookupError:
        raise HTTPException(404, "Commentaire introuvable.")
    except PermissionError as e:
        raise HTTPException(403, str(e))


class PredictRequest(BaseModel):
    rows: list[dict[str, Any]]


# Plafonds de lignes par appel : un seul envoi ne doit pas pouvoir épuiser la mémoire du serveur.
API_MAX_ROWS = 10_000            # lignes JSON (« rows ») par appel


def csv_max_rows() -> int:
    """MLHUB_MAX_PREDICT_ROWS : lignes au plus dans un fichier à prédire (100 000 par défaut, 0 : sans limite)."""
    try:
        return max(0, int(os.environ.get("MLHUB_MAX_PREDICT_ROWS", "100000")))
    except ValueError:
        return 100_000


def _check_rows(n: int, limit: int, what: str = "lignes"):
    if limit and n > limit:
        raise ValueError(f"Trop de {what} ({n}) : {limit} au plus par appel.")


def _predict_validated(name: str, version: int, rows: list[dict], who: Optional[str] = None,
                       watch: bool = True):
    """Renvoie (fiche, prédictions, probabilités, avertissements, lignes au format du pipeline)."""
    card = storage.load_card(name, version)
    errors, warnings = validate_rows(card, rows)
    if errors:
        raise ValueError("\n".join(errors))
    frame = trainer.rows_frame(card, rows)     # calculé une fois : prédiction puis dérive
    preds, probas = trainer.predict(storage.load_pipeline(name, version), card, rows, frame)
    if watch:   # alertes de dérive (jamais bloquantes)
        driftwatch.observe(card, rows, who, frame=frame)
    return card, preds, probas, warnings, frame


@router.post("/predict/{name}/{version}", dependencies=PREDICT)
def predict(name: str, version: int, req: PredictRequest, request: Request):
    request.state.audit = {"rows": len(req.rows)}

    def run():
        _check_rows(len(req.rows), API_MAX_ROWS)
        _, preds, probas, warnings, _ = _predict_validated(name, version, req.rows, _who(request))
        return {"predictions": preds, "probabilities": probas, "warnings": warnings}
    return _wrap(run)


# ---------- API simple, pour appeler un modèle depuis un autre programme ----------


class ApiPredictRequest(BaseModel):
    row: Optional[dict[str, Any]] = None          # une ligne…
    rows: Optional[list[dict[str, Any]]] = None   # …ou plusieurs
    ab_key: Optional[str] = None                  # test A/B : même clé → même version


def _api_version(name: str, version: Optional[int]) -> int:
    return version if version is not None else storage.resolve_version(name)


@router.get("/models/{name}", dependencies=PREDICT)
def api_model(name: str, version: Optional[int] = None):
    """Ce qu'il faut envoyer au modèle : colonnes attendues et exemple de ligne prêt à l'emploi."""
    def run():
        v = _api_version(name, version)
        card = storage.load_card(name, v)
        return {"name": card["name"], "version": v, "promoted": card["promoted"], "task": card["task"],
                "target": card["target"], "algorithm": card["algorithm"],
                "classes": (card["metrics"].get("confusion_matrix") or {}).get("labels")
                if card["task"] == "classification" else None,
                "columns": card["features"], "example": {"row": explain.baseline_row(card)}}
    return _wrap(run)


@router.post("/predict/{name}", dependencies=PREDICT)
def api_predict(name: str, req: ApiPredictRequest, request: Request, version: Optional[int] = None):
    """Prédiction sans numéro de version : la version promue, sinon la plus récente (ou ?version=N)."""
    request.state.audit = {"rows": 1 if req.row is not None else len(req.rows or []), "version": version}
    def run():
        if (req.row is None) == (req.rows is None):
            raise ValueError("Envoie soit « row » (une ligne), soit « rows » (une liste de lignes).")
        rows = [req.row] if req.row is not None else req.rows
        if not rows:
            raise ValueError("« rows » est vide : envoie au moins une ligne.")
        _check_rows(len(rows), API_MAX_ROWS)
        ab = abtest.route(name, req.ab_key) if version is None else None   # test A/B en cours ?
        v = ab[0] if ab else _api_version(name, version)
        started = time.perf_counter()
        try:
            card, preds, probas, warnings, _ = _predict_validated(name, v, rows, _who(request))
        except Exception:
            if ab:
                abtest.record(ab[2], ab[1], None, None, started, error=True)
            raise
        out = {"model": card["name"], "version": v, "task": card["task"], "target": card["target"],
               "warnings": warnings}
        if ab:
            abtest.record(ab[2], ab[1], card["task"], preds, started)
            out["ab_test"] = {"id": ab[2], "arm": ab[1], "version": v}
            request.state.audit["ab"] = ab[1]
        if req.row is not None:
            out.update(prediction=preds[0], probabilities=probas[0] if probas else None)
        else:
            out.update(predictions=preds, probabilities=probas)
        return out
    return _wrap(run)


class ExplainRequest(BaseModel):
    row: dict[str, Any]


@router.post("/explain/{name}/{version}", dependencies=PREDICT)
def explain_prediction(name: str, version: int, req: ExplainRequest):
    """Part de chaque colonne dans la prédiction d'une ligne, par rapport à un cas type."""
    def run():
        card = storage.load_card(name, version)
        errors, warnings = validate_rows(card, [req.row])
        if errors:
            raise ValueError("\n".join(errors))
        out = explain.explain(storage.load_pipeline(name, version), card, req.row)
        return {**out, "warnings": warnings}
    return _wrap(run)


def _records(df) -> list[dict]:
    """Lignes du tableau en dictionnaires de valeurs Python (vide, NaN ou infini → None), sans passer par
    un texte JSON intermédiaire."""
    out = df.astype(object)
    for c in df.columns:
        s = df[c]
        empty = ~np.isfinite(s.to_numpy(dtype=float)) if pd.api.types.is_float_dtype(s) else s.isna().to_numpy()
        if empty.any():
            out[c] = out[c].where(~empty, None)
    return out.to_dict("records")


@router.post("/predict-csv/{name}/{version}", dependencies=PREDICT)
def predict_csv(name: str, version: int, request: Request, file: UploadFile = File(...),
                sheet: Optional[str] = None):
    excel = _excel_or_none(file, sheet)   # contrôle aussi la taille du fichier
    try:
        if excel:
            df = storage.read_csv_bytes(excel[0])
        else:
            df = storage.read_csv_source(file.file)   # lu par morceaux, sans tout charger d'abord
    except Exception as e:
        raise HTTPException(400, f"Fichier illisible : un CSV ou un classeur Excel (.xlsx) est attendu ({e}).")

    request.state.audit = {"rows": int(len(df)), "file": (file.filename or "")[:100]}

    def run():
        _check_rows(len(df), csv_max_rows(), "lignes dans le fichier")
        rows = _records(df)
        card, preds, _, warnings, frame = _predict_validated(name, version, rows, watch=False)
        col = f"prediction_{card['target']}"
        report = drift.compare(card, frame)
        alert = driftwatch.observe(card, rows, _who(request), report, "csv")
        columns = [c for c in df.columns if c != col] + [col]
        return {"rows": [{**r, col: p} for r, p in zip(rows, preds)],
                "columns": columns, "warnings": warnings, "drift": report,
                "drift_alert": alert["id"] if alert else None}
    return _wrap(run)



# ---------- comptes et clés d'API (MLHUB_AUTH) ----------
@public.get("/auth/status")
def auth_status(request: Request):
    """L'authentification est-elle activée, et la requête porte-t-elle un jeton ou une clé valide ?"""
    if not auth.enabled():
        return {"enabled": False, "user": None}
    try:
        user = auth.authenticated(request)
    except HTTPException:
        user = None
    return {"enabled": True, "user": user}


def _me(request: Request) -> dict:
    user = getattr(request.state, "user", None)
    if user is None:
        raise HTTPException(400, "L'authentification n'est pas activée (MLHUB_AUTH) : il n'y a pas de compte.")
    return user


@router.get("/auth/me")
def auth_me(request: Request):
    return _me(request)


class KeyRequest(BaseModel):
    name: str = ""


@router.get("/auth/keys")
def my_keys(request: Request):
    """Clés d'API de l'utilisateur connecté (sans la clé elle-même, jamais relisible)."""
    return auth.list_keys(_me(request)["id"])


@router.post("/auth/keys", status_code=201)
def new_key(request: Request, req: KeyRequest):
    """Nouvelle clé pour l'utilisateur connecté. La clé (`key`) n'est donnée qu'une fois, dans cette réponse."""
    me = _me(request)
    return _wrap(lambda: auth.create_key(me["id"], req.name))


@router.delete("/auth/keys/{key_id}")
def revoke_my_key(request: Request, key_id: int):
    me = _me(request)
    return _wrap(lambda: auth.revoke_key(key_id, me["id"]))


class LoginRequest(BaseModel):
    username: str
    password: str


@public.post("/auth/login")
def auth_login(req: LoginRequest, request: Request):
    """Nom et mot de passe : jeton de connexion à envoyer dans « Authorization: Bearer <jeton> »."""
    if not auth.enabled():
        raise HTTPException(400, "L'authentification n'est pas activée (MLHUB_AUTH) : pas besoin de se connecter.")
    client = request.client.host if request.client else None
    name = req.username.strip()[:100]
    wait = auth.login_wait(request, name)
    if wait:   # trop d'échecs récents : refus sans calculer le mot de passe (les échecs sont déjà notés)
        request.state.audit_skip = True
        raise HTTPException(429, f"Trop de tentatives de connexion : réessaie dans {wait} s.",
                            headers={"Retry-After": str(wait)})
    try:
        out = auth.login(req.username, req.password)
    except PermissionError as e:
        auth.login_failed(request, name)
        audit.record("login_failed", None, name, 401, client=client)
        raise HTTPException(401, str(e))
    audit.record("login", out["user"]["username"], None, 200, client=client)
    return out


class PasswordChange(BaseModel):
    current_password: str = ""
    new_password: str


@router.post("/auth/password")
def change_my_password(request: Request, req: PasswordChange):
    """Change le mot de passe du compte connecté (les jetons donnés avant ne sont plus valables)."""
    me = _me(request)
    try:
        return _wrap(lambda: auth.change_password(me["id"], req.current_password, req.new_password))
    except PermissionError as e:
        raise HTTPException(403, str(e))


# ---------- administration des comptes (rôle admin) ----------
class NewUser(BaseModel):
    username: str
    role: str
    password: Optional[str] = None     # sans mot de passe : clés d'API seulement


class UserChange(BaseModel):
    role: Optional[str] = None
    active: Optional[bool] = None
    password: Optional[str] = None     # remise à zéro par l'administrateur


@router.get("/auth/users", dependencies=ADMIN)
def list_users():
    counts = auth.active_key_counts()
    return [{**u, "keys": counts.get(u["id"], 0)} for u in auth.list_users()]


@router.post("/auth/users", status_code=201, dependencies=ADMIN)
def create_user(req: NewUser):
    return _wrap(lambda: auth.create_user(req.username, req.role, req.password))


@router.patch("/auth/users/{user_id}", dependencies=ADMIN)
def update_user(user_id: int, req: UserChange):
    return _wrap(lambda: auth.update_user(user_id, req.role, req.active, req.password))


@router.delete("/auth/users/{user_id}", status_code=204, dependencies=ADMIN)
def delete_user(user_id: int):
    _wrap(lambda: auth.delete_user(user_id))


@router.get("/auth/users/{user_id}/keys", dependencies=ADMIN)
def user_keys(user_id: int):
    return _wrap(lambda: (auth.get_user(user_id), auth.list_keys(user_id))[1])


@router.post("/auth/users/{user_id}/keys", status_code=201, dependencies=ADMIN)
def new_user_key(user_id: int, req: KeyRequest):
    """Crée une clé pour ce compte (par exemple pour un programme). La clé n'est donnée qu'une fois."""
    return _wrap(lambda: auth.create_key(user_id, req.name))


@router.delete("/auth/users/{user_id}/keys/{key_id}", dependencies=ADMIN)
def revoke_user_key(user_id: int, key_id: int):
    return _wrap(lambda: auth.revoke_key(key_id, user_id))


# ---------- journal d'activité (rôle admin) ----------
@router.get("/audit", dependencies=ADMIN)
def audit_entries(user: Optional[str] = None, action: Optional[str] = None, before: Optional[int] = None,
                  limit: int = 100, refused: bool = False):
    """Journal d'activité, le plus récent d'abord ; `before` (id) pour la page suivante."""
    return audit.entries(user, action, before, limit, refused)


# ---------- temps réel : mesures d'un robot, inférence, commandes (realtime.py, docs/realtime.md) ----------


def _realtime_predict(name: str, version: Optional[int], row: dict, who: Optional[str]) -> dict:
    """Une ligne, même chemin que l'API simple : version promue (sinon la plus récente), validation, dérive."""
    v = _api_version(name, version)
    card, preds, probas, warnings, _ = _predict_validated(name, v, [row], who)
    return {"model": card["name"], "version": v, "task": card["task"], "target": card["target"],
            "prediction": preds[0], "probabilities": probas[0] if probas else None, "warnings": warnings}


realtime.predictor = _realtime_predict
ROBOTICS_OFF = "Partie robotique désactivée sur ce serveur (MLHUB_ROBOTICS=1 pour l'activer)."


def _robotics_on():
    if not realtime.enabled():
        raise HTTPException(404, ROBOTICS_OFF)


RT_PREDICT = [*PREDICT, Depends(_robotics_on)]
RT_TRAIN = [*TRAIN, Depends(_robotics_on)]


@sockets.websocket("/realtime/ws")
async def realtime_ws(websocket: WebSocket, device: str = "robot"):
    """Flux d'un robot : mesures (JSON ou binaire), demandes de prédiction, commandes reçues."""
    try:
        if not realtime.enabled():
            raise ValueError(ROBOTICS_OFF)
        device = realtime.check_device(device)
        user = await run_in_threadpool(auth.websocket_user, websocket, "predict")
    except (ValueError, HTTPException) as e:
        await websocket.accept()
        await websocket.send_json({"type": "error", "detail": getattr(e, "detail", None) or str(e)})
        await websocket.close(code=1008)
        return
    await websocket.accept()
    await run_in_threadpool(audit.record, "realtime_ws", user["username"] if user else None, f"device={device}",
                            101, None, websocket.client.host if websocket.client else None)
    await realtime.serve(websocket, device, user)


@router.get("/realtime/status", dependencies=RT_PREDICT)
def realtime_status():
    return realtime.status()


@router.get("/realtime/samples", dependencies=RT_TRAIN)
def realtime_samples(device: Optional[str] = None, stream: Optional[str] = None, limit: int = 100,
                     before: Optional[int] = None):
    return _wrap(lambda: realtime.samples(device, stream, limit, before))


@router.delete("/realtime/samples", dependencies=RT_TRAIN)
def delete_realtime_samples(request: Request, device: Optional[str] = None, stream: Optional[str] = None):
    n = _wrap(lambda: realtime.delete_samples(device, stream))
    request.state.audit = {"device": device, "stream": stream, "deleted": n}
    return {"deleted": n}


class RealtimeDatasetRequest(BaseModel):
    device: str
    stream: Optional[str] = None                  # tous les flux du robot si absent (colonne « stream »)
    name: Optional[str] = Field(None, max_length=100)
    since: Optional[str] = None                   # date ISO de réception, incluse
    until: Optional[str] = None                   # date ISO de réception, exclue


@router.post("/realtime/datasets", status_code=201, dependencies=RT_TRAIN)
def realtime_dataset(req: RealtimeDatasetRequest, request: Request):
    """Dataset CSV des mesures enregistrées, prêt à entraîner un modèle."""
    out = _wrap(lambda: realtime.export_dataset(req.device, req.stream, req.name, req.since, req.until))
    request.state.audit = {"dataset": out["id"], "rows": out["n_rows"]}
    return out


class CommandRequest(BaseModel):
    name: str = Field(..., min_length=1, max_length=100)
    data: Optional[Any] = None


@router.post("/realtime/devices/{device}/command", dependencies=RT_TRAIN)
def realtime_command(device: str, req: CommandRequest, request: Request):
    """Commande envoyée au robot (WebSocket ouverte et/ou topic MQTT <préfixe>/<robot>/cmd)."""
    request.state.audit = {"command": req.name}
    try:
        return _wrap(lambda: realtime.send_command(device, req.name, req.data))
    except LookupError as e:
        raise HTTPException(409, str(e))


app.include_router(public, prefix=API_PREFIX)
app.include_router(router, prefix=API_PREFIX)
app.include_router(sockets, prefix=API_PREFIX)

# Documentation interactive : exemples JavaScript et Python prêts à copier sur les routes principales.
_openapi = app.openapi
app.openapi = lambda: examples.add_code_samples(_openapi())
