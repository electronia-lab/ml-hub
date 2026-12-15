"""Import d'un modèle scikit-learn entraîné ailleurs (.joblib ou .pkl) comme nouvelle version.

Le fichier doit contenir un objet capable de prédire à partir des colonnes brutes d'un dataset (idéalement un
Pipeline complet, prétraitement compris). ML Hub n'a pas sa fiche : on la construit à partir d'un dataset
d'évaluation choisi à l'import (avec la colonne à prédire) :
- colonnes attendues : `feature_names_in_` du modèle s'il les connaît, sinon celles indiquées, sinon toutes les
  colonnes du dataset sauf la cible ; leurs types, plages et valeurs (validation des prédictions, dérive,
  explications) viennent du dataset ;
- métriques, importance des variables et graphiques : calculés sur les lignes du dataset, préparées comme
  pour une prédiction. Le modèle a pu voir ces lignes à son entraînement : les scores peuvent être trop
  optimistes, la fiche le signale.

Charger un fichier pickle exécute du code : l'import est réservé aux administrateurs et exige la même
confirmation de confiance que l'import d'un zip. Un modèle importé ainsi ne peut pas être réentraîné par
ML Hub (ses réglages d'entraînement sont inconnus).
"""
import io
import json

import joblib
import numpy as np
import pandas as pd
from sklearn.metrics import (accuracy_score, balanced_accuracy_score, confusion_matrix, f1_score,
                             mean_absolute_error, mean_squared_error, precision_recall_fscore_support,
                             precision_score, r2_score, recall_score)

import drift
import plots
import storage
import trainer
from transfer import PICKLE_WARNING

EXTERNAL = "external"
MAX_BYTES = 500 * 1024 * 1024
EXTENSIONS = (".joblib", ".pkl", ".pickle")
MAX_EVAL_ROWS = 50_000


def _load(content: bytes, filename: str):
    if not (filename or "").lower().endswith(EXTENSIONS):
        raise ValueError("Fichier .joblib ou .pkl attendu (pour un zip exporté par ML Hub, utilise l'import "
                         "de modèle ML Hub).")
    if not content:
        raise ValueError("Le fichier est vide.")
    if len(content) > MAX_BYTES:
        raise ValueError("Fichier trop volumineux (500 Mo au plus).")
    try:
        model = joblib.load(io.BytesIO(content))   # lit aussi les fichiers pickle ordinaires
    except Exception as e:
        raise ValueError(f"Fichier illisible ({type(e).__name__}) : il a peut-être été créé avec une autre "
                         "version de scikit-learn ou de Python, ou ce n'est pas un modèle.")
    if not hasattr(model, "predict"):
        raise ValueError(f"Le fichier contient un objet {type(model).__name__}, qui ne sait pas prédire "
                         "(méthode predict absente).")
    return model


def _features(model, df: pd.DataFrame, target: str, columns):
    known = getattr(model, "feature_names_in_", None)
    if known is not None:
        cols = [str(c) for c in known]
    elif columns:
        cols = list(dict.fromkeys(columns))
    else:
        cols = [c for c in df.columns if c != target]
    if target in cols:
        raise ValueError(f"La colonne à prédire « {target} » figure parmi les colonnes du modèle.")
    missing = [c for c in cols if c not in df.columns]
    if missing:
        raise ValueError("Colonnes attendues par le modèle absentes du dataset : " + ", ".join(missing) + ".")
    if not cols:
        raise ValueError("Aucune colonne explicative.")
    return cols


