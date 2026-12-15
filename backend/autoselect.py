"""Choix automatique de l'algorithme (algorithm = "auto").

Chaque algorithme candidat, avec ses réglages par défaut, est évalué par validation croisée sur la partie
entraînement seulement ; le meilleur score moyen l'emporte. Le jeu de test ne sert qu'à mesurer le modèle
retenu, comme pour un entraînement normal.
"""
import time

import numpy as np
from sklearn.model_selection import KFold, StratifiedKFold, TimeSeriesSplit, cross_val_score
from sklearn.utils.class_weight import compute_sample_weight

import registry

AUTO = "auto"
SVM_MAX_ROWS = 10_000   # au-delà, le SVM est trop lent : il est écarté de la liste par défaut


def candidates_for(task: str) -> list[str]:
    return [a for a, spec in registry.ALGORITHMS.items() if task in spec["tasks"]]


def validate(task: str, cfg: dict | None, balance: bool) -> dict:
    """Vérifie la demande avant le job. Renvoie {algorithms, cv, scoring}."""
    from trainer import SCORINGS
    cfg = dict(cfg or {})
    available = candidates_for(task)
    algos = list(dict.fromkeys(cfg.get("algorithms") or []))
    unknown = [a for a in algos if a not in available]
    if unknown:
        raise ValueError(f"Algorithme(s) indisponible(s) pour la tâche {task} : {', '.join(unknown)}.")
    if algos and len(algos) < 2:
        raise ValueError("Choisis au moins 2 algorithmes à comparer (ou laisse la liste vide pour tous les essayer).")
    if balance:
        if task != "classification":
            raise ValueError("La pondération des classes ne concerne que la classification.")
        refused = [registry.ALGORITHMS[a]["label"] for a in algos if registry.balance_mode(a, task) is None]
        if refused:
            raise ValueError(f"Pondération des classes impossible avec : {', '.join(refused)}. "
                             "Retire-les de la liste ou décoche la pondération.")
    cv = int(cfg.get("cv") or 5)
    if not 3 <= cv <= 10:
        raise ValueError("Le nombre de découpes de validation croisée doit être compris entre 3 et 10.")
    scoring = cfg.get("scoring")
    if scoring and scoring not in SCORINGS[task]:
        raise ValueError(f"Critère '{scoring}' invalide pour {task} : choisis parmi {sorted(SCORINGS[task])}.")
    return {"algorithms": algos, "cv": cv, "scoring": scoring}


def choose(X, X_tr, y_tr, task: str, cfg: dict, balance: bool, chronological: bool, check=lambda: None,
           text_cols=()):
    """Évalue chaque candidat. Renvoie (algorithme retenu, résumé pour la fiche)."""
    from trainer import adapt_calibration, build_pipeline
    explicit = bool(cfg["algorithms"])
    algos = cfg["algorithms"] or candidates_for(task)
    scoring = cfg["scoring"] or (("balanced_accuracy" if balance else "f1_weighted")
                                 if task == "classification" else "r2")
    cv = cfg["cv"]
    if task == "classification":
        cv = min(cv, int(y_tr.value_counts().min()))
        if cv < 2:
            raise ValueError("Une classe a moins de 2 exemples d'entraînement : comparaison impossible.")
        splitter = StratifiedKFold(n_splits=cv, shuffle=True, random_state=42)
    else:
        splitter = KFold(n_splits=cv, shuffle=True, random_state=42)
    if chronological:
        splitter = TimeSeriesSplit(n_splits=cv)
    sign = -1.0 if scoring.startswith("neg_") else 1.0

    results = []
    for algo in algos:
        check()   # annulation possible entre deux candidats (mode sans processus séparé)
        label = registry.ALGORITHMS[algo]["label"]
        if not explicit and balance and registry.balance_mode(algo, task) is None:
            results.append({"algorithm": algo, "label": label, "skipped": "ne gère pas la pondération des classes"})
            continue
        if not explicit and algo == "svm" and len(X_tr) > SVM_MAX_ROWS:
            results.append({"algorithm": algo, "label": label,
                            "skipped": f"trop lent au-delà de {SVM_MAX_ROWS:,} lignes".replace(",", " ")})
            continue
        pipe, _ = build_pipeline(X, algo, task, {}, balance and registry.balance_mode(algo, task) is not None,
                                 text_cols)
        if task == "classification":
            adapt_calibration(pipe, y_tr, outer_cv=cv)
        params = {}
        if balance and registry.balance_mode(algo, task) == "sample_weight":
            params["model__sample_weight"] = compute_sample_weight("balanced", y_tr)
        t0 = time.perf_counter()
        try:
            scores = cross_val_score(pipe, X_tr, y_tr, cv=splitter, scoring=scoring, n_jobs=-1,
                                     params=params or None, error_score="raise")
        except ValueError as e:
            results.append({"algorithm": algo, "label": label, "skipped": f"échec : {e}"})
            continue
        scores = sign * scores
        results.append({"algorithm": algo, "label": label, "mean": float(np.mean(scores)),
                        "std": float(np.std(scores)), "seconds": round(time.perf_counter() - t0, 2)})
    scored = [r for r in results if "mean" in r]
    if not scored:
        raise ValueError("Aucun algorithme n'a pu être évalué : " +
                         "; ".join(f"{r['label']} ({r['skipped']})" for r in results))
    lower_better = scoring.startswith("neg_")
    best = (min if lower_better else max)(scored, key=lambda r: r["mean"])
    ranked = sorted(scored, key=lambda r: r["mean"], reverse=not lower_better) + \
        [r for r in results if "mean" not in r]
    return best["algorithm"], {"scoring": scoring, "cv": cv, "chosen": best["algorithm"], "results": ranked}
