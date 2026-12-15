"""Base de données de ML Hub : fiches des modèles, numérotation des versions, version promue, jobs,
utilisateurs et clés d'API (auth.py).

- `DATABASE_URL` (par exemple postgresql+psycopg://mlhub:motdepasse@db:5432/mlhub) : PostgreSQL.
- Sans `DATABASE_URL` : SQLite, fichier `mlhub.db` dans le dossier de stockage (rien à installer).

La base est la référence. Les fichiers d'avant (card.json, .next_version, .promoted, jobs/*.json) restent
écrits en copie : export zip, lecture à la main, sauvegarde lisible. Au premier accès à une base, les
fichiers existants y sont recopiés (import_files) ; les fichiers eux-mêmes ne sont jamais modifiés par cet
import. Les fichiers binaires (model.joblib) et les CSV restent dans le dossier de stockage.
"""
import json
import logging
import os
import threading
from pathlib import Path

import sqlalchemy as sa

log = logging.getLogger("mlhub.db")
SCHEMA_VERSION = 11  # 2 : users, api_keys ; 3 : app_settings ; 4 : audit_log ; 5 : schedules ; 6 : drift_alerts ;
#                       7 : webhooks ; 8 : model_comments ; 9 : ab_tests ; 10 : index des recherches fréquentes ;
#                       11 : robot_samples (tables et index ajoutés sans toucher aux données)

metadata = sa.MetaData()

# Un nom de modèle : compteur des versions (jamais réutilisées) et version promue.
model_names = sa.Table(
    "model_names", metadata,
    sa.Column("name", sa.String(200), primary_key=True),
    sa.Column("next_version", sa.Integer, nullable=False),
    sa.Column("promoted", sa.Integer, nullable=True),
)

# Une version : sa fiche complète (le contenu de card.json, sans « promoted »).
model_versions = sa.Table(
    "model_versions", metadata,
    sa.Column("name", sa.String(200), primary_key=True),
    sa.Column("version", sa.Integer, primary_key=True),
    sa.Column("created_at", sa.String(40), nullable=False),
    sa.Column("card", sa.JSON, nullable=False),
)

jobs = sa.Table(
    "jobs", metadata,
    sa.Column("id", sa.String(64), primary_key=True),
    sa.Column("status", sa.String(20), nullable=False),
    sa.Column("created_at", sa.Float, nullable=False),
    sa.Column("data", sa.JSON, nullable=False),
)

# Comptes (utilisés quand MLHUB_AUTH est activé, voir auth.py). Rôles : admin, data_analyst, lecteur.
users = sa.Table(
    "users", metadata,
    sa.Column("id", sa.Integer, primary_key=True, autoincrement=True),
    sa.Column("username", sa.String(100), nullable=False, unique=True),
    sa.Column("role", sa.String(20), nullable=False),
    sa.Column("active", sa.Boolean, nullable=False, default=True),
    sa.Column("password_hash", sa.String(300), nullable=True),
    sa.Column("created_at", sa.String(40), nullable=False),
)

# Clés d'API : seule l'empreinte SHA-256 de la clé est gardée ; « prefix » (début de la clé) sert à la reconnaître.
api_keys = sa.Table(
    "api_keys", metadata,
    sa.Column("id", sa.Integer, primary_key=True, autoincrement=True),
    sa.Column("user_id", sa.Integer, sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True),
    sa.Column("name", sa.String(100), nullable=False),
    sa.Column("prefix", sa.String(20), nullable=False),
    sa.Column("key_hash", sa.String(64), nullable=False, unique=True),
    sa.Column("created_at", sa.String(40), nullable=False),
    sa.Column("last_used_at", sa.String(40), nullable=True),
    sa.Column("revoked", sa.Boolean, nullable=False, default=False),
)

# Réglages internes (par exemple le secret de signature des jetons de connexion, s'il n'est pas fourni).
app_settings = sa.Table(
    "app_settings", metadata,
    sa.Column("key", sa.String(100), primary_key=True),
    sa.Column("value", sa.Text, nullable=False),
)

# Journal d'activité (audit.py) : une ligne par action, la plus récente ayant le plus grand id.
audit_log = sa.Table(
    "audit_log", metadata,
    sa.Column("id", sa.Integer, primary_key=True, autoincrement=True),
    sa.Column("at", sa.String(40), nullable=False, index=True),
    sa.Column("username", sa.String(100), nullable=True, index=True),
    sa.Column("action", sa.String(60), nullable=False, index=True),
    sa.Column("target", sa.String(300), nullable=True),
    sa.Column("status", sa.Integer, nullable=True),
    sa.Column("client", sa.String(100), nullable=True),
    sa.Column("details", sa.JSON, nullable=True),
)

