import csv
import hashlib
import io
import json
import math
import os
import re
import shutil
import threading
import unicodedata
from collections import OrderedDict
from datetime import datetime
from pathlib import Path

import joblib
import pandas as pd
import sqlalchemy as sa

import db

# MLHUB_STORAGE permet de pointer vers un autre dossier (essais, copie de sauvegarde…).
ROOT = Path(os.environ.get("MLHUB_STORAGE") or Path(__file__).resolve().parent.parent / "storage")
DATASETS = ROOT / "datasets"
MODELS = ROOT / "models"
for p in (DATASETS, MODELS):
    p.mkdir(parents=True, exist_ok=True)

_save_lock = threading.Lock()


def max_upload_bytes() -> int:
    """MLHUB_MAX_UPLOAD_MB : taille maximale d'un fichier importé (1024 Mo par défaut, comme nginx ; 0 : sans limite)."""
    try:
        return max(0, int(os.environ.get("MLHUB_MAX_UPLOAD_MB", "1024"))) * 1024 * 1024
    except ValueError:
        return 1024 * 1024 * 1024


class TooLarge(ValueError):
    """Fichier envoyé plus gros que la limite (réponse 413)."""


def too_large(limit: int) -> "TooLarge":
    return TooLarge(f"Fichier trop volumineux : {limit // (1024 * 1024)} Mo au plus (MLHUB_MAX_UPLOAD_MB).")


def _copy_limited(src, out, limit: int):
    total = 0
    while True:
        block = src.read(1024 * 1024)
        if not block:
            return
        total += len(block)
        if limit and total > limit:
            raise too_large(limit)
        out.write(block)


def slug(s: str) -> str:
    # Les accents sont translittérés (« Modèle été » → « modele-ete ») au lieu d'être supprimés.
    # Un nom déjà normalisé reste identique : les modèles et datasets existants gardent leur identifiant.
    s = unicodedata.normalize("NFKD", s).encode("ascii", "ignore").decode("ascii")
    return re.sub(r"[^a-zA-Z0-9_-]+", "-", s.strip()).strip("-").lower() or "item"


# ---------- datasets ----------
def save_dataset(filename: str, content) -> str:
    """`content` : octets, ou fichier binaire copié sur le disque par morceaux de 1 Mo."""
    base = slug(Path(filename).stem)
    with _save_lock:
        ds_id, i = base, 2
        while (DATASETS / f"{ds_id}.csv").exists():
            ds_id, i = f"{base}-{i}", i + 1
        path = DATASETS / f"{ds_id}.csv"
        limit = max_upload_bytes()
        if isinstance(content, (bytes, bytearray)):
            if limit and len(content) > limit:
                raise too_large(limit)
            path.write_bytes(content)
        else:
            try:
                with path.open("wb") as out:
                    _copy_limited(content, out, limit)
            except BaseException:
                path.unlink(missing_ok=True)
                raise
    return ds_id


CHUNK_ROWS = 100_000          # lignes lues à la fois
ENCODINGS = ("utf-8-sig", "cp1252", "latin-1")   # même ordre d'essai qu'avant


def _sniff(first_line: str):
    """Séparateur et guillemet devinés sur la 1re ligne, comme le faisait pandas (sep=None)."""
    dialect = csv.Sniffer().sniff(first_line)
    return dialect.delimiter, dialect.quotechar or '"'


def _read_chunks(source, encoding: str) -> pd.DataFrame:
    if hasattr(source, "read"):
        source.seek(0)
        head = source.read(64 * 1024)
        source.seek(0)
    else:
        with Path(source).open("rb") as f:
            head = f.read(64 * 1024)
    text = head.decode(encoding, errors="ignore")
    first = text.splitlines()[0] if text.strip() else ""
    if not first.strip():
        raise ValueError("Le CSV est vide.")
    sep, quote = _sniff(first)
    # Moteur C, par morceaux : le fichier n'est jamais décodé ni copié en entier en mémoire.
    reader = pd.read_csv(source, sep=sep, quotechar=quote, encoding=encoding, chunksize=CHUNK_ROWS,
                         skipinitialspace=False)
    chunks = list(reader)
    if not chunks:
        return pd.DataFrame()
    if len(chunks) == 1:
        return chunks[0]
    # Une colonne lue comme nombre dans un morceau et comme texte dans un autre redevient du texte partout,
    # comme si le fichier avait été lu d'un seul coup.
    def numeric(s):
        return pd.api.types.is_numeric_dtype(s) and not pd.api.types.is_bool_dtype(s)
    text_dtype = {}
    for c in chunks[0].columns:
        kinds = [numeric(ch[c]) for ch in chunks]
        if any(kinds) and not all(kinds):
            text_dtype[c] = next(ch[c].dtype for ch, k in zip(chunks, kinds) if not k)
    df = pd.concat(chunks, ignore_index=True)
    for c, dtype in text_dtype.items():
        df[c] = df[c].map(lambda v: v if pd.isna(v) else str(v)).astype(dtype)
    return df


