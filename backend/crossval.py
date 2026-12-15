"""Comparaison de modèles par validation croisée.

Chaque modèle comparé est réentraîné k fois avec SA configuration (algorithme, paramètres retenus,
pondération, colonnes) sur les MÊMES découpes d'un même dataset. Les modèles enregistrés ne sont
pas modifiés. Le score moyen sur k découpes est plus stable qu'un seul découpage train/test.
"""
import math

import numpy as np
import pandas as pd
from sklearn.model_selection import KFold, StratifiedKFold, TimeSeriesSplit, cross_validate
from sklearn.utils.class_weight import compute_sample_weight

import ensemble
import registry
import storage
import threshold
import trainer

MAX_MODELS = 10
SCORINGS = {
    "classification": {"accuracy": "accuracy", "balanced_accuracy": "balanced_accuracy",
                       "f1": "f1_weighted", "roc_auc": None},   # roc_auc : choisi selon le nombre de classes
    "regression": {"r2": "r2", "rmse": "neg_root_mean_squared_error", "mae": "neg_mean_absolute_error"},
}


def _model_key(k: str):
    name, _, version = k.partition("/")
    if not name or not version.isdigit():
        raise ValueError(f"Modèle « {k} » : format « nom/version » attendu.")
    return name, int(version)


def prepare(models: list[str], cv: int, dataset_id: str | None):
    """Toutes les vérifications, avant de lancer le job. Renvoie (df, cartes, k, mode, dataset).

    mode : « stratified », « kfold », ou « chronological » si les modèles ont été entraînés avec un
    découpage chronologique (alors chaque découpe apprend sur le passé et se teste sur la période suivante).
    """
    if not 1 <= len(models) <= MAX_MODELS:
        raise ValueError(f"Choisis entre 1 et {MAX_MODELS} modèles.")
    if len(set(models)) != len(models):
        raise ValueError("Un même modèle est choisi deux fois.")
    if not 3 <= int(cv) <= 10:
        raise ValueError("Le nombre de découpes doit être compris entre 3 et 10.")
    cards = [storage.load_card(*_model_key(m)) for m in models]

    if len({(c["task"], c["target"]) for c in cards}) > 1:
        raise ValueError("Ces modèles ne prédisent pas la même cible : on ne peut pas les comparer.")
    if not dataset_id:
        used = {c.get("dataset") for c in cards}
        if len(used) > 1 or None in used:
            raise ValueError("Ces modèles viennent de datasets différents : choisis le dataset sur lequel les comparer.")
        dataset_id = used.pop()
    try:
        df = storage.load_dataset(dataset_id)
    except FileNotFoundError:
        raise ValueError(f"Le dataset « {dataset_id} » n'existe plus : réimporte-le ou choisis-en un autre.")

    task, target = cards[0]["task"], cards[0]["target"]
    if target not in df.columns:
        raise ValueError(f"Le dataset « {dataset_id} » ne contient pas la cible « {target} ».")
    for c in cards:
        missing = [f["name"] for f in c["features"] if f["name"] not in df.columns]
        if missing:
            raise ValueError(f"{c['name']} v{c['version']} : colonnes absentes du dataset ({', '.join(missing)}).")
        if c["algorithm"] == ensemble.ENSEMBLE:
            ensemble.validate(task, c.get("params"), c.get("balance_classes", False))
        else:
            registry.build_estimator(c["algorithm"], task, c.get("params") or {}, c.get("balance_classes", False))

    df = df.dropna(subset=[target])
    splits = {((c.get("split") or {}).get("method", "random"), (c.get("split") or {}).get("time_column")) for c in cards}
    if any(m == "chronological" for m, _ in splits):
        if len(splits) > 1:
            raise ValueError("Ces modèles n'ont pas tous le même découpage (aléatoire ou chronologique sur la même "
                             "colonne) : compare-les séparément.")
        col = splits.pop()[1]
        if col not in df.columns:
            raise ValueError(f"Le dataset « {dataset_id} » ne contient pas la colonne de temps « {col} ».")
        order = trainer.time_values(df, col).dropna().sort_values(kind="stable").index
        df, k = df.loc[order], int(cv)
        if len(df) < 2 * k:
            raise ValueError(f"Trop peu de lignes datées ({len(df)}) pour {k} découpes.")
        return df, cards, k, "chronological", dataset_id
    k, stratified = int(cv), False
    if task == "classification":
        smallest = int(df[target].value_counts().min())
        if smallest < 2:
            raise ValueError("Une classe n'a qu'un seul exemple : validation croisée impossible.")
        k, stratified = min(k, smallest), True
    if len(df) < 2 * k:
        raise ValueError(f"Trop peu de lignes ({len(df)}) pour {k} découpes.")
    return df, cards, k, "stratified" if stratified else "kfold", dataset_id


def _clean(v):
    return None if v is None or (isinstance(v, float) and math.isnan(v)) else float(v)


def run(df: pd.DataFrame, cards: list[dict], k: int, mode: str, dataset_id: str, checkpoint=None) -> dict:
    task, target = cards[0]["task"], cards[0]["target"]
    y = df[target]
    splitter = {"stratified": StratifiedKFold(n_splits=k, shuffle=True, random_state=42),
                "kfold": KFold(n_splits=k, shuffle=True, random_state=42),
                "chronological": TimeSeriesSplit(n_splits=k)}[mode]
    names = dict(SCORINGS[task])
    if task == "classification":
        names["roc_auc"] = "roc_auc" if y.nunique() == 2 else "roc_auc_ovr_weighted"

    results = []
    for c in cards:
        if checkpoint:
            checkpoint()   # annulation possible entre deux modèles
        X = trainer.prepare_X(df[[f["name"] for f in c["features"]]])
        balance = bool(c.get("balance_classes"))
        pipe, _ = trainer.build_pipeline(X, c["algorithm"], task, c.get("params") or {}, balance,
                                         [f["name"] for f in c["features"] if f["type"] == "text"])
        if task == "classification":
            trainer.adapt_calibration(pipe, y, outer_cv=k + 1 if mode == "chronological" else k)
        if c.get("threshold"):     # même seuil que le modèle enregistré (pas réglé de nouveau)
            pipe = threshold.wrap_unfitted(pipe, y, c["threshold"])
        fit_params = {}
        if balance and registry.balance_mode(c["algorithm"], task) == "sample_weight":
            fit_params["model__sample_weight"] = compute_sample_weight("balanced", y)
        scores = cross_validate(pipe, X, y, cv=splitter, scoring=names, params=fit_params,
                                error_score=np.nan, n_jobs=-1)
        metrics = {}
        for key, scorer in names.items():
            vals = scores[f"test_{key}"] * (-1.0 if scorer.startswith("neg_") else 1.0)  # erreurs en positif
            ok = vals[~np.isnan(vals)]
            metrics[key] = {"mean": _clean(ok.mean()) if len(ok) else None,
                            "std": _clean(ok.std()) if len(ok) else None,
                            "folds": [_clean(v) for v in vals]}
        results.append({"name": c["name"], "version": c["version"], "algorithm": c["algorithm"],
                        "searched": bool(c.get("search")), "metrics": metrics,
                        "fit_seconds": float(np.mean(scores["fit_time"]))})
    return {"kind": "cv_compare", "task": task, "target": target, "dataset": dataset_id, "cv": k,
            "n_rows": int(len(df)), "stratified": mode == "stratified", "mode": mode, "results": results}