# Réentraînements planifiés (schedules.py) : un modèle, une source de données, une fréquence.
schedules = sa.Table(
    "schedules", metadata,
    sa.Column("id", sa.Integer, primary_key=True, autoincrement=True),
    sa.Column("model_name", sa.String(200), nullable=False, index=True),
    sa.Column("source", sa.String(20), nullable=False),          # dataset (toujours le même) ou latest
    sa.Column("dataset_id", sa.String(200), nullable=False),
    sa.Column("every_days", sa.Integer, nullable=False),
    sa.Column("hour", sa.Integer, nullable=False),
    sa.Column("tz", sa.String(60), nullable=False),
    sa.Column("only_new", sa.Boolean, nullable=False, default=True),
    sa.Column("enabled", sa.Boolean, nullable=False, default=True),
    sa.Column("next_run_at", sa.Float, nullable=False, index=True),
    sa.Column("last_run_at", sa.Float, nullable=True),
    sa.Column("last_dataset", sa.String(200), nullable=True),
    sa.Column("last_job_id", sa.String(64), nullable=True),
    sa.Column("last_status", sa.String(20), nullable=True),     # launched, skipped, error
    sa.Column("last_message", sa.String(500), nullable=True),
    sa.Column("created_by", sa.String(100), nullable=True),
    sa.Column("created_at", sa.String(40), nullable=False),
)

# Alertes de dérive (driftwatch.py) : lignes à prédire trop différentes de celles de l'entraînement.
drift_alerts = sa.Table(
    "drift_alerts", metadata,
    sa.Column("id", sa.Integer, primary_key=True, autoincrement=True),
    sa.Column("at", sa.String(40), nullable=False, index=True),
    sa.Column("model_name", sa.String(200), nullable=False, index=True),
    sa.Column("version", sa.Integer, nullable=False),
    sa.Column("level", sa.String(20), nullable=False),            # forte ou modérée
    sa.Column("n_rows", sa.Integer, nullable=False),
    sa.Column("source", sa.String(20), nullable=False),           # csv (fichier), lot (rows de l API) ou flux
    sa.Column("username", sa.String(100), nullable=True),
    sa.Column("columns", sa.JSON, nullable=False),                # [{name, level, psi, share, detail}]
    sa.Column("acknowledged_at", sa.String(40), nullable=True),
    sa.Column("acknowledged_by", sa.String(100), nullable=True),
)

# Webhooks (notify.py) : adresses appelées à la fin des entraînements (et à chaque alerte de dérive).
webhooks = sa.Table(
    "webhooks", metadata,
    sa.Column("id", sa.Integer, primary_key=True, autoincrement=True),
    sa.Column("name", sa.String(100), nullable=False),
    sa.Column("url", sa.String(1000), nullable=False),
    sa.Column("events", sa.JSON, nullable=False),
    sa.Column("secret", sa.String(100), nullable=False),          # signature HMAC des envois
    sa.Column("enabled", sa.Boolean, nullable=False, default=True),
    sa.Column("created_by", sa.String(100), nullable=True),
    sa.Column("created_at", sa.String(40), nullable=False),
    sa.Column("last_at", sa.String(40), nullable=True),
    sa.Column("last_event", sa.String(40), nullable=True),
    sa.Column("last_status", sa.Integer, nullable=True),           # code HTTP reçu (None : pas de réponse)
    sa.Column("last_error", sa.String(500), nullable=True),
)

# Commentaires d'équipe sur une version de modèle (comments.py).
model_comments = sa.Table(
    "model_comments", metadata,
    sa.Column("id", sa.Integer, primary_key=True, autoincrement=True),
    sa.Column("model_name", sa.String(200), nullable=False, index=True),
    sa.Column("version", sa.Integer, nullable=False),
    sa.Column("username", sa.String(100), nullable=True),
    sa.Column("text", sa.Text, nullable=False),
    sa.Column("created_at", sa.String(40), nullable=False),
)

# Tests A/B (abtest.py) : part des prédictions de l'API simple envoyée à une version candidate.
ab_tests = sa.Table(
    "ab_tests", metadata,
    sa.Column("id", sa.Integer, primary_key=True, autoincrement=True),
    sa.Column("model_name", sa.String(200), nullable=False, index=True),
    sa.Column("control_version", sa.Integer, nullable=False),
    sa.Column("candidate_version", sa.Integer, nullable=False),
    sa.Column("share", sa.Float, nullable=False),                 # part envoyée au candidat (0,01 à 0,99)
    sa.Column("status", sa.String(20), nullable=False),           # running ou stopped
    sa.Column("outcome", sa.String(20), nullable=True),           # promoted, stopped, version_deleted
    sa.Column("started_at", sa.String(40), nullable=False),
    sa.Column("stopped_at", sa.String(40), nullable=True),
    sa.Column("created_by", sa.String(100), nullable=True),
    sa.Column("stats", sa.JSON, nullable=False),                  # compteurs par bras (control, candidate)
)