def read_csv_source(source) -> pd.DataFrame:
    """Lit un CSV (chemin ou fichier binaire) : encodage UTF-8 ou Windows, séparateur détecté,
    virgule décimale convertie."""
    last = None
    for enc in ENCODINGS:
        try:
            df = _read_chunks(source, enc)
            break
        except UnicodeDecodeError as e:
            last = e
    else:
        raise last
    if df.empty or len(df.columns) == 0:
        raise ValueError("Le CSV est vide.")
    df.columns = [str(c).strip() for c in df.columns]
    for c in df.columns:
        if pd.api.types.is_numeric_dtype(df[c]) or pd.api.types.is_bool_dtype(df[c]):
            continue
        s = df[c].dropna()
        if s.empty:
            continue
        conv = pd.to_numeric(s.astype(str).str.strip().str.replace(",", ".", regex=False), errors="coerce")
        if conv.notna().all():
            df[c] = pd.to_numeric(df[c].astype(str).str.strip().str.replace(",", ".", regex=False),
                                  errors="coerce")
    return df


def read_csv_bytes(content: bytes) -> pd.DataFrame:
    return read_csv_source(io.BytesIO(content))


# ---------- Excel ----------
# Un classeur .xlsx est converti en CSV à l'import : tout le reste de ML Hub ne voit que des CSV.
XLSX_MAGIC = b"PK\x03\x04"          # un .xlsx est une archive zip
XLS_MAGIC = b"\xd0\xcf\x11\xe0"     # ancien format binaire (.xls)
OLD_XLS = ("Ancien format Excel (.xls) non pris en charge : ouvre-le dans Excel et enregistre-le en .xlsx "
           "(ou en CSV).")


def _head(source, n=8) -> bytes:
    source.seek(0)
    b = source.read(n)
    source.seek(0)
    return b


def is_excel(filename: str, source) -> bool:
    """Reconnaît un classeur à son contenu (un .xlsx renommé en .csv est aussi reconnu)."""
    head = _head(source)
    if head.startswith(XLS_MAGIC) or Path(filename or "").suffix.lower() == ".xls":
        raise ValueError(OLD_XLS)
    return head.startswith(XLSX_MAGIC)


def _workbook(source):
    import openpyxl
    from zipfile import BadZipFile
    source.seek(0)
    try:
        return openpyxl.load_workbook(source, read_only=True, data_only=True)
    except (BadZipFile, KeyError, OSError, ValueError) as e:
        raise ValueError(f"Classeur Excel illisible ({type(e).__name__}) : enregistre-le à nouveau en .xlsx.")


def excel_sheets(source) -> list[dict]:
    """Feuilles non vides du classeur : nom, nombre de lignes de données (en-tête exclu), de colonnes.
    Les valeurs affichées des formules sont lues (data_only) ; une feuille de graphique est ignorée."""
    wb = _workbook(source)
    out = []
    try:
        for ws in wb.worksheets:
            rows = cols = 0
            for row in ws.iter_rows(values_only=True):
                filled = [i for i, v in enumerate(row) if v is not None and str(v).strip() != ""]
                if filled:
                    rows += 1
                    cols = max(cols, filled[-1] + 1)
            if rows:
                out.append({"name": ws.title, "n_rows": rows - 1, "n_cols": cols})
    finally:
        wb.close()
    return out


def pick_sheet(sheets: list[dict], sheet: str | None) -> str:
    names = [s["name"] for s in sheets]
    if not names:
        raise ValueError("Le classeur Excel est vide.")
    if sheet is None or sheet == "":
        if len(names) > 1:
            raise ValueError(f"Ce classeur a plusieurs feuilles ({', '.join(names)}) : choisis celle à importer.")
        return names[0]
    if sheet not in names:
        raise ValueError(f"Feuille « {sheet} » introuvable ou vide. Feuilles du classeur : {', '.join(names)}.")
    return sheet


