"""Export et import d'un modèle sous forme de zip (model.joblib + card.json).

L'import valide la structure de l'archive et la fiche AVANT de charger quoi que ce soit.
Charger model.joblib exécute du code (pickle) : l'import exige donc une confirmation explicite
que la source est de confiance, et ne lit jamais l'archive avec extractall.
"""
import io
import json
import math
import stat
import zipfile
from datetime import datetime

import joblib

import storage

MODEL_FILE, CARD_FILE = "model.joblib", "card.json"
MAX_UNCOMPRESSED = 500 * 1024 * 1024   # 500 Mo : au-delà, l'archive est refusée (bombe zip)
MAX_RATIO = 200                         # taux de compression suspect

PICKLE_WARNING = ("Un modèle importé contient du code exécuté à son chargement (format pickle) : "
                  "n'importe que des fichiers que tu as exportés toi-même ou qui viennent d'une personne de confiance.")


# ---------- export ----------
def export_zip(name: str, version: int) -> tuple[str, bytes]:
    vdir = storage.model_files(name, version)
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        z.write(vdir / MODEL_FILE, MODEL_FILE)
        z.write(vdir / CARD_FILE, CARD_FILE)
    card = json.loads((vdir / CARD_FILE).read_text(encoding="utf-8"))
    return f"{card['name']}-v{card['version']}.zip", buf.getvalue()


# ---------- import ----------
def _unsafe(path: str) -> bool:
    p = path.replace("\\", "/")
    parts = [x for x in p.split("/") if x not in ("", ".")]
    return (p.startswith("/") or ":" in p or ".." in parts or not parts
            or any(ord(ch) < 32 for ch in p))


def _read_archive(content: bytes) -> tuple[bytes, bytes]:
    """Renvoie (octets de model.joblib, octets de card.json) après contrôle de l'archive."""
    try:
        z = zipfile.ZipFile(io.BytesIO(content))
    except zipfile.BadZipFile:
        raise ValueError("Ce fichier n'est pas une archive zip valide.")
    with z:
        entries = [i for i in z.infolist() if not i.is_dir()]
        dangerous = [i.filename for i in z.infolist() if _unsafe(i.filename)]
        if dangerous:
            raise ValueError(f"Archive refusée : chemins dangereux ({', '.join(dangerous[:5])}).")
        links = [i.filename for i in entries if stat.S_ISLNK(i.external_attr >> 16)]
        if links:
            raise ValueError(f"Archive refusée : liens symboliques ({', '.join(links[:5])}).")
        if any(i.flag_bits & 0x1 for i in entries):
            raise ValueError("Archive refusée : elle est protégée par un mot de passe.")
        total = sum(i.file_size for i in entries)
        packed = sum(i.compress_size for i in entries) or 1
        if total > MAX_UNCOMPRESSED or total / packed > MAX_RATIO:
            raise ValueError("Archive refusée : contenu trop volumineux une fois décompressé.")

        # Les deux fichiers peuvent être à la racine ou dans un seul dossier (ex. « v1/ »).
        names = [i.filename.replace("\\", "/") for i in entries]
        folders = {n.rsplit("/", 1)[0] if "/" in n else "" for n in names}
        base = {n.rsplit("/", 1)[-1] for n in names}
        if len(folders) != 1 or base != {MODEL_FILE, CARD_FILE} or len(names) != 2:
            raise ValueError(f"L'archive doit contenir exactement {MODEL_FILE} et {CARD_FILE} "
                             f"(trouvé : {', '.join(sorted(names)) or 'rien'}).")
        by_base = {n.rsplit("/", 1)[-1]: i for n, i in zip(names, entries)}
        return z.read(by_base[MODEL_FILE]), z.read(by_base[CARD_FILE])


def _num(v) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v)


