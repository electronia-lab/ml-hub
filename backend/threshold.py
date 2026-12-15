"""Seuil de décision d'une classification à deux classes.

Par défaut, un classifieur répond « classe positive » quand sa probabilité dépasse 50 %. Selon l'usage, on
préfère rater moins de cas (seuil plus bas, plus de fausses alertes) ou faire moins de fausses alertes (seuil
plus haut). Le seuil est choisi sur des prédictions « hors découpe » du **jeu d'entraînement** (validation
croisée) : le jeu de test n'y participe jamais, son score reste une estimation honnête.

Le modèle enregistré devient FixedThresholdClassifier(FrozenEstimator(pipeline)) : le pipeline n'est pas
réentraîné, seul le seuil change, et le modèle exporté garde ce seuil hors de ML Hub.
"""
import numpy as np
import pandas as pd
from sklearn.base import clone
from sklearn.frozen import FrozenEstimator
from sklearn.model_selection import FixedThresholdClassifier, StratifiedKFold, TimeSeriesSplit

METHODS = ("manual", "f1", "recall", "cost")
GRID = np.round(np.linspace(0.01, 0.99, 99), 2)
CURVE_STEP = 5          # un point de courbe tous les 5 centièmes
MIN_PER_CLASS = 4       # exemples minimum par classe pour régler un seuil
CV = 5


def label(v) -> str:
    """Nom lisible d'une classe : 1.0 (cible 0/1 lue avec des trous, donc en nombres décimaux) devient « 1 »."""
    if isinstance(v, (float, np.floating)) and float(v).is_integer():
        return str(int(v))
    return str(v)


def _str(y: pd.Series) -> pd.Series:
    return y.dropna().map(label)


def classes_of(y: pd.Series) -> list[dict]:
    """Classes de la cible avec leurs effectifs, la plus rare en dernier."""
    counts = _str(y).value_counts()
    return [{"value": k, "count": int(v)} for k, v in counts.items()]


def default_positive(y: pd.Series) -> str:
    """La classe la plus rare : en général celle qu'on veut repérer (départ, fraude, panne…)."""
    counts = _str(y).value_counts()
    rare = counts[counts == counts.min()].index
    return sorted(rare)[-1]


def validate(y: pd.Series, cfg: dict | None, has_proba: bool) -> dict | None:
    """Vérifie la demande avant le job et la complète (classe positive). None : seuil standard (50 %)."""
    if not cfg or cfg.get("method") in (None, "", "default"):
        return None
    cfg = dict(cfg)
    if cfg["method"] not in METHODS:
        raise ValueError("Le réglage du seuil doit être 'manual', 'f1', 'recall' ou 'cost'.")
    counts = _str(y).value_counts()
    if len(counts) != 2:
        raise ValueError(f"Le seuil de décision ne s'applique qu'à une cible à deux classes (ici {len(counts)}).")
    if not has_proba:
        raise ValueError("Cet algorithme ne donne pas de probabilités : son seuil ne peut pas être réglé.")
    pos = cfg.get("positive_class")
    if pos in (None, ""):
        cfg["positive_class"] = default_positive(y)
    elif str(pos) not in counts.index:
        raise ValueError(f"Classe surveillée inconnue : « {pos} » (choix : {', '.join(sorted(counts.index))}).")
    else:
        cfg["positive_class"] = str(pos)
    if counts.min() < MIN_PER_CLASS:
        rare = counts.idxmin()
        raise ValueError(f"La classe « {rare} » n'a que {counts.min()} exemple(s) : il en faut au moins "
                         f"{MIN_PER_CLASS} pour régler le seuil.")
    def number(key, lo, hi, label):
        v = cfg.get(key)
        try:
            v = float(v)
        except (TypeError, ValueError):
            raise ValueError(f"{label} : nombre attendu.")
        if not (lo < v <= hi) or not np.isfinite(v):
            raise ValueError(f"{label} doit être compris entre {lo} (exclu) et {hi}.")
        cfg[key] = v
    if cfg["method"] == "manual":
        number("value", 0, 0.99, "Le seuil")
        if cfg["value"] < 0.01:
            raise ValueError("Le seuil doit être d'au moins 0,01.")
    elif cfg["method"] == "recall":
        number("min_recall", 0, 1, "Le rappel minimum")
    elif cfg["method"] == "cost":
        number("fn_cost", 0, 1000, "Le coût d'un cas raté")
    return {k: cfg[k] for k in ("method", "positive_class", "value", "min_recall", "fn_cost") if k in cfg}


def _label(classes, positive: str):
    return next(c for c in classes if label(c) == positive)