def excel_to_csv(source, sheet: str | None) -> tuple[bytes, str, bool]:
    """Convertit la feuille choisie en CSV. Renvoie (octets du CSV, feuille lue, classeur à plusieurs feuilles).
    Lignes et colonnes entièrement vides retirées (mise en forme d'Excel) ; dates au format AAAA-MM-JJ."""
    sheets = excel_sheets(source)
    name = pick_sheet(sheets, sheet)
    source.seek(0)
    df = pd.read_excel(source, sheet_name=name, engine="openpyxl")
    df = df.dropna(how="all").dropna(axis=1, how="all")
    if df.empty or len(df.columns) == 0:
        raise ValueError(f"La feuille « {name} » ne contient pas de tableau.")
    unnamed = [c for c in df.columns if str(c).startswith("Unnamed:")]
    if len(unnamed) == len(df.columns):
        raise ValueError(f"La feuille « {name} » n'a pas de ligne d'en-tête (noms de colonnes) en première ligne.")
    df.columns = [f"colonne_{i + 1}" if str(c).startswith("Unnamed:") else str(c).strip()
                  for i, c in enumerate(df.columns)]
    if len(set(df.columns)) != len(df.columns):
        dup = sorted({c for c in df.columns if list(df.columns).count(c) > 1})
        raise ValueError(f"Noms de colonnes en double dans la feuille « {name} » : {', '.join(dup)}.")
    for c in df.columns:   # date seule (minuit partout) : AAAA-MM-JJ, sinon AAAA-MM-JJ HH:MM:SS
        if pd.api.types.is_datetime64_any_dtype(df[c]):
            s = df[c].dropna()
            fmt = "%Y-%m-%d" if (s.dt.normalize() == s).all() else "%Y-%m-%d %H:%M:%S"
            df[c] = df[c].dt.strftime(fmt)
    return df.to_csv(index=False).encode("utf-8"), name, len(sheets) > 1


# Datasets déjà lus gardés en mémoire : un CSV est relu à chaque fiche de dataset, contrôle de fuite,
# lancement d'entraînement, réentraînement… et sa lecture (encodage, séparateur, virgule décimale) coûte cher.
# Clé : chemin, taille et date du fichier (un fichier remplacé est relu). Borne : MLHUB_DATASET_CACHE_MB
# (512 Mo par défaut, mémoire occupée par les tableaux ; 0 : pas de cache). Chaque lecture renvoie une copie
# légère : avec pandas 3 (copy-on-write), la modifier ne touche jamais le tableau gardé.
_ds_cache: "OrderedDict[str, tuple]" = OrderedDict()    # chemin → (empreinte, tableau, octets)
_ds_lock = threading.Lock()


def _dataset_cache_bytes() -> int:
    try:
        return max(0, int(os.environ.get("MLHUB_DATASET_CACHE_MB", "512"))) * 1024 * 1024
    except ValueError:
        return 512 * 1024 * 1024


def load_dataset(ds_id: str) -> pd.DataFrame:
    path = DATASETS / f"{slug(ds_id)}.csv"
    try:
        st = path.stat()
    except FileNotFoundError:
        raise FileNotFoundError(f"Dataset '{ds_id}' introuvable.") from None
    key, stamp = os.path.abspath(path), (st.st_size, st.st_mtime_ns)
    with _ds_lock:
        hit = _ds_cache.get(key)
        if hit and hit[0] == stamp:
            _ds_cache.move_to_end(key)
            return hit[1].copy(deep=False)
    df = read_csv_source(path)
    budget = _dataset_cache_bytes()
    size = int(df.memory_usage(deep=True).sum())
    with _ds_lock:
        _ds_cache.pop(key, None)
        if budget and size <= budget:
            _ds_cache[key] = (stamp, df, size)
            while sum(v[2] for v in _ds_cache.values()) > budget:
                _ds_cache.popitem(last=False)
    return df.copy(deep=False)


def forget_datasets():
    with _ds_lock:
        _ds_cache.clear()


def delete_dataset(ds_id: str):
    path = DATASETS / f"{slug(ds_id)}.csv"
    if not path.exists():
        raise FileNotFoundError(f"Dataset '{ds_id}' introuvable.")
    path.unlink()
    with _ds_lock:
        _ds_cache.pop(os.path.abspath(path), None)