def validate_card(card) -> list[str]:
    """Contrôle les champs dont dépendent la prédiction et l'affichage. Renvoie la liste des problèmes."""
    if not isinstance(card, dict):
        return ["la fiche doit être un objet JSON."]
    errors = []
    for key in ("algorithm", "target"):
        if not isinstance(card.get(key), str) or not card[key].strip():
            errors.append(f"champ « {key} » manquant ou vide.")
    if card.get("task") not in ("classification", "regression"):
        errors.append("champ « task » : 'classification' ou 'regression' attendu.")
    if not isinstance(card.get("metrics"), dict):
        errors.append("champ « metrics » manquant.")
    feats = card.get("features")
    if not isinstance(feats, list) or not feats:
        errors.append("champ « features » : liste de colonnes attendue.")
        return errors
    seen = set()
    for i, f in enumerate(feats, start=1):
        if not isinstance(f, dict) or not isinstance(f.get("name"), str) or not f["name"]:
            errors.append(f"colonne {i} : nom manquant.")
            continue
        n = f["name"]
        if n in seen:
            errors.append(f"colonne « {n} » en double.")
        seen.add(n)
        if f.get("type") == "numeric":
            if not all(_num(f.get(k)) for k in ("min", "max", "median")):
                errors.append(f"colonne « {n} » : min, max et median numériques attendus.")
        elif f.get("type") == "date":
            if not all(isinstance(f.get(k), str) for k in ("min", "max")):
                errors.append(f"colonne « {n} » : dates min et max attendues.")
        elif f.get("type") == "categorical":
            if not isinstance(f.get("values"), list):
                errors.append(f"colonne « {n} » : liste « values » attendue.")
        elif f.get("type") != "text":
            errors.append(f"colonne « {n} » : type 'numeric', 'categorical', 'date' ou 'text' attendu.")
    thr = card.get("threshold")
    if thr is not None and not (isinstance(thr, dict) and _num(thr.get("value")) and 0 < thr["value"] < 1
                                and isinstance(thr.get("positive_class"), str)):
        errors.append("champ « threshold » : seuil « value » entre 0 et 1 et « positive_class » attendus.")
    if isinstance(card.get("target"), str) and card["target"] in seen:
        errors.append("la cible figure parmi les colonnes attendues.")
    return errors


def import_zip(content: bytes, trusted: bool, new_name: str | None = None) -> dict:
    if not trusted:
        raise ValueError(PICKLE_WARNING + " Coche la confirmation pour importer.")
    model_bytes, card_bytes = _read_archive(content)
    try:
        card = json.loads(card_bytes.decode("utf-8-sig"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        raise ValueError("card.json n'est pas un JSON valide.")
    problems = validate_card(card)
    if problems:
        raise ValueError("Fiche du modèle invalide : " + " ; ".join(problems))

    # Source confirmée de confiance : on charge le modèle pour vérifier qu'il est utilisable
    # (mieux vaut une erreur claire maintenant qu'au moment de prédire).
    try:
        pipe = joblib.load(io.BytesIO(model_bytes))
    except Exception as e:
        raise ValueError(f"model.joblib est illisible ({type(e).__name__}) : "
                         "il a peut-être été créé avec une autre version de scikit-learn.")
    if not hasattr(pipe, "predict"):
        raise ValueError("model.joblib ne contient pas un modèle capable de prédire.")
    expected = getattr(pipe, "feature_names_in_", None)
    if expected is not None and set(map(str, expected)) != {f["name"] for f in card["features"]}:
        raise ValueError("Les colonnes du modèle ne correspondent pas à celles de la fiche.")

    origin = {k: card.get(k) for k in ("name", "version", "created_at")}
    card = {k: v for k, v in card.items() if k not in ("name", "version", "created_at", "imported_from")}
    card["imported_from"] = {**origin, "imported_at": datetime.now().isoformat(timespec="seconds")}
    name = (new_name or "").strip() or origin.get("name") or "modele-importe"
    return storage.save_imported_model(str(name), model_bytes, card)