def _metrics(task, y, pred, model, X):
    if task == "classification":
        labels = sorted(pd.unique(pd.concat([pd.Series(y), pd.Series(pred)])).tolist(), key=str)
        prec, rec, f1s, sup = precision_recall_fscore_support(y, pred, labels=labels, average=None, zero_division=0)
        m = {"accuracy": float(accuracy_score(y, pred)),
             "balanced_accuracy": float(balanced_accuracy_score(y, pred)),
             "precision": float(precision_score(y, pred, average="weighted", zero_division=0)),
             "recall": float(recall_score(y, pred, average="weighted", zero_division=0)),
             "f1": float(f1_score(y, pred, average="weighted", zero_division=0)),
             "confusion_matrix": {"labels": [str(l) for l in labels],
                                  "values": confusion_matrix(y, pred, labels=labels).tolist()},
             "per_class": [{"label": str(l), "precision": float(p), "recall": float(r), "f1": float(f),
                            "support": int(n)} for l, p, r, f, n in zip(labels, prec, rec, f1s, sup)],
             "majority_baseline": float(pd.Series(y).value_counts(normalize=True).iloc[0])}
        auc = trainer._auc(model, X, y)
        if auc is not None:
            m["roc_auc"] = auc
        return m
    return {"r2": float(r2_score(y, pred)), "rmse": float(np.sqrt(mean_squared_error(y, pred))),
            "mae": float(mean_absolute_error(y, pred))}


def import_model(content: bytes, filename: str, trusted: bool, name: str, dataset_id: str, target: str,
                 task: str | None = None, columns: list[str] | None = None, user: str | None = None) -> dict:
    if not trusted:
        raise ValueError(PICKLE_WARNING + " Coche la confirmation pour importer.")
    if not (name or "").strip():
        raise ValueError("Donne un nom au modèle.")
    df = storage.load_dataset(dataset_id)                       # FileNotFoundError → 404
    if target not in df.columns:
        raise ValueError(f"Colonne à prédire « {target} » absente du dataset.")
    df = df.dropna(subset=[target])
    if len(df) < 10:
        raise ValueError("Il faut au moins 10 lignes avec une valeur à prédire pour évaluer le modèle.")
    if len(df) > MAX_EVAL_ROWS:
        df = df.sample(MAX_EVAL_ROWS, random_state=0)
    task = task or trainer.detect_task(df[target])
    if task not in ("classification", "regression"):
        raise ValueError("Type de problème : classification ou regression.")
    model = _load(content, filename)                          # source confirmée de confiance
    cols = _features(model, df, target, columns)
    X = trainer.prepare_X(df[cols])
    feats = trainer.describe_features(X)
    card = {"algorithm": EXTERNAL, "task": task, "target": target, "features": feats}
    # Préparées exactement comme lors d'une prédiction : si le modèle les refuse, mieux vaut le savoir ici.
    Xp = trainer.rows_frame(card, json.loads(df[cols].to_json(orient="records", date_format="iso")))
    Xp.index = df.index
    y = df[target]
    try:
        pred = model.predict(Xp)
    except Exception as e:
        raise ValueError(f"Le modèle n'arrive pas à prédire sur ce dataset ({type(e).__name__} : {e}). Il attend "
                         "peut-être des données déjà transformées : importe plutôt un Pipeline complet.")
    if task == "classification":
        y = y.astype(str) if isinstance(pred[0], str) else y
    elif not np.issubdtype(np.asarray(pred).dtype, np.number):
        raise ValueError("Le modèle renvoie des catégories : choisis « classification ».")
    card.update({
        "params": {}, "balance_classes": False, "search": None, "metrics": _metrics(task, y, pred, model, Xp),
        "ignored_columns": [{"name": c, "reason": "non utilisée par le modèle"}
                            for c in df.columns if c not in cols and c != target],
        "feature_importance": trainer.feature_importance(model, Xp, y, task),
        "train_seconds": None, "n_train": 0, "n_test": int(len(Xp)), "test_size": None, "split": None,
        "leakage": None, "threshold": None, "distribution": drift.reference(X, feats), "auto_selection": None,
        "plots": plots.compute(model, Xp, y, pred, task), "ensemble": None, "dataset": dataset_id,
        "external": {"file": filename, "class": f"{type(model).__module__}.{type(model).__name__}",
                     "evaluated_on": dataset_id, "rows": int(len(Xp))},
    })
    if user:
        card["created_by"] = user
    saved = storage.save_model(name.strip(), model, card)
    return {"name": saved["name"], "version": saved["version"], "algorithm": EXTERNAL}