def list_datasets():
    return sorted(p.stem for p in DATASETS.glob("*.csv"))


# ---------- versions des datasets ----------
# Chaque entraînement garde le fichier exact qui l'a nourri dans datasets/.versions/<sha256>.csv (un lien
# physique quand le système le permet : pas de place en plus tant que le dataset existe), et son empreinte
# dans la fiche (`dataset_sha256`). Supprimer ou remplacer le dataset ne perd donc pas les données d'une
# version ; elles se téléchargent ou se réimportent depuis la fiche. Une copie n'est effacée que quand plus
# aucune version de modèle ne la cite (prune_snapshots).
SNAPSHOTS = DATASETS / ".versions"


def file_sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for block in iter(lambda: f.read(1024 * 1024), b""):
            h.update(block)
    return h.hexdigest()


def snapshot_dataset(ds_id: str) -> dict:
    """Garde une copie figée du dataset ; renvoie {sha256, bytes} pour la fiche."""
    src = DATASETS / f"{slug(ds_id)}.csv"
    if not src.exists():
        raise FileNotFoundError(f"Dataset '{ds_id}' introuvable.")
    sha = file_sha256(src)
    SNAPSHOTS.mkdir(parents=True, exist_ok=True)
    dst = SNAPSHOTS / f"{sha}.csv"
    with _save_lock:
        if not dst.exists():
            tmp = SNAPSHOTS / f".{sha}.{os.getpid()}.tmp"
            try:
                os.link(src, tmp)              # même contenu, sans copie
            except OSError:
                shutil.copyfile(src, tmp)
            os.replace(tmp, dst)
    return {"sha256": sha, "bytes": src.stat().st_size}


def snapshot_path(sha: str) -> Path:
    if not sha or not all(ch in "0123456789abcdef" for ch in sha) or len(sha) != 64:
        raise FileNotFoundError("Empreinte de dataset invalide.")
    path = SNAPSHOTS / f"{sha}.csv"
    if not path.exists():
        raise FileNotFoundError("Les données d'entraînement de cette version ne sont pas conservées sur ce "
                                "serveur (modèle entraîné avant cette fonction, ou importé).")
    return path


def restore_snapshot(sha: str, name: str) -> str:
    """Réimporte le fichier figé comme nouveau dataset (nom libre suivant `name`, ex. ventes-3)."""
    with snapshot_path(sha).open("rb") as f:
        return save_dataset(f"{name}.csv", f)


def prune_snapshots(keep=()) -> int:
    """Efface les copies figées qu'aucune version de modèle ne cite plus (`keep` : empreintes des
    entraînements encore en cours). Renvoie leur nombre."""
    if not SNAPSHOTS.exists():
        return 0
    # seule l'empreinte est lue (pas les fiches entières)
    with _db().connect() as c:
        used = {r[0] for r in c.execute(sa.select(db.model_versions.c.card["dataset_sha256"].as_string()))}
    used |= set(keep)
    n = 0
    for p in SNAPSHOTS.glob("*.csv"):
        if p.stem not in used:
            try:
                p.unlink()
                n += 1
            except OSError:
                pass
    return n


# ---------- modèles ----------
# Les numéros de version ne sont jamais réutilisés : chaque dossier de modèle garde un compteur caché
# (.next_version), conservé même quand toutes ses versions sont supprimées. Pour un modèle créé avant ce
# compteur, on repart du plus grand numéro présent (une version supprimée avant ne peut pas être connue).
COUNTER = ".next_version"
PROMOTED = ".promoted"   # numéro de la version promue (celle proposée par défaut pour prédire)


def _versions(model_dir: Path) -> list[int]:
    return [int(p.name[1:]) for p in model_dir.glob("v*") if p.is_dir() and p.name[1:].isdigit()]


def _read_counter(model_dir: Path) -> int:
    try:
        return int((model_dir / COUNTER).read_text(encoding="utf-8").strip())
    except (OSError, ValueError):
        return 1


# ---------- base de données (référence) ----------
# Fiches, compteurs et version promue sont lus dans la base (db.py) ; les fichiers d'avant restent écrits
# en copie à chaque changement. La base suit le dossier de stockage courant (MODELS.parent) : SQLite dans
# ce dossier, ou PostgreSQL si DATABASE_URL est défini.
def _db():
    return db.engine(MODELS.parent)