# Mesures reçues en temps réel d'un robot (realtime.py) : une ligne par message de capteur, valeurs aplaties
# ({"acc.x": 0.1, ...}). « ts » : horodatage envoyé par le robot (secondes), s'il en donne un.
robot_samples = sa.Table(
    "robot_samples", metadata,
    sa.Column("id", sa.BigInteger().with_variant(sa.Integer, "sqlite"), primary_key=True, autoincrement=True),
    sa.Column("at", sa.String(40), nullable=False, index=True),   # réception par ML Hub (purge, filtres)
    sa.Column("device", sa.String(100), nullable=False),
    sa.Column("stream", sa.String(100), nullable=False),
    sa.Column("source", sa.String(10), nullable=False),           # ws ou mqtt
    sa.Column("ts", sa.Float, nullable=True),
    sa.Column("data", sa.JSON, nullable=False),
)

# Index des recherches faites souvent (create_all ne les crée que sur une table neuve : ensure_indexes les ajoute
# aux bases existantes, à chaque démarrage, s'ils manquent).
sa.Index("ix_ab_tests_model_status", ab_tests.c.model_name, ab_tests.c.status)          # chaque prédiction sans version
sa.Index("ix_audit_log_username_id", audit_log.c.username, audit_log.c.id)                # filtres du journal
sa.Index("ix_audit_log_action_id", audit_log.c.action, audit_log.c.id)
sa.Index("ix_drift_alerts_model_version", drift_alerts.c.model_name, drift_alerts.c.version)
sa.Index("ix_model_comments_model_version", model_comments.c.model_name, model_comments.c.version)
sa.Index("ix_robot_samples_device_stream_id", robot_samples.c.device, robot_samples.c.stream, robot_samples.c.id)

schema_info = sa.Table(
    "schema_info", metadata,
    sa.Column("id", sa.Integer, primary_key=True),
    sa.Column("version", sa.Integer, nullable=False),
)

_lock = threading.Lock()
_engine = None
_url = None
_key = None          # (dossier, DATABASE_URL) du moteur courant : chemin rapide d'engine(), sans verrou
_on_change = []      # fonctions appelées quand le contenu de la base change hors des fonctions habituelles
#                      (nouveau moteur, import des fichiers) : les caches de storage.py s'y vident


def on_change(fn):
    _on_change.append(fn)


def _changed():
    for fn in list(_on_change):
        try:
            fn()
        except Exception:
            log.exception("Base de données : vidage d'un cache impossible")


def ensure_indexes(eng):
    """Crée les index déclarés qui manquent (bases créées avant leur ajout). Sans effet s'ils existent."""
    for table in metadata.sorted_tables:
        for idx in table.indexes:
            try:
                idx.create(eng, checkfirst=True)
            except Exception as e:   # n'empêche jamais le démarrage : la base marche aussi sans
                log.warning("Index %s non créé : %s", idx.name, e)


def _pool_options(url: str) -> dict:
    """PostgreSQL : pool assez grand pour les fils de FastAPI, des jobs et des webhooks (MLHUB_DB_POOL,
    10 par défaut, autant en débordement), et attente courte d'une connexion libre plutôt que 30 s."""
    if url.startswith("sqlite"):
        return {}
    try:
        size = max(1, int(os.environ.get("MLHUB_DB_POOL", "10")))
    except ValueError:
        size = 10
    return {"pool_size": size, "max_overflow": size, "pool_timeout": 10}


def url_for(root: Path) -> str:
    env = os.environ.get("DATABASE_URL", "").strip()
    if env:
        return env
    return "sqlite:///" + str((Path(root) / "mlhub.db").resolve()).replace("\\", "/")


def describe(url: str) -> str:
    """Adresse de la base sans mot de passe, pour les journaux."""
    try:
        return sa.engine.make_url(url).render_as_string(hide_password=True)
    except Exception:
        return "(adresse illisible)"


