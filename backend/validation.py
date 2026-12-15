"""Validation des lignes envoyées à la prédiction."""
import math

import dates

MAX_MESSAGES = 20


def _fr(x: float) -> str:
    """Nombre à la française dans les messages : 9,41 et non 9.41."""
    return f"{x:g}".replace(".", ",")


def is_empty(v) -> bool:
    return v is None or (isinstance(v, float) and math.isnan(v)) or (isinstance(v, str) and v.strip() == "")


def parse_number(v):
    """Convertit en float (accepte la virgule décimale). Renvoie None si impossible."""
    if is_empty(v):
        return None
    try:
        x = float(str(v).strip().replace(",", ".")) if isinstance(v, str) else float(v)
    except (TypeError, ValueError):
        return None
    return x if math.isfinite(x) else None


def _cap(messages):
    if len(messages) <= MAX_MESSAGES:
        return messages
    return messages[:MAX_MESSAGES] + [f"… et {len(messages) - MAX_MESSAGES} autres."]


def validate_rows(card: dict, rows: list[dict]):
    """Renvoie (erreurs, avertissements). Une erreur bloque la prédiction."""
    if not rows:
        return ["Aucune ligne à prédire."], []
    feats = card["features"]
    names = [f["name"] for f in feats]
    present = set().union(*(r.keys() for r in rows))
    missing = [n for n in names if n not in present]
    if missing:
        return [f"Colonnes manquantes : {', '.join(missing)}."], []

    errors, warnings = [], []
    # catégories connues en ensemble (une recherche dans la liste coûtait O(nombre de catégories) par cellule)
    known = {f["name"]: set(f["values"]) for f in feats
             if f["type"] not in ("date", "numeric", "text") and f.get("values_complete")}
    for i, row in enumerate(rows, start=1):
        if all(is_empty(row.get(n)) for n in names):
            errors.append(f"Ligne {i} : aucune valeur renseignée.")
            continue
        for f in feats:
            name, v = f["name"], row.get(f["name"])
            if is_empty(v):
                if f["type"] == "text":
                    warnings.append(f"Ligne {i}, {name} : texte vide, aucun mot-clé pris en compte.")
                    continue
                repl = "la valeur la plus fréquente" if f["type"] == "categorical" else "la médiane"
                warnings.append(f"Ligne {i}, {name} : valeur vide, remplacée par {repl} de l'entraînement.")
            elif f["type"] == "date":
                d = dates.parse_one(v, f.get("dayfirst", True))
                if d is None:
                    errors.append(f"Ligne {i}, {name} : « {v} » n'est pas une date valide (ex. {f.get('example', '2024-03-15')}).")
                elif not f["min"] <= d.date().isoformat() <= f["max"]:
                    warnings.append(f"Ligne {i}, {name} : {d.date().isoformat()} est hors de la période vue à "
                                    f"l'entraînement ({f['min']} au {f['max']}), la prédiction est moins fiable.")
            elif f["type"] == "numeric":
                x = parse_number(v)
                if x is None:
                    errors.append(f"Ligne {i}, {name} : « {v} » n'est pas un nombre valide.")
                elif x < f["min"] or x > f["max"]:
                    warnings.append(f"Ligne {i}, {name} : {_fr(x)} est hors de la plage vue à "
                                    f"l'entraînement ({_fr(f['min'])} à {_fr(f['max'])}), la prédiction est moins fiable.")
            elif f["type"] == "text":
                continue   # texte libre : tout texte est accepté, les mots inconnus sont ignorés
            elif name in known and str(v) not in known[name]:
                warnings.append(f"Ligne {i}, {name} : catégorie « {v} » inconnue du modèle, elle est ignorée.")
    return _cap(errors), _cap(warnings)