# ---------- cache des fiches et de la version promue ----------
# Une version est immuable : sa fiche ne change que par replace_card. Fiches, liste des versions et version
# promue sont donc gardées en mémoire, et oubliées (par nom) à chaque écriture qui les touche : promotion,
# suppression, renommage, nouvelle version, mise à niveau de fiche. Une prédiction ne fait ainsi plus aucune
# requête à la base pour retrouver sa fiche. Le cache est propre à ce processus : la base ne doit être écrite
# que par ce serveur (un seul processus uvicorn, voir docs/architecture.md). Il est vidé quand la base change
# de moteur ou reçoit des fichiers importés (db.on_change).
CARD_CACHE_SIZE = 512
_meta_lock = threading.Lock()
_meta_gen = 0                                   # change à chaque oubli : une lecture commencée avant n'est pas gardée
_names_cache: dict = {}                         # nom → (versions triées, version promue existante ou None)
_cards_cache: "OrderedDict[tuple, str]" = OrderedDict()   # (nom, version) → fiche en JSON (copie neuve à chaque lecture)


def forget_cards(name: str | None = None):
    """Oublie les fiches et versions en cache (toutes, ou celles d'un nom). À appeler APRÈS l'écriture en base."""
    global _meta_gen
    with _meta_lock:
        _meta_gen += 1
        if name is None:
            _names_cache.clear()
            _cards_cache.clear()
            return
        _names_cache.pop(name, None)
        for k in [k for k in _cards_cache if k[0] == name]:
            del _cards_cache[k]


db.on_change(forget_cards)


def _name_info(name: str) -> tuple[tuple, int | None]:
    with _meta_lock:
        hit = _names_cache.get(name)
        gen = _meta_gen
    if hit is not None:
        return hit
    with _db().connect() as c:
        versions = tuple(sorted(_db_versions(c, name)))
        row = _db_name(c, name)
    promoted = row.promoted if row is not None and row.promoted in versions else None
    info = (versions, promoted)
    with _meta_lock:
        if gen == _meta_gen and len(_names_cache) < 10_000:
            _names_cache[name] = info
    return info


def _card_text(name: str, version: int) -> str | None:
    key = (name, version)
    with _meta_lock:
        hit = _cards_cache.get(key)
        gen = _meta_gen
        if hit is not None:
            _cards_cache.move_to_end(key)
            return hit
    with _db().connect() as c:
        row = _card_row(c, name, version)
    if row is None:
        return None
    text = json.dumps(row.card, ensure_ascii=False)
    with _meta_lock:
        if gen == _meta_gen:
            _cards_cache[key] = text
            while len(_cards_cache) > CARD_CACHE_SIZE:
                _cards_cache.popitem(last=False)
    return text


def _db_versions(c, name: str) -> list[int]:
    return [r.version for r in c.execute(
        sa.select(db.model_versions.c.version).where(db.model_versions.c.name == name))]


def _db_name(c, name: str, lock=False):
    q = sa.select(db.model_names).where(db.model_names.c.name == name)
    return c.execute(q.with_for_update() if lock else q).first()


def _set_name(c, name: str, **values):
    if _db_name(c, name) is None:
        c.execute(db.model_names.insert().values(name=name, next_version=values.pop("next_version", 1), **values))
    elif values:
        c.execute(db.model_names.update().where(db.model_names.c.name == name).values(**values))


def _write_counter_file(model_dir: Path, nxt: int):
    model_dir.mkdir(parents=True, exist_ok=True)
    (model_dir / COUNTER).write_text(str(nxt), encoding="utf-8")


def _new_version_dir(name: str):
    """Réserve la prochaine version (sous verrou, et ligne verrouillée en base : deux écritures ne visent
    jamais la même). Le numéro tient compte de la base, des dossiers et du compteur fichier."""
    with _save_lock, _db().begin() as c:
        model_dir = MODELS / name
        model_dir.mkdir(exist_ok=True)
        row = _db_name(c, name, lock=True)
        version = max(row.next_version if row else 1,
                      max(_db_versions(c, name), default=0) + 1,
                      max(_versions(model_dir), default=0) + 1,
                      _read_counter(model_dir))
        vdir = model_dir / f"v{version}"
        vdir.mkdir()
        _set_name(c, name, next_version=version + 1)
        _write_counter_file(model_dir, version + 1)
    return version, vdir