def engine(root: Path):
    """Moteur de la base du dossier `root` (créé, avec son schéma, au premier appel).
    Appelé avant chaque accès à la base : le cas courant (même dossier, même DATABASE_URL) ne prend ni verrou
    ni appel au système de fichiers."""
    global _engine, _url, _key
    key = (str(root), os.environ.get("DATABASE_URL", ""))
    eng = _engine
    if eng is not None and _key == key:
        return eng
    url = url_for(root)
    with _lock:
        if _engine is not None and _url == url:
            _key = key
            return _engine
        if _engine is not None:
            _engine.dispose()
        kw = {"future": True, "pool_pre_ping": True, **_pool_options(url)}
        if url.startswith("sqlite"):
            Path(root).mkdir(parents=True, exist_ok=True)
            kw["connect_args"] = {"check_same_thread": False, "timeout": 30}
        eng = sa.create_engine(url, **kw)
        if url.startswith("sqlite"):
            @sa.event.listens_for(eng, "connect")
            def _sqlite_pragmas(conn, _record):
                cur = conn.cursor()
                cur.execute("PRAGMA journal_mode=WAL")      # lectures pendant une écriture
                cur.execute("PRAGMA busy_timeout=30000")
                cur.close()
        try:
            metadata.create_all(eng)
            ensure_indexes(eng)
            with eng.begin() as c:
                row = c.execute(sa.select(schema_info.c.version)).first()
                if row is None:
                    c.execute(schema_info.insert().values(id=1, version=SCHEMA_VERSION))
                elif row.version < SCHEMA_VERSION:   # tables nouvelles créées ci-dessus, les autres intactes
                    c.execute(schema_info.update().values(version=SCHEMA_VERSION))
        except Exception as e:
            eng.dispose()
            raise RuntimeError(f"Base de données injoignable ({describe(url)}) : {e}") from e
        log.info("Base de données : %s", describe(url))
        _engine, _url, _key = eng, url, key
    _changed()
    import_files(root)
    return _engine


def dispose():
    global _engine, _url, _key
    with _lock:
        if _engine is not None:
            _engine.dispose()
        _engine, _url, _key = None, None, None
    _changed()


# ---------- import des fichiers existants ----------
def _read_json(p: Path):
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def _read_int(p: Path):
    try:
        return int(p.read_text(encoding="utf-8").strip())
    except (OSError, ValueError):
        return None


def import_files(root: Path) -> dict:
    """Recopie dans la base ce qui n'y est pas encore : fiches (card.json), compteurs, version promue, jobs.
    Ne modifie ni ne supprime aucun fichier. Une fiche ou un job illisible est ignoré (comme avant)."""
    from storage import _json_safe   # import tardif : storage importe ce module
    eng = _engine
    root = Path(root)
    done = {"models": 0, "jobs": 0}
    models_dir = root / "models"
    with eng.begin() as c:
        known_v = {(r.name, r.version) for r in c.execute(sa.select(model_versions.c.name, model_versions.c.version))}
        known_n = {r.name: r for r in c.execute(sa.select(model_names))}
        for mdir in sorted(p for p in models_dir.glob("*") if p.is_dir()) if models_dir.exists() else []:
            name = mdir.name
            versions = sorted(int(p.name[1:]) for p in mdir.glob("v*") if p.is_dir() and p.name[1:].isdigit())
            for v in versions:
                if (name, v) in known_v:
                    continue
                card = _read_json(mdir / f"v{v}" / "card.json")
                if not isinstance(card, dict):
                    continue
                card = {k: val for k, val in card.items() if k != "promoted"}
                card["name"], card["version"] = name, v
                c.execute(model_versions.insert().values(
                    name=name, version=v, created_at=str(card.get("created_at") or ""), card=_json_safe(card)))
                done["models"] += 1
            counter = max(_read_int(mdir / ".next_version") or 1, max(versions, default=0) + 1)
            promoted = _read_int(mdir / ".promoted")
            if promoted is not None and not (mdir / f"v{promoted}" / "card.json").exists():
                promoted = None
            if name not in known_n:
                c.execute(model_names.insert().values(name=name, next_version=counter, promoted=promoted))
            elif known_n[name].next_version < counter:
                c.execute(model_names.update().where(model_names.c.name == name).values(next_version=counter))
        known_j = {r.id for r in c.execute(sa.select(jobs.c.id))}
        jobs_dir = root / "jobs"
        for p in sorted(jobs_dir.glob("*.json")) if jobs_dir.exists() else []:
            job = _read_json(p)
            if not isinstance(job, dict) or not job.get("id") or job["id"] in known_j:
                continue
            c.execute(jobs.insert().values(id=str(job["id"]), status=str(job.get("status") or "error"),
                                           created_at=float(job.get("created_at") or 0.0), data=_json_safe(job)))
            known_j.add(job["id"])
            done["jobs"] += 1
    if done["models"]:
        _changed()
    if done["models"] or done["jobs"]:
        log.warning("Import des fichiers dans la base : %d version(s) de modèle, %d job(s).",
                    done["models"], done["jobs"])
    return done


def reset_for_tests(root: Path):
    """Tests seulement : vide toutes les tables de la base."""
    eng = engine(root)
    with eng.begin() as c:
        for t in (robot_samples, ab_tests, model_comments, webhooks, drift_alerts, schedules, audit_log, api_keys, users, app_settings, model_versions, model_names, jobs):
            c.execute(t.delete())
    _changed()
