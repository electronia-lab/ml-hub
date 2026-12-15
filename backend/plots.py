"""Données des graphiques de performance d'une version, calculées sur le jeu de test à l'entraînement.

Rangées dans la fiche (`plots`), elles ne servent qu'à l'affichage : rien n'est choisi à partir d'elles (le jeu
de test ne sert jamais à choisir). Volume limité pour garder la fiche légère :
- classification avec probabilités : courbes ROC et précision / rappel, une par classe (un contre les autres ;
  en binaire, la seconde classe seulement), 60 points au plus chacune, 8 classes au plus ;
- régression : 300 couples (réel, prédit) tirés au hasard, et histogramme des résidus (réel - prédit).
Un modèle entraîné avant cette fonction n'a pas de `plots` : l'interface affiche ce qui reste calculable
(matrice de confusion, mesures par classe) et propose de réentraîner.
"""
import logging

import numpy as np
from sklearn.metrics import average_precision_score, precision_recall_curve, roc_auc_score, roc_curve

log = logging.getLogger("mlhub.plots")

MAX_POINTS = 60
MAX_CLASSES = 8      # autant que de couleurs de séries (jamais réutilisées)
MAX_SCATTER = 300
N_BINS = 20


def _r(v) -> float:
    return float(round(float(v), 4))


def _thin(xs, ys, n=MAX_POINTS):
    """Garde au plus n points d'une courbe, extrémités comprises (ordre conservé)."""
    xs, ys = np.asarray(xs, float), np.asarray(ys, float)
    if len(xs) > n:
        idx = np.unique(np.linspace(0, len(xs) - 1, n).round().astype(int))
        xs, ys = xs[idx], ys[idx]
    return [[_r(x), _r(y)] for x, y in zip(xs, ys)]


def classification(pipe, X_te, y_te) -> dict | None:
    if not hasattr(pipe, "predict_proba"):
        return None
    proba = pipe.predict_proba(X_te)
    classes = [str(c) for c in pipe.classes_]
    y = np.asarray([str(v) for v in y_te])
    targets = classes[1:] if len(classes) == 2 else classes[:MAX_CLASSES]
    roc, pr = [], []
    for c in targets:
        pos = (y == c).astype(int)
        if pos.min() == pos.max():        # classe absente (ou seule) dans le test : courbe indéfinie
            continue
        score = proba[:, classes.index(c)]
        fpr, tpr, _ = roc_curve(pos, score)
        prec, rec, _ = precision_recall_curve(pos, score)
        roc.append({"label": c, "auc": _r(roc_auc_score(pos, score)), "points": _thin(fpr, tpr)})
        # rappel décroissant dans la sortie de sklearn : remis dans l'ordre croissant
        pr.append({"label": c, "average_precision": _r(average_precision_score(pos, score)),
                   "base_rate": _r(pos.mean()), "points": _thin(rec[::-1], prec[::-1])})
    if not roc:
        return None
    return {"roc": roc, "pr": pr, "n_classes": len(classes),
            "truncated": len(classes) > MAX_CLASSES}


def regression(y_te, pred) -> dict:
    y, p = np.asarray(y_te, float), np.asarray(pred, float)
    ok = np.isfinite(y) & np.isfinite(p)
    y, p = y[ok], p[ok]
    idx = np.arange(len(y))
    if len(idx) > MAX_SCATTER:
        idx = np.sort(np.random.default_rng(42).choice(idx, MAX_SCATTER, replace=False))
    res = y - p
    counts, edges = np.histogram(res, bins=N_BINS)
    return {"scatter": [[_r(y[i]), _r(p[i])] for i in idx], "n_points": int(len(y)),
            "residuals": {"edges": [_r(e) for e in edges], "counts": [int(c) for c in counts],
                          "mean": _r(res.mean()) if len(res) else 0.0}}


def compute(pipe, X_te, y_te, pred, task: str) -> dict | None:
    """Données des graphiques, ou None si le calcul échoue (l'entraînement n'est pas perdu pour autant)."""
    try:
        return classification(pipe, X_te, y_te) if task == "classification" else regression(y_te, pred)
    except Exception:
        log.exception("Données des graphiques impossibles à calculer")
        return None