def _json_safe(o):
    """NaN et infini n'existent pas en JSON : ils deviennent null (sinon la fiche serait illisible par l'API)."""
    if isinstance(o, dict):
        return {k: _json_safe(v) for k, v in o.items()}
    if isinstance(o, list):
        return [_json_safe(v) for v in o]
    if isinstance(o, float) and not math.isfinite(o):
        return None
    return o


def _write_card(vdir: Path, card: dict):
    """Fiche en base (référence) puis en copie dans card.json. Écrite en dernier : une version sans fiche
    n'apparaît pas dans le catalogue."""
    card = _json_safe({k: v for k, v in card.items() if k != "promoted"})   # calculé à la lecture
    (vdir / "card.json").write_text(json.dumps(card, ensure_ascii=False, indent=2), encoding="utf-8")
    with _db().begin() as c:
        c.execute(db.model_versions.insert().values(name=card["name"], version=card["version"],
                                                     created_at=card["created_at"], card=card))
    forget_cards(card["name"])


def replace_card(name: str, version: int, card: dict):
    """Remplace la fiche d'une version (base et copie card.json). Sert aux mises à niveau de fiches."""
    name, version = slug(name), int(version)
    card = _json_safe({**{k: v for k, v in card.items() if k != "promoted"}, "name": name, "version": version})
    with _db().begin() as c:
        n = c.execute(db.model_versions.update().where(db.model_versions.c.name == name)
                      .where(db.model_versions.c.version == version).values(card=card)).rowcount
    forget_cards(name)
    if not n:
        raise FileNotFoundError("Modèle introuvable.")
    vdir = MODELS / name / f"v{version}"
    if vdir.is_dir():
        (vdir / "card.json").write_text(json.dumps(card, ensure_ascii=False, indent=2), encoding="utf-8")


def save_model(name: str, pipeline, card: dict) -> dict:
    name = slug(name)
    version, vdir = _new_version_dir(name)
    card = {**card, "name": name, "version": version,
            "created_at": datetime.now().isoformat(timespec="seconds")}
    joblib.dump(pipeline, vdir / "model.joblib")
    _write_card(vdir, card)
    return card


def save_imported_model(name: str, model_bytes: bytes, card: dict) -> dict:
    """Enregistre un modèle importé comme nouvelle version de `name` (fichiers déjà validés)."""
    name = slug(name)
    version, vdir = _new_version_dir(name)
    card = {**card, "name": name, "version": version,
            "created_at": datetime.now().isoformat(timespec="seconds")}
    try:
        (vdir / "model.joblib").write_bytes(model_bytes)
        _write_card(vdir, card)
    except OSError:
        shutil.rmtree(vdir, ignore_errors=True)
        raise
    return card


def _card_row(c, name: str, version: int):
    return c.execute(sa.select(db.model_versions.c.card).where(db.model_versions.c.name == name)
                     .where(db.model_versions.c.version == int(version))).first()


def model_files(name: str, version: int) -> Path:
    name = slug(name)
    vdir = MODELS / name / f"v{int(version)}"
    known = int(version) in _name_info(name)[0]
    if not known or not (vdir / "model.joblib").exists():
        raise FileNotFoundError("Modèle introuvable.")
    return vdir


def load_card(name: str, version: int) -> dict:
    """Fiche de la version (copie neuve : l'appelant peut la modifier sans toucher au cache)."""
    name, version = slug(name), int(version)
    text = _card_text(name, version)
    if text is None:
        raise FileNotFoundError("Modèle introuvable.")
    card = json.loads(text)
    card["promoted"] = _name_info(name)[1] == version
    return card


def promoted_version(name: str) -> int | None:
    """Version promue du modèle, ou None (aucune, ou version supprimée depuis)."""
    return _name_info(slug(name))[1]


def resolve_version(name: str) -> int:
    """Version à utiliser quand l'appelant n'en précise pas : la promue, sinon la plus récente."""
    name = slug(name)
    versions, promoted = _name_info(name)
    if not versions:
        raise FileNotFoundError(f"Modèle « {name} » introuvable.")
    return promoted or max(versions)


def promote(name: str, version: int) -> int:
    """Marque une version comme celle à utiliser par défaut (remplace la précédente)."""
    name, version = slug(name), int(version)
    with _save_lock, _db().begin() as c:
        if _card_row(c, name, version) is None:
            raise FileNotFoundError("Modèle introuvable.")
        _set_name(c, name, promoted=version)
        (MODELS / name).mkdir(exist_ok=True)
        (MODELS / name / PROMOTED).write_text(str(version), encoding="utf-8")
    forget_cards(name)
    return version


