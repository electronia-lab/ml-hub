"""Explication d'une prédiction : ce que chaque colonne y a apporté, par rapport à un cas type.

Le cas type est construit depuis la fiche du modèle : médiane pour un nombre, valeur la plus fréquente pour
une catégorie, milieu de la période vue pour une date. Il marche donc aussi pour un modèle importé ou dont le
dataset a été supprimé.

La part de chaque colonne est sa valeur de Shapley « par rapport à une référence » : la variation moyenne de
la prédiction quand on remplace la valeur type de la colonne par la vraie, en moyenne sur tous les ordres
possibles de remplacement. Les parts s'additionnent exactement : prédiction du cas type + somme des parts =
prédiction de la ligne. Calcul exact jusqu'à 12 colonnes (2^12 lignes évaluées), par tirage de 400 ordres
au-delà.
"""
from datetime import date
from math import factorial

import numpy as np
import pandas as pd

import trainer
from threshold import label

EXACT_MAX = 12
N_PERMUTATIONS = 400


def baseline_row(card: dict) -> dict:
    row = {}
    for f in card["features"]:
        if f["type"] == "numeric":
            row[f["name"]] = f["median"]
        elif f["type"] == "date":
            a, b = date.fromisoformat(f["min"]), date.fromisoformat(f["max"])
            row[f["name"]] = date.fromordinal((a.toordinal() + b.toordinal()) // 2).isoformat()
        elif f["type"] == "text":
            row[f["name"]] = ""   # cas type : aucun mot
        else:
            row[f["name"]] = f["values"][0] if f.get("values") else None
    return row


def _output(pipe, card: dict, pred):
    """Quoi expliquer : une valeur (régression) ou la probabilité d'une classe (classification)."""
    if card["task"] == "regression":
        return (lambda df: pipe.predict(df).astype(float)), {"kind": "value"}
    if not hasattr(pipe, "predict_proba"):
        raise ValueError("Ce modèle ne donne pas de probabilités : sa prédiction ne peut pas être expliquée.")
    classes = [label(c) for c in pipe.classes_]
    thr = card.get("threshold")
    target = thr["positive_class"] if thr else label(pred)   # classe surveillée, sinon la classe prédite
    col = classes.index(target)
    return (lambda df: pipe.predict_proba(df)[:, col]), {"kind": "probability", "class": target}


def _hybrids(x: pd.DataFrame, b: pd.DataFrame, take: np.ndarray) -> pd.DataFrame:
    """Une ligne par masque : colonne j prise dans x si take[:, j], sinon dans le cas type."""
    data = {}
    for j, c in enumerate(x.columns):
        xv, bv = x[c].iloc[0], b[c].iloc[0]
        col = np.where(take[:, j], np.array([xv], dtype=object), np.array([bv], dtype=object))
        data[c] = pd.Series(col, dtype=x[c].dtype if x[c].dtype == b[c].dtype else object)
    return pd.DataFrame(data)


def shapley(f, x: pd.DataFrame, b: pd.DataFrame):
    d = x.shape[1]
    if d <= EXACT_MAX:
        masks = np.arange(2 ** d)
        take = ((masks[:, None] >> np.arange(d)) & 1).astype(bool)
        v = f(_hybrids(x, b, take))
        size = take.sum(axis=1)
        w = np.array([factorial(s) * factorial(d - s - 1) / factorial(d) for s in range(d)])
        phi = np.zeros(d)
        for j in range(d):
            without = ~take[:, j]
            s = masks[without]
            phi[j] = np.sum(w[size[without]] * (v[s | (1 << j)] - v[s]))
        return phi, float(v[0]), float(v[-1]), "exact", int(len(masks))
    rng = np.random.default_rng(0)
    perms = np.array([rng.permutation(d) for _ in range(N_PERMUTATIONS)])
    take = np.zeros((N_PERMUTATIONS, d + 1, d), dtype=bool)
    for p, order in enumerate(perms):
        for k in range(1, d + 1):
            take[p, k, order[:k]] = True
    v = f(_hybrids(x, b, take.reshape(-1, d))).reshape(N_PERMUTATIONS, d + 1)
    phi = np.zeros(d)
    for p, order in enumerate(perms):
        phi[order] += np.diff(v[p])
    return phi / N_PERMUTATIONS, float(v[0, 0]), float(v[0, -1]), "sampled", int(v.size)


def explain(pipe, card: dict, row: dict) -> dict:
    """`row` déjà validée (validation.validate_rows)."""
    base_row = baseline_row(card)
    x = trainer.rows_frame(card, [row])
    b = trainer.rows_frame(card, [base_row])
    pred = pipe.predict(x)[0]
    f, output = _output(pipe, card, pred)
    phi, base_value, value, method, n_eval = shapley(f, x, b)
    items = []
    for j, feat in enumerate(card["features"]):
        n = feat["name"]
        given = row.get(n)
        items.append({"name": n, "value": None if given in ("", None) else given, "baseline": base_row[n],
                      "contribution": float(phi[j])})
    items.sort(key=lambda i: -abs(i["contribution"]))
    pred_out = pred.item() if hasattr(pred, "item") else pred
    return {"prediction": pred_out, "output": output, "value": value, "baseline": {"value": base_value},
            "contributions": items, "method": method, "n_evaluations": n_eval}
