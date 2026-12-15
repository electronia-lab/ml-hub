"""Repérage des fuites de données : une colonne qui, à elle seule, donne presque la réponse.

Exemple typique : une « date de résiliation » pour prédire le churn. Elle n'est connue qu'après coup, donc
le modèle paraît excellent au test puis échoue en vrai. Le contrôle ne peut pas savoir si une colonne sera
connue au moment de prédire : il signale seulement les colonnes trop parfaites pour être honnêtes.

Méthode : pour chaque colonne, un petit arbre de décision n'utilisant QUE cette colonne est évalué par
validation croisée (3 découpes) sur la partie entraînement uniquement : le jeu de test n'est jamais regardé.
Les valeurs manquantes sont gardées comme une information (une colonne vide seulement pour une classe
est une fuite classique). Score : exactitude équilibrée (classification) ou R² (régression).
"""
import warnings

import numpy as np
import pandas as pd
from sklearn.compose import ColumnTransformer
from sklearn.model_selection import KFold, StratifiedKFold, cross_val_score
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import OneHotEncoder
from sklearn.tree import DecisionTreeClassifier, DecisionTreeRegressor

import dates

THRESHOLD = 0.95   # au-delà, la colonne seule « donne presque la réponse »
MAX_ROWS = 5000    # échantillon au-delà (le contrôle doit rester rapide)
MIN_ROWS = 30      # en dessous, le contrôle n'a pas de sens
CV = 3
MISSING = "__vide__"


def _single_column(s: pd.Series, kind: str):
    """(données à une colonne, pipeline) pour évaluer la colonne seule."""
    if kind == "date":
        t = dates.parse(s, dates.detect_dayfirst(s))
        v = t.map(lambda d: d.timestamp() if pd.notna(d) else np.nan).astype(float)
        return v.to_frame(), None
    if kind == "numeric":
        return s.replace([np.inf, -np.inf], np.nan).astype(float).to_frame(), None
    text = s.astype("string").fillna(MISSING).astype(str).to_frame()
    enc = ColumnTransformer([("c", OneHotEncoder(handle_unknown="ignore", min_frequency=3), [0])])
    return text, enc


def column_scores(X_tr: pd.DataFrame, y_tr: pd.Series, task: str, kinds: dict[str, str]) -> dict:
    """Score de chaque colonne seule. `kinds` : type de chaque colonne (numeric / categorical / date)."""
    metric = "balanced_accuracy" if task == "classification" else "r2"
    out = {"metric": metric, "threshold": THRESHOLD, "n_rows": int(len(y_tr)), "columns": []}
    if len(y_tr) < MIN_ROWS:
        out["skipped"] = f"Trop peu de lignes d'entraînement ({len(y_tr)}) pour ce contrôle."
        return out
    if len(y_tr) > MAX_ROWS:
        keep = y_tr.sample(MAX_ROWS, random_state=0).index
        X_tr, y_tr = X_tr.loc[keep], y_tr.loc[keep]
        out["n_rows"] = MAX_ROWS
    y = y_tr.astype(str) if task == "classification" else y_tr.astype(float)
    if task == "classification":
        k = min(CV, int(y.value_counts().min()))
        if k < 2:
            out["skipped"] = "Une classe a moins de 2 exemples : contrôle impossible."
            return out
        cv = StratifiedKFold(n_splits=k, shuffle=True, random_state=0)
    else:
        cv = KFold(n_splits=CV, shuffle=True, random_state=0)
    leaf = max(5, len(y) // 200)
    for c in X_tr.columns:
        data, enc = _single_column(X_tr[c], kinds.get(c, "categorical"))
        tree = (DecisionTreeClassifier(min_samples_leaf=leaf, class_weight="balanced", random_state=0)
                if task == "classification" else DecisionTreeRegressor(min_samples_leaf=leaf, random_state=0))
        model = Pipeline([("enc", enc), ("tree", tree)]) if enc is not None else tree
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            try:
                score = float(np.mean(cross_val_score(model, data, y, cv=cv, scoring=metric, error_score=np.nan)))
            except ValueError:
                score = float("nan")
        if np.isfinite(score):
            out["columns"].append({"name": c, "score": round(score, 4), "suspect": score >= THRESHOLD})
    out["columns"].sort(key=lambda d: -d["score"])
    return out


def suspects(report: dict) -> list[dict]:
    return [{"name": c["name"], "score": c["score"]} for c in report["columns"] if c["suspect"]]