def unpromote(name: str):
    name = slug(name)
    with _save_lock, _db().begin() as c:
        if not _db_versions(c, name):
            raise FileNotFoundError("Modèle introuvable.")
        _set_name(c, name, promoted=None)
        (MODELS / name / PROMOTED).unlink(missing_ok=True)
    forget_cards(name)


# Modèles chargés gardés en mémoire : relire model.joblib à chaque prédiction coûte cher (une forêt pèse
# souvent des dizaines de Mo). Chaque entrée garde l'empreinte du fichier (chemin, taille, date) : si le
# fichier a changé ou disparu, il est relu. Suppression et renommage vident aussi les entrées concernées.
# Bornes : MLHUB_MODEL_CACHE modèles (8 par défaut, 0 : pas de cache) et MLHUB_MODEL_CACHE_MB Mo de fichiers
# model.joblib (2048 par défaut, 0 : sans borne de taille). Un modèle demandé par plusieurs requêtes à la fois
# n'est chargé qu'une fois : les autres attendent ce chargement au lieu d'en faire chacune un.
MODEL_CACHE_SIZE = int(os.environ.get("MLHUB_MODEL_CACHE", "8"))   # 0 : pas de cache
_cache: "OrderedDict[tuple, tuple]" = OrderedDict()                 # clé → (empreinte, pipeline, octets)
_cache_lock = threading.Lock()
_loading: dict = {}                                                  # clé → verrou du chargement en cours
cache_stats = {"hits": 0, "loads": 0}


def _model_cache_bytes() -> int:
    try:
        return max(0, int(os.environ.get("MLHUB_MODEL_CACHE_MB", "2048"))) * 1024 * 1024
    except ValueError:
        return 2048 * 1024 * 1024


def _cached(key, stamp):
    with _cache_lock:
        hit = _cache.get(key)
        if hit and hit[0] == stamp:
            _cache.move_to_end(key)
            cache_stats["hits"] += 1
            return hit[1]
    return None


def load_pipeline(name: str, version: int):
    path = MODELS / slug(name) / f"v{int(version)}" / "model.joblib"
    st = path.stat()                       # FileNotFoundError si la version n'existe pas
    key, stamp = (os.path.abspath(path),), (st.st_size, st.st_mtime_ns)
    pipe = _cached(key, stamp)
    if pipe is not None:
        return pipe
    with _cache_lock:
        lock = _loading.setdefault(key, threading.Lock())
    with lock:                             # un seul chargement à la fois pour ce fichier
        pipe = _cached(key, stamp)         # chargé pendant l'attente par une autre requête
        if pipe is not None:
            return pipe
        pipe = joblib.load(path)
        with _cache_lock:
            cache_stats["loads"] += 1
            _loading.pop(key, None)
            budget = _model_cache_bytes()
            if MODEL_CACHE_SIZE > 0 and (not budget or st.st_size <= budget):
                _cache[key] = (stamp, pipe, st.st_size)
                _cache.move_to_end(key)
                while len(_cache) > MODEL_CACHE_SIZE or (budget and sum(v[2] for v in _cache.values()) > budget):
                    _cache.popitem(last=False)
    return pipe


def forget_models(name: str | None = None):
    """Vide le cache (tout, ou les versions d'un modèle)."""
    with _cache_lock:
        if name is None:
            _cache.clear()
            return
        prefix = os.path.abspath(MODELS / slug(name)) + os.sep
        for k in [k for k in _cache if k[0].startswith(prefix)]:
            del _cache[k]


def delete_model(name: str, version: int):
    name, version = slug(name), int(version)
    model_dir = MODELS / name
    with _save_lock, _db().begin() as c:
        if _card_row(c, name, version) is None:
            raise FileNotFoundError("Modèle introuvable.")
        row = _db_name(c, name, lock=True)
        nxt = max(row.next_version if row else 1, max(_db_versions(c, name), default=0) + 1,
                  max(_versions(model_dir), default=0) + 1 if model_dir.exists() else 1, _read_counter(model_dir))
        c.execute(db.model_versions.delete().where(db.model_versions.c.name == name)
                  .where(db.model_versions.c.version == version))
        values = {"next_version": nxt}
        if row is not None and row.promoted == version:   # la version promue vient d'être supprimée
            values["promoted"] = None
            (model_dir / PROMOTED).unlink(missing_ok=True)
        _set_name(c, name, **values)
        shutil.rmtree(model_dir / f"v{version}", ignore_errors=True)
        forget_models(name)
        # Le nom (et son compteur) reste, même sans version : un nouvel entraînement continuera la numérotation.
        _write_counter_file(model_dir, nxt)
    forget_cards(name)