def out_of_fold(pipe, X_tr, y_tr, fit_kw, positive: str, chronological: bool, adapt):
    """Probabilité de la classe positive pour chaque ligne d'entraînement, prédite par un modèle qui ne l'a
    pas vue. NaN pour les lignes jamais prédites (premier bloc d'un découpage chronologique)."""
    k = min(CV, int(y_tr.value_counts().min()))
    if k < 2:
        raise ValueError("Une classe a moins de 2 exemples d'entraînement : seuil impossible à régler.")
    splitter = TimeSeriesSplit(n_splits=k) if chronological else StratifiedKFold(k, shuffle=True, random_state=42)
    oof = np.full(len(y_tr), np.nan)
    for a, b in splitter.split(X_tr, y_tr):
        if y_tr.iloc[a].nunique() < 2:
            continue                     # bloc chronologique sans les deux classes
        m = adapt(clone(pipe), y_tr.iloc[a])
        kw = {key: np.asarray(v)[a] for key, v in fit_kw.items()}
        m.fit(X_tr.iloc[a], y_tr.iloc[a], **kw)
        col = [label(c) for c in m.classes_].index(positive)
        oof[b] = m.predict_proba(X_tr.iloc[b])[:, col]
    return oof, k


def _rates(is_pos: np.ndarray, p: np.ndarray, t: float):
    pred = p >= t
    tp = int(np.sum(pred & is_pos)); fp = int(np.sum(pred & ~is_pos)); fn = int(np.sum(~pred & is_pos))
    precision = tp / (tp + fp) if tp + fp else None
    recall = tp / (tp + fn) if tp + fn else None
    f1 = 2 * tp / (2 * tp + fp + fn) if tp else 0.0
    return {"precision": precision, "recall": recall, "f1": f1, "fp": fp, "fn": fn}


def choose(oof: np.ndarray, y_tr: pd.Series, cfg: dict, n_folds: int) -> dict:
    """Choisit le seuil selon l'objectif, sur les prédictions hors découpe. Renvoie les infos de la fiche."""
    mask = ~np.isnan(oof)
    p = oof[mask]
    is_pos = (y_tr.map(label).to_numpy()[mask] == cfg["positive_class"])
    rates = {float(t): _rates(is_pos, p, t) for t in GRID}
    closest = lambda ts: min(ts, key=lambda t: (abs(t - 0.5), t))   # à égalité, le plus proche de 50 %
    warning = None
    method = cfg["method"]
    if method == "manual":
        t = float(cfg["value"])
    elif method == "f1":
        best = max(r["f1"] for r in rates.values())
        t = closest([t for t, r in rates.items() if r["f1"] == best])
    elif method == "recall":
        ok = [t for t, r in rates.items() if (r["recall"] or 0) >= cfg["min_recall"]]
        if ok:
            t = max(ok)                  # le seuil le plus haut qui tient le rappel : le moins de fausses alertes
        else:
            t = float(GRID[0])
            warning = (f"Aucun seuil n'atteint un rappel de {round(cfg['min_recall'] * 100)} % sur l'entraînement : "
                       "le plus bas possible (0,01) a été retenu.")
    else:
        c = cfg["fn_cost"]
        costs = {t: r["fp"] + c * r["fn"] for t, r in rates.items()}
        best = min(costs.values())
        t = closest([t for t, v in costs.items() if v == best])
    at = _rates(is_pos, p, t)
    std = _rates(is_pos, p, 0.5)
    keep = lambda r: {"precision": r["precision"], "recall": r["recall"]}
    curve = [{"threshold": float(g), **keep(rates[float(g)])} for g in GRID[CURVE_STEP - 1::CURVE_STEP]]
    info = {**cfg, "value": round(float(t), 2),
            "cv": {**keep(at), "n_rows": int(mask.sum()), "n_folds": n_folds},
            "cv_at_default": keep(std), "curve": curve}
    if warning:
        info["warning"] = warning
    return info


def wrap(pipe, X_tr, y_tr, info: dict):
    """Applique le seuil au pipeline déjà entraîné, sans le réentraîner."""
    model = FixedThresholdClassifier(FrozenEstimator(pipe), threshold=info["value"],
                                     pos_label=_label(pipe.classes_, info["positive_class"]),
                                     response_method="predict_proba")
    return model.fit(X_tr, y_tr)


def wrap_unfitted(pipe, y: pd.Series, info: dict):
    """Pour la validation croisée de Comparer : même seuil, pipeline réentraîné à chaque découpe."""
    return FixedThresholdClassifier(pipe, threshold=info["value"],
                                    pos_label=_label(y.dropna().unique(), info["positive_class"]),
                                    response_method="predict_proba")


def inner_pipeline(model):
    """Le pipeline sous l'éventuel seuil (pour les fonctions qui en lisent les étapes)."""
    est = getattr(model, "estimator", None)
    if isinstance(model, FixedThresholdClassifier):
        return est.estimator if isinstance(est, FrozenEstimator) else est
    return model