def delete_all_versions(name: str) -> int:
    """Supprime toutes les versions d'un modèle (le compteur reste). Renvoie le nombre de versions supprimées."""
    name = slug(name)
    model_dir = MODELS / name
    with _save_lock, _db().begin() as c:
        versions = _db_versions(c, name)
        if not versions:
            raise FileNotFoundError("Modèle introuvable.")
        row = _db_name(c, name, lock=True)
        nxt = max(row.next_version if row else 1, max(versions) + 1,
                  max(_versions(model_dir), default=0) + 1 if model_dir.exists() else 1, _read_counter(model_dir))
        c.execute(db.model_versions.delete().where(db.model_versions.c.name == name))
        _set_name(c, name, next_version=nxt, promoted=None)
        for v in versions:
            shutil.rmtree(model_dir / f"v{v}", ignore_errors=True)
        forget_models(name)
        (model_dir / PROMOTED).unlink(missing_ok=True)
        _write_counter_file(model_dir, nxt)
    forget_cards(name)
    return len(versions)


def rename_model(name: str, new_name: str) -> str:
    """Renomme toutes les versions d'un modèle. Renvoie le nouveau nom normalisé."""
    old, new_slug = slug(name), slug(new_name)
    src, dst = MODELS / old, MODELS / new_slug
    with _save_lock, _db().begin() as c:
        versions = _db_versions(c, old)
        if not versions:
            raise FileNotFoundError("Modèle introuvable.")
        if new_slug == old:
            return new_slug
        if _db_versions(c, new_slug):
            raise ValueError(f"Un modèle nommé '{new_slug}' existe déjà.")
        if _db_name(c, new_slug) is not None or dst.exists():
            raise ValueError(f"Le nom '{new_slug}' a déjà servi à un modèle supprimé : ses numéros de version "
                             "ne peuvent pas être réutilisés, choisis un autre nom.")
        row = _db_name(c, old, lock=True)
        nxt = max(row.next_version if row else 1, max(versions) + 1,
                  max(_versions(src), default=0) + 1 if src.exists() else 1, _read_counter(src))
        promoted = row.promoted if row is not None and row.promoted in versions else None
        c.execute(db.model_names.delete().where(db.model_names.c.name == old))
        c.execute(db.model_names.insert().values(name=new_slug, next_version=nxt, promoted=promoted))
        for v in versions:
            card = dict(_card_row(c, old, v).card)
            card["name"] = new_slug
            c.execute(db.model_versions.update().where(db.model_versions.c.name == old)
                      .where(db.model_versions.c.version == v).values(name=new_slug, card=card))
        forget_models(old)
        if src.exists():
            _write_counter_file(src, nxt)
            src.rename(dst)
            for p in dst.glob("v*/card.json"):   # copies des fiches
                try:
                    card = json.loads(p.read_text(encoding="utf-8"))
                except (OSError, ValueError):
                    continue
                card["name"] = new_slug
                p.write_text(json.dumps(card, ensure_ascii=False, indent=2), encoding="utf-8")
    forget_cards(old)
    forget_cards(new_slug)
    return new_slug


def list_cards(name: str | None = None):
    """Fiches de toutes les versions (ou de celles d'un nom), les plus récentes d'abord."""
    q = sa.select(db.model_versions.c.name, db.model_versions.c.version, db.model_versions.c.card)
    qn = sa.select(db.model_names)
    if name is not None:
        q = q.where(db.model_versions.c.name == slug(name))
        qn = qn.where(db.model_names.c.name == slug(name))
    with _db().connect() as c:
        promoted = {r.name: r.promoted for r in c.execute(qn)}
        cards = []
        for r in c.execute(q):
            card = dict(r.card)
            card["promoted"] = promoted.get(r.name) == r.version
            cards.append(card)
    return sorted(cards, key=lambda c: c.get("created_at") or "", reverse=True)
