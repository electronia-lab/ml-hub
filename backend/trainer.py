import logging
import os
import re
import time

import numpy as np
import pandas as pd
from sklearn.calibration import CalibratedClassifierCV
from sklearn.compose import ColumnTransformer
from sklearn.impute import SimpleImputer
from sklearn.metrics import (
    accuracy_score, balanced_accuracy_score, confusion_matrix, f1_score, mean_absolute_error,
    mean_squared_error, precision_recall_fscore_support, precision_score, r2_score, recall_score, roc_auc_score,
)
from sklearn.inspection import permutation_importance
from sklearn.model_selection import KFold, RandomizedSearchCV, StratifiedKFold, TimeSeriesSplit, train_test_split
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import OneHotEncoder, StandardScaler
from sklearn.utils.class_weight import compute_sample_weight

import dates
import autoselect
import drift
import leakage
import plots
import ensemble
import registry
import textcols
import threshold as thresholds
from registry import build_estimator
from validation import is_empty, parse_number

log = logging.getLogger("mlhub.trainer")
MAX_CLASSES = 50
IMPORTANCE_MAX_ROWS = 2000   # au-delà, l'importance est calculée sur un échantillon du jeu de test
IMPORTANCE_REPEATS = 5
MIN_ROWS = 10


def detect_task(y: pd.Series) -> str:
    if not pd.api.types.is_numeric_dtype(y) or pd.api.types.is_bool_dtype(y):
        return "classification"
    n = y.nunique()
    if pd.api.types.is_float_dtype(y) and n > 10:
        return "regression"
    return "regression" if n > 20 else "classification"


def column_kind(s: pd.Series) -> str:
    return "numeric" if pd.api.types.is_numeric_dtype(s) and not pd.api.types.is_bool_dtype(s) else "categorical"


def validate_training(df: pd.DataFrame, target: str, task: str, test_size: float):
    """Vérifications rapides, faites avant de lancer le job pour répondre tout de suite."""
    if task not in ("classification", "regression"):
        raise ValueError("Le type de problème doit être 'classification' ou 'regression'.")
    if target not in df.columns:
        raise ValueError(f"Colonne cible '{target}' absente du dataset.")
    y = df[target].dropna()
    if len(y) < MIN_ROWS:
        raise ValueError(f"Seulement {len(y)} lignes avec une cible renseignée : il en faut au moins {MIN_ROWS}.")
    if len(df.columns) < 2:
        raise ValueError("Le dataset doit contenir au moins une colonne explicative en plus de la cible.")
    if task == "regression":
        if column_kind(y) != "numeric":
            raise ValueError(f"La cible '{target}' n'est pas numérique : choisis « Classification ».")
    else:
        n = y.nunique()
        if n < 2:
            raise ValueError(f"La cible '{target}' ne contient qu'une seule valeur : rien à apprendre.")
        if n > MAX_CLASSES and column_kind(y) != "numeric":
            raise ValueError(f"La cible '{target}' a {n} valeurs distinctes et n'est pas numérique : "
                             "elle ressemble à un identifiant ou à du texte libre, choisis une autre colonne.")
        if n > MAX_CLASSES:
            raise ValueError(f"La cible '{target}' a {n} valeurs distinctes : "
                             f"c'est trop pour une classification, essaie « Régression ».")
        if int(y.value_counts().iloc[-1]) < 2 and n > len(y) / 2:
            raise ValueError("Trop de classes avec un seul exemple : la cible ressemble à un identifiant.")
    if int(len(y) * test_size) < 1:
        raise ValueError("Le jeu de test serait vide : augmente la part de test ou ajoute des données.")


def time_values(df: pd.DataFrame, col: str) -> pd.Series:
    """Valeurs de temps servant à ordonner les lignes (dates ou nombres) ; vide si absente ou illisible."""
    s = df[col]
    if feature_kind(s) == "date":
        return pd.Series(dates.parse(s.to_numpy(), dates.detect_dayfirst(s)).to_numpy(), index=df.index)
    return pd.to_numeric(s, errors="coerce")


def chrono_order(t: pd.Series, test_size: float):
    """Index des lignes datées, du plus ancien au plus récent, et taille du jeu de test (les plus récentes)."""
    t = t.dropna().sort_values(kind="stable")
    n_test = max(int(round(len(t) * test_size)), 1)
    if n_test < len(t):
        # Une même date ne doit pas être des deux côtés : les lignes à égalité avec la première date
        # de test passent toutes en test.
        n_test = int((t >= t.iloc[len(t) - n_test]).sum())
    return t.index, n_test


def validate_split(df: pd.DataFrame, target: str, task: str, test_size: float, split: dict | None):
    """Découpage chronologique : vérifie la colonne de temps et que chaque partie reste exploitable."""
    if not split or split.get("method", "random") == "random":
        return
    if split.get("method") != "chronological":
        raise ValueError("Le découpage doit être 'random' ou 'chronological'.")
    col = split.get("time_column")
    if not col or col not in df.columns:
        raise ValueError("Découpage chronologique : choisis une colonne de temps présente dans le dataset.")
    if col == target:
        raise ValueError("La colonne de temps ne peut pas être la cible.")
    if feature_kind(df[col]) not in ("date", "numeric"):
        raise ValueError(f"La colonne « {col} » ne contient ni des dates ni des nombres : impossible d'ordonner les lignes.")
    data = df.dropna(subset=[target])
    order, n_test = chrono_order(time_values(data, col), test_size)
    if len(order) < MIN_ROWS:
        raise ValueError(f"Seulement {len(order)} lignes ont une valeur dans « {col} » : il en faut au moins {MIN_ROWS}.")
    if len(order) - n_test < 2:
        raise ValueError("La partie entraînement serait vide : diminue la part de test.")
    if task == "classification" and data.loc[order[:-n_test], target].nunique() < 2:
        raise ValueError("Avec un découpage chronologique, la période d'entraînement ne contient qu'une seule "
                         "classe : diminue la part de test ou utilise le découpage aléatoire.")


def _period(t: pd.Series):
    lo, hi = t.min(), t.max()
    if isinstance(lo, pd.Timestamp):
        return [lo.date().isoformat(), hi.date().isoformat()]
    return [float(lo), float(hi)]


def check_exclusions(df: pd.DataFrame, target: str, exclude: list[str]):
    if target in exclude:
        raise ValueError("La colonne cible ne peut pas être exclue.")
    unknown = [c for c in exclude if c not in df.columns]
    if unknown:
        raise ValueError(f"Colonnes à exclure introuvables : {', '.join(unknown)}.")
    if not [c for c in df.columns if c != target and c not in exclude]:
        raise ValueError("Toutes les colonnes explicatives sont exclues : il n'en reste aucune pour prédire.")


def _as_text(s: pd.Series) -> pd.Series:
    """Texte homogène (les booléens deviennent 'True'/'False', comme dans le formulaire de prédiction)."""
    return s.where(s.isna(), s.astype(str)).astype(object)


def feature_kind(s: pd.Series) -> str:
    """numeric, categorical ou date (texte dont toutes les valeurs ressemblent à des dates)."""
    kind = column_kind(s)
    return "date" if kind == "categorical" and dates.looks_like_date(s) else kind


TEXT_REASON = "texte libre (coche-la pour l'utiliser en mots-clés)"


def select_features(X: pd.DataFrame, text_cols=()):
    """Retire les colonnes inutiles ou dangereuses. Renvoie (X, colonnes ignorées avec raison).
    `text_cols` : colonnes de texte libre que l'utilisateur a choisi d'utiliser (jamais écartées pour unicité)."""
    ignored = []
    for c in list(X.columns):
        n = X[c].nunique(dropna=True)
        if n == 0:
            ignored.append({"name": c, "reason": "colonne vide"})
        elif n == 1:
            ignored.append({"name": c, "reason": "valeur constante"})
        elif c in text_cols:
            continue
        elif feature_kind(X[c]) == "categorical" and n > 20 and n / max(len(X), 1) > 0.9:
            reason = TEXT_REASON if textcols.looks_like_text(X[c]) else \
                "identifiant (presque toutes les valeurs sont uniques)"
            ignored.append({"name": c, "reason": reason})
    return X.drop(columns=[i["name"] for i in ignored]), ignored


def describe_features(X: pd.DataFrame, text_cols=()):
    feats = []
    for c in X.columns:
        kind = "text" if c in text_cols else feature_kind(X[c])
        if kind == "text":
            ex = X[c].dropna()
            feats.append({"name": c, "type": "text", "example": str(ex.iloc[0])[:200] if len(ex) else ""})
        elif kind == "numeric":
            feats.append({"name": c, "type": "numeric", "min": float(X[c].min()),
                          "max": float(X[c].max()), "median": float(X[c].median())})
        elif kind == "date":
            dayfirst = dates.detect_dayfirst(X[c])
            d = dates.parse(X[c].to_numpy(), dayfirst).dropna()
            feats.append({"name": c, "type": "date", "dayfirst": dayfirst,
                          "min": d.min().date().isoformat(), "max": d.max().date().isoformat(),
                          "example": str(X[c].dropna().iloc[0]), "parts": list(dates.PARTS)})
        else:
            counts = X[c].dropna().astype(str).value_counts()
            feats.append({"name": c, "type": "categorical", "values": counts.index.tolist()[:50],
                          "values_complete": len(counts) <= 50})
    return feats


SCORINGS = {
    "classification": {"f1_weighted", "accuracy", "balanced_accuracy"},
    "regression": {"r2", "neg_root_mean_squared_error", "neg_mean_absolute_error"},
}


SEARCH_METHODS = ("random", "optuna")
# Nombre d'essais permis : recherche aléatoire (grille de valeurs), Optuna (essais guidés par les précédents).
N_ITER_BOUNDS = {"random": (5, 50), "optuna": (10, 200)}


def validate_search(algorithm: str, task: str, search: dict):
    method = search.get("method") or "random"
    if method not in SEARCH_METHODS:
        raise ValueError(f"Méthode de recherche '{method}' inconnue : choisis parmi {list(SEARCH_METHODS)}.")
    spaces = registry.OPTUNA_SPACES if method == "optuna" else registry.SEARCH_SPACES
    if algorithm not in spaces:
        raise ValueError(f"Pas de recherche automatique disponible pour « {algorithm} ».")
    lo, hi = N_ITER_BOUNDS[method]
    if not lo <= int(search["n_iter"]) <= hi:
        raise ValueError(f"Le nombre d'essais doit être compris entre {lo} et {hi}.")
    if not 3 <= int(search["cv"]) <= 10:
        raise ValueError("Le nombre de découpes de validation croisée doit être compris entre 3 et 10.")
    scoring = search.get("scoring")
    if scoring and scoring not in SCORINGS[task]:
        raise ValueError(f"Critère '{scoring}' invalide pour {task} : choisis parmi {sorted(SCORINGS[task])}.")


def _plain(v):
    return v.item() if isinstance(v, np.generic) else v


def adapt_calibration(pipe, y_fit: pd.Series, outer_cv: int | None = None):
    """SVM calibré : autant de découpes de calibrage que la plus petite classe le permet (5 au plus).

    outer_cv : nombre de découpes d'une validation croisée englobante (recherche), dont chaque
    entraînement ne voit qu'une partie des exemples. Avec moins de 2 exemples par classe, le SVM
    est utilisé sans probabilités (pas d'AUC ni de probabilités à la prédiction).
    """
    members = ensemble.members_of(pipe)
    if members is not None:   # ensemble : chaque membre, puis vote majoritaire si l'un perd ses probabilités
        for m in members:
            adapt_calibration(m, y_fit, outer_cv)
        return ensemble.fix_voting(pipe)
    model = pipe.named_steps["model"]
    if not isinstance(model, CalibratedClassifierCV):
        return pipe
    m = int(y_fit.value_counts().min())
    if outer_cv:
        m = m * (outer_cv - 1) // outer_cv
    if m >= 2:
        pipe.set_params(model__cv=StratifiedKFold(n_splits=min(5, m), shuffle=True, random_state=42))
    else:
        pipe.set_params(model=model.estimator)
    return pipe


def _search_cv(pipe, task, search, y_tr, chronological):
    """Découpes de validation croisée d'une recherche (sur l'entraînement seulement) : (splitter, cv)."""
    cv = int(search["cv"])
    if task == "classification":
        cv = min(cv, int(y_tr.value_counts().min()))
        if cv < 2:
            raise ValueError("Une classe a moins de 2 exemples d'entraînement : validation croisée impossible.")
        splitter = StratifiedKFold(n_splits=cv, shuffle=True, random_state=42)
        adapt_calibration(pipe, y_tr, outer_cv=cv)
    else:
        splitter = KFold(n_splits=cv, shuffle=True, random_state=42)
    if chronological:  # chaque essai apprend sur le passé et se valide sur la période suivante
        splitter = TimeSeriesSplit(n_splits=cv)
    return splitter, cv


def _search_scoring(search, task, balance):
    return search.get("scoring") or (
        ("balanced_accuracy" if balance else "f1_weighted") if task == "classification" else "r2")


def _run_search(pipe, algorithm, task, search, balance, X_tr, y_tr, fit_kw, chronological=False,
                base_params=None, progress=None, check=None):
    if (search.get("method") or "random") == "optuna":
        return _run_optuna(pipe, algorithm, task, search, balance, X_tr, y_tr, fit_kw, chronological,
                           base_params or {}, progress, check)
    space = registry.model_search_space(algorithm)
    splitter, cv = _search_cv(pipe, task, search, y_tr, chronological)
    prefix = registry.model_param_prefix(pipe.named_steps["model"])
    scoring = _search_scoring(search, task, balance)
    size = int(np.prod([len(v) for v in space.values()]))
    n_iter = min(int(search["n_iter"]), size)
    rs = RandomizedSearchCV(pipe, {f"{prefix}{k}": v for k, v in space.items()}, n_iter=n_iter,
                            cv=splitter, scoring=scoring, random_state=42, n_jobs=-1)
    rs.fit(X_tr, y_tr, **fit_kw)

    sign = -1.0 if scoring.startswith("neg_") else 1.0   # erreurs affichées en positif
    res = rs.cv_results_
    top = [{"params": registry.from_model_params(
                algorithm, {k.removeprefix(prefix): _plain(v) for k, v in res["params"][i].items()}),
            "mean": float(sign * res["mean_test_score"][i]), "std": float(res["std_test_score"][i])}
           for i in np.argsort(res["rank_test_score"], kind="stable")[:5]]
    info = {"method": "random", "n_iter": n_iter, "cv": cv, "scoring": scoring, "n_fits": n_iter * cv,
            "best_params": top[0]["params"], "cv_mean": top[0]["mean"], "cv_std": top[0]["std"], "top": top}
    return rs.best_estimator_, info


def _suggest(trial, name: str, dist: dict):
    """Valeur proposée par Optuna pour un paramètre décrit dans registry.OPTUNA_SPACES."""
    if dist["type"] == "choice":
        return trial.suggest_categorical(name, dist["options"])
    if dist.get("nullable") and not trial.suggest_categorical(f"{name}:limite", [True, False]):
        return None   # « aucune limite »
    if dist["type"] == "int":
        return trial.suggest_int(name, dist["low"], dist["high"], log=dist["log"])
    return trial.suggest_float(name, dist["low"], dist["high"], log=dist["log"])


_optuna_storages = {}   # adresse -> stockage Optuna (un seul moteur SQLAlchemy par processus)


def optuna_storage_url() -> str | None:
    """Où garder les études Optuna pour optuna-dashboard (MLHUB_OPTUNA_STORE=1), sinon None (en mémoire).

    PostgreSQL : la base de ML Hub (DATABASE_URL), dans des tables propres à Optuna. SQLite : un fichier à
    part, optuna.db dans le dossier de stockage, pour ne pas disputer mlhub.db au serveur."""
    if os.environ.get("MLHUB_OPTUNA_STORE", "0").strip() != "1":
        return None
    env = os.environ.get("DATABASE_URL", "").strip()
    if env:
        return env
    import storage
    return "sqlite:///" + str((storage.ROOT / "optuna.db").resolve()).replace("\\", "/")


def _optuna_storage():
    url = optuna_storage_url()
    if url is None:
        return None
    if url not in _optuna_storages:
        import optuna
        try:
            _optuna_storages[url] = optuna.storages.RDBStorage(url)
        except Exception as e:   # tableau de bord indisponible : la recherche se fait quand même, en mémoire
            log.warning("Études Optuna gardées en mémoire, stockage injoignable : %s", e)
            return None
    return _optuna_storages[url]


def init_optuna_storage() -> None:
    """Au démarrage du serveur (MLHUB_OPTUNA_STORE=1) : crée les tables d'Optuna, pour qu'optuna-dashboard,
    qui ne les crée pas lui-même, puisse se connecter avant la première recherche."""
    if optuna_storage_url() is not None and _optuna_storage() is not None:
        log.info("Études Optuna gardées en base pour optuna-dashboard.")


def _run_optuna(pipe, algorithm, task, search, balance, X_tr, y_tr, fit_kw, chronological, base_params,
                progress=None, check=None):
    """Recherche bayésienne (Optuna, échantillonneur TPE) par validation croisée sur l'entraînement seulement.

    Les paramètres du formulaire (`base_params`, valeurs par défaut le plus souvent) sont d'abord évalués avec
    les mêmes découpes : c'est le score de départ, qui donne le gain obtenu. Si aucun essai ne fait mieux,
    ces paramètres sont gardés. Le modèle final est ensuite entraîné sur tout l'entraînement."""
    import optuna
    from sklearn.base import clone
    from sklearn.model_selection import cross_validate

    optuna.logging.set_verbosity(optuna.logging.WARNING)
    space = registry.OPTUNA_SPACES[algorithm]
    splitter, cv = _search_cv(pipe, task, search, y_tr, chronological)
    prefix = registry.model_param_prefix(pipe.named_steps["model"])
    scoring = _search_scoring(search, task, balance)
    sign = -1.0 if scoring.startswith("neg_") else 1.0   # erreurs affichées en positif
    n_trials = int(search["n_iter"])
    check = check or (lambda: None)
    report = progress or (lambda data: None)

    def evaluate(shown: dict):
        """Score moyen et écart-type en validation croisée (valeurs brutes : plus grand = meilleur)."""
        p = clone(pipe)
        p.set_params(**{f"{prefix}{k}": v for k, v in registry.to_model_params(algorithm, shown).items()})
        res = cross_validate(p, X_tr, y_tr, cv=splitter, scoring=scoring, params=fit_kw or None, n_jobs=-1,
                             error_score=np.nan)
        scores = res["test_score"]
        if not np.all(np.isfinite(scores)):
            return float("nan"), float("nan")
        return float(np.mean(scores)), float(np.std(scores))

    base = {k: _plain(base_params[k]) for k in space if k in base_params}
    check()
    base_mean, base_std = evaluate(base)
    if not np.isfinite(base_mean):
        raise ValueError("Les paramètres de départ échouent en validation croisée : vérifie-les avant d'optimiser.")
    shown = lambda v: float(sign * v)   # noqa: E731
    state = {"t0": time.perf_counter()}

    def status(study, phase):
        done = [t for t in study.trials if t.state.is_finished()]
        ok = [t for t in done if t.state == optuna.trial.TrialState.COMPLETE]
        best = max(ok, key=lambda t: t.value) if ok else None
        better = best is not None and best.value > base_mean
        return {"phase": phase, "method": "optuna", "trial": len(done), "n_trials": n_trials, "scoring": scoring,
                "baseline": shown(base_mean), "best": shown(best.value if better else base_mean),
                "gain": float((best.value - base_mean) if better else 0.0),
                "best_params": best.user_attrs["params"] if better else base,
                "seconds": round(time.perf_counter() - state["t0"], 1)}

    def objective(trial):
        check()   # annulation (calcul dans le serveur) ; sinon, le processus de calcul est tué
        params = {k: _suggest(trial, k, d) for k, d in space.items()}
        trial.set_user_attr("params", params)
        mean, std = evaluate(params)
        trial.set_user_attr("std", std)
        return mean   # NaN : essai noté en échec par Optuna, la recherche continue

    stored = _optuna_storage()
    # nom lisible dans optuna-dashboard ; le suffixe le rend unique (plusieurs jobs dans la même seconde)
    name = f"{algorithm} {task} {time.strftime('%Y-%m-%d %H:%M:%S')} {os.urandom(3).hex()}" if stored else None
    study = optuna.create_study(direction="maximize", sampler=optuna.samplers.TPESampler(seed=42),
                                storage=stored, study_name=name)
    if stored:
        for key, value in {"algorithm": algorithm, "task": task, "scoring": scoring, "cv": cv,
                           "baseline": shown(base_mean)}.items():
            study.set_user_attr(key, value)
    report(status(study, "search"))
    study.optimize(objective, n_trials=n_trials, callbacks=[lambda st, _t: report(status(st, "search"))])

    complete = sorted((t for t in study.trials if t.state == optuna.trial.TrialState.COMPLETE),
                      key=lambda t: (-t.value, t.number))
    kept_baseline = not complete or complete[0].value <= base_mean
    best_params = base if kept_baseline else complete[0].user_attrs["params"]
    best_mean, best_std = (base_mean, base_std) if kept_baseline else (complete[0].value, complete[0].user_attrs["std"])
    history, run = [], -np.inf   # meilleur score après chaque essai (courbe de convergence)
    for t in study.trials:
        if t.state == optuna.trial.TrialState.COMPLETE:
            run = max(run, t.value)
        history.append(shown(max(run, base_mean)))
    top = [{"params": t.user_attrs["params"], "mean": shown(t.value), "std": float(t.user_attrs["std"])}
           for t in complete[:5]]
    report(status(study, "final"))   # entraînement final avec les paramètres retenus
    final = clone(pipe)
    final.set_params(**{f"{prefix}{k}": v for k, v in registry.to_model_params(algorithm, best_params).items()})
    check()
    final.fit(X_tr, y_tr, **fit_kw)
    info = {"method": "optuna", "sampler": "TPE", "n_iter": n_trials, "n_trials": n_trials,
            "n_complete": len(complete), "n_failed": n_trials - len(complete), "cv": cv, "scoring": scoring,
            "n_fits": (n_trials + 1) * cv, "best_params": best_params,
            "cv_mean": shown(best_mean), "cv_std": float(best_std),
            "baseline_params": base, "baseline_cv_mean": shown(base_mean), "baseline_cv_std": float(base_std),
            "gain": float(best_mean - base_mean), "kept_baseline": bool(kept_baseline),
            "seconds": round(time.perf_counter() - state["t0"], 2), "history": history, "top": top}
    return final, info


def prepare_X(X: pd.DataFrame) -> pd.DataFrame:
    """Types homogènes avant le Pipeline : catégories en texte, infinis remplacés par des vides."""
    X = X.copy()
    for c in X.columns:
        if column_kind(X[c]) == "numeric":
            if np.isinf(X[c]).any():
                X[c] = X[c].replace([np.inf, -np.inf], np.nan)
        else:
            X[c] = _as_text(X[c])
    return X


def build_pipeline(X: pd.DataFrame, algorithm: str, task: str, params: dict, balance: bool = False, text_cols=()):
    """Préprocessing + modèle. Renvoie (Pipeline non entraîné, paramètres utilisés).
    Ensemble : un vote entre plusieurs Pipelines complets, chacun avec son prétraitement (ensemble.py)."""
    if algorithm == ensemble.ENSEMBLE:
        return ensemble.build(X, task, params, balance, text_cols)
    kinds = {c: "text" if c in text_cols else feature_kind(X[c]) for c in X.columns}
    num = [c for c in X.columns if kinds[c] == "numeric"]
    cat = [c for c in X.columns if kinds[c] == "categorical"]
    date_cols = [c for c in X.columns if kinds[c] == "date"]
    native = algorithm in registry.NATIVE_MISSING   # vides gardés tels quels, pas de mise à l'échelle
    num_steps = "passthrough" if native else Pipeline([("imp", SimpleImputer(strategy="median")),
                                                       ("sc", StandardScaler())])
    branches = [
        ("num", num_steps, num),
        ("cat", Pipeline([("imp", SimpleImputer(strategy="most_frequent")),
                          ("oh", OneHotEncoder(handle_unknown="ignore", sparse_output=not native))]), cat),
    ]
    if date_cols:  # date → année, mois, jour de la semaine (puis comme des nombres)
        dayfirst = {c: dates.detect_dayfirst(X[c]) for c in date_cols}
        date_steps = [("parts", dates.DateParts(dayfirst))]
        if not native:
            date_steps += [("imp", SimpleImputer(strategy="median")), ("sc", StandardScaler())]
        branches.append(("date", Pipeline(date_steps), date_cols))
    for i, c in enumerate(c for c in X.columns if kinds[c] == "text"):   # texte libre → mots-clés (TF-IDF)
        branches.append((f"text{i}", textcols.branch(), [c]))
    # gradient boosting rapide : tableau dense obligatoire (les mots-clés sont creux par nature)
    pre = ColumnTransformer(branches, sparse_threshold=0 if native else 0.3)
    estimator, used_params = build_estimator(algorithm, task, params, balance)
    return Pipeline([("pre", pre), ("model", estimator)]), used_params


def split_rows(df: pd.DataFrame, y: pd.Series, task: str, test_size: float, split: dict | None):
    """Découpe entraînement / test (index des lignes). `df` : lignes dont la cible est renseignée.
    Partagé par l'entraînement et le contrôle des fuites, pour que ce dernier ne voie jamais le jeu de test."""
    if split and split.get("method") == "chronological":
        # Les lignes les plus récentes forment le jeu de test : le modèle est jugé sur « l'avenir ».
        col = split["time_column"]
        t = time_values(df, col)
        order, n_test = chrono_order(t, test_size)
        tr, te = order[:-n_test], order[-n_test:]
        y_tr, y_te = y.loc[tr], y.loc[te]
        split_info = {"method": "chronological", "time_column": col,
                      "train_period": _period(t.loc[tr]), "test_period": _period(t.loc[te]),
                      "n_dropped": int(len(df) - len(order))}
        missing = sorted(set(map(str, y_tr.unique())) - set(map(str, y_te.unique())))
        if task == "classification" and missing:
            split_info["warning"] = (f"La période de test ne contient aucun exemple de : {', '.join(missing)}. "
                                     "Les métriques par classe et l'AUC sont donc incomplètes.")
        return pd.Index(tr), pd.Index(te), split_info
    stratify = y if task == "classification" and y.value_counts().min() >= 2 else None
    n_test = max(int(round(len(y) * test_size)), 1)
    if stratify is not None and n_test < y.nunique():
        stratify = None  # trop peu de lignes de test pour stratifier
    tr, te = train_test_split(y.index, test_size=test_size, random_state=42, stratify=stratify)
    return pd.Index(tr), pd.Index(te), {"method": "random"}


def validate_threshold(df: pd.DataFrame, target: str, task: str, algorithm: str, params: dict,
                       balance: bool, cfg: dict | None) -> dict | None:
    """Vérifie la demande de seuil avant le job. Renvoie la demande complétée, ou None (seuil standard)."""
    if not cfg or cfg.get("method") in (None, "", "default"):
        return None
    if task != "classification":
        raise ValueError("Le seuil de décision ne concerne que la classification.")
    if algorithm == ensemble.ENSEMBLE:   # vote souple : moyenne des probabilités des membres
        return thresholds.validate(df[target], cfg, True)
    est, _ = build_estimator(algorithm, task, params, balance)
    return thresholds.validate(df[target], cfg, hasattr(est, "predict_proba"))


def leak_check(df: pd.DataFrame, target: str, task: str, test_size: float, split: dict | None) -> dict:
    """Contrôle des fuites avant l'entraînement, sur toutes les colonnes exploitables (même celles qu'on
    pense exclure), et sur la partie entraînement du découpage choisi : le jeu de test n'est jamais regardé."""
    validate_training(df, target, task, test_size)
    validate_split(df, target, task, test_size, split)
    df = df.dropna(subset=[target])
    X, _ = select_features(df.drop(columns=[target]))
    y = df[target]
    tr, _, _ = split_rows(df, y, task, test_size, split)
    return leakage.column_scores(X.loc[tr], y.loc[tr], task, {c: feature_kind(df[c]) for c in X.columns})


def train(df: pd.DataFrame, target: str, algorithm: str, params: dict, task: str, test_size: float,
          exclude: list[str] | None = None, balance: bool = False, search: dict | None = None,
          split: dict | None = None, checkpoint=None, threshold: dict | None = None, auto: dict | None = None,
          text_cols: list[str] | None = None, progress=None):
    exclude = list(exclude or [])
    text_cols = list(dict.fromkeys(text_cols or []))
    validate_training(df, target, task, test_size)
    check_exclusions(df, target, exclude)
    textcols.validate(df, target, exclude, text_cols)
    is_auto = algorithm == autoselect.AUTO
    is_ensemble = algorithm == ensemble.ENSEMBLE
    if is_auto:
        auto_cfg = autoselect.validate(task, auto, balance)
        params = {}   # chaque candidat garde ses réglages par défaut
    elif is_ensemble:
        if search:
            raise ValueError("La recherche de paramètres ne s'applique pas à un ensemble : "
                             "chaque membre garde les paramètres indiqués.")
        ensemble.validate(task, params, balance)
    else:
        registry.check_balance(algorithm, task, balance)
        if search:
            validate_search(algorithm, task, search)
    validate_split(df, target, task, test_size, split)
    # en automatique, tous les candidats de classification donnent des probabilités
    thr = validate_threshold(df, target, task, "random_forest" if is_auto else algorithm, params, balance, threshold)
    chronological = bool(split) and split.get("method") == "chronological"
    df = df.dropna(subset=[target])
    X, auto_ignored = select_features(df.drop(columns=[target] + exclude), text_cols)
    text_cols = [c for c in text_cols if c in X.columns]   # une colonne vide ou constante reste écartée
    ignored = [{"name": c, "reason": "exclue manuellement"} for c in exclude] + auto_ignored
    if X.shape[1] == 0:
        raise ValueError("Aucune colonne exploitable : " + "; ".join(f"{i['name']} ({i['reason']})" for i in ignored))
    y = df[target]
    X = prepare_X(X)
    tr, te, split_info = split_rows(df, y, task, test_size, split)
    X_tr, X_te, y_tr, y_te = X.loc[tr], X.loc[te], y.loc[tr], y.loc[te]

    check = checkpoint or (lambda: None)
    auto_info = None
    if is_auto:   # choix de l'algorithme par validation croisée sur la partie entraînement seulement
        chronological_ = bool(split) and split.get("method") == "chronological"
        algorithm, auto_info = autoselect.choose(X, X_tr, y_tr, task, auto_cfg, balance, chronological_, check,
                                                 text_cols)
        balance = balance and registry.balance_mode(algorithm, task) is not None
        if search:
            validate_search(algorithm, task, search)
    pipe, used_params = build_pipeline(X, algorithm, task, params, balance, text_cols)
    check()
    # Fuites de données : chaque colonne utilisée, seule, sur la partie entraînement uniquement.
    plain = [c for c in X.columns if c not in text_cols]   # le texte libre n'est pas testé seul
    leak = leakage.column_scores(X_tr[plain], y_tr, task, {c: feature_kind(df[c]) for c in plain})
    leak_info = {"metric": leak["metric"], "threshold": leak["threshold"], "suspects": leakage.suspects(leak)}
    if leak.get("skipped"):
        leak_info["skipped"] = leak["skipped"]
    check()
    fit_kw = {}
    if balance and registry.balance_mode(algorithm, task) == "sample_weight":
        fit_kw["model__sample_weight"] = compute_sample_weight("balanced", y_tr)

    t0 = time.perf_counter()
    search_info = None
    if search:
        pipe, search_info = _run_search(pipe, algorithm, task, search, balance, X_tr, y_tr, fit_kw, chronological,
                                        used_params, progress, check)
        used_params = {**used_params, **search_info["best_params"]}
    else:
        if task == "classification":
            adapt_calibration(pipe, y_tr)
        pipe.fit(X_tr, y_tr, **fit_kw)
    fit_seconds = time.perf_counter() - t0
    check()
    ensemble_info = None
    if is_ensemble:   # score de chaque membre sur le test, pour information (rien n'est choisi d'après)
        ensemble_info = {"voting": getattr(pipe, "voting", "average"),
                         "members": [{**m, **sc} for m, sc in zip(used_params["members"],
                                                                 ensemble.member_scores(pipe, X_te, y_te, task))]}
    threshold_info = None
    if thr:
        # Seuil choisi sur des prédictions hors découpe du jeu d'entraînement, jamais sur le test.
        oof, k = thresholds.out_of_fold(pipe, X_tr, y_tr, fit_kw, thr["positive_class"], chronological,
                                        adapt_calibration)
        threshold_info = thresholds.choose(oof, y_tr, thr, k)
        pipe = thresholds.wrap(pipe, X_tr, y_tr, threshold_info)
        check()
    pred = pipe.predict(X_te)

    if task == "classification":
        labels = sorted(y.unique().tolist(), key=str)
        prec, rec, f1s, sup = precision_recall_fscore_support(y_te, pred, labels=labels, average=None,
                                                          zero_division=0)
        metrics = {
            "accuracy": float(accuracy_score(y_te, pred)),
            "balanced_accuracy": float(balanced_accuracy_score(y_te, pred)),
            "precision": float(precision_score(y_te, pred, average="weighted", zero_division=0)),
            "recall": float(recall_score(y_te, pred, average="weighted", zero_division=0)),
            "f1": float(f1_score(y_te, pred, average="weighted", zero_division=0)),
            "confusion_matrix": {"labels": [str(l) for l in labels],
                                 "values": confusion_matrix(y_te, pred, labels=labels).tolist()},
            "per_class": [{"label": str(l), "precision": float(p), "recall": float(r), "f1": float(f), "support": int(n)}
                          for l, p, r, f, n in zip(labels, prec, rec, f1s, sup)],
        }
        auc = _auc(pipe, X_te, y_te)
        if auc is not None:
            metrics["roc_auc"] = auc
        metrics["majority_baseline"] = float(y.value_counts(normalize=True).iloc[0])
    else:
        metrics = {"r2": float(r2_score(y_te, pred)),
                   "rmse": float(np.sqrt(mean_squared_error(y_te, pred))),
                   "mae": float(mean_absolute_error(y_te, pred))}

    feats = describe_features(X, text_cols)
    distribution = drift.reference(X_tr, feats)   # répartition à l'entraînement, pour repérer une dérive
    check()   # l'importance par permutation peut être longue
    importance = feature_importance(pipe, X_te, y_te, task, balance)
    plot_data = plots.compute(pipe, X_te, y_te, pred, task)   # graphiques de la fiche (affichage seulement)
    card = {"algorithm": algorithm, "task": task, "target": target, "params": used_params,
            "balance_classes": bool(balance), "search": search_info,
            "metrics": metrics, "features": feats, "ignored_columns": ignored,
            "feature_importance": importance,
            "train_seconds": round(fit_seconds, 2), "n_train": int(len(X_tr)), "n_test": int(len(X_te)),
            "test_size": test_size, "split": split_info, "leakage": leak_info,
            "threshold": threshold_info, "distribution": distribution, "auto_selection": auto_info,
            "plots": plot_data, "ensemble": ensemble_info}
    return pipe, card


def feature_importance(pipe, X_te: pd.DataFrame, y_te: pd.Series, task: str, balance: bool = False):
    """Importance par permutation sur le jeu de test, une valeur par colonne d'origine.

    Pour chaque colonne, on mélange ses valeurs et on mesure la baisse du score : plus le score chute,
    plus le modèle s'appuie sur cette colonne. Calculée après l'entraînement, elle ne choisit rien.
    Renvoie None si le calcul échoue (l'entraînement n'est pas perdu pour autant).
    """
    scoring = ("balanced_accuracy" if balance else "accuracy") if task == "classification" else "r2"
    n_rows = len(X_te)
    if n_rows > IMPORTANCE_MAX_ROWS:
        X_te = X_te.sample(IMPORTANCE_MAX_ROWS, random_state=42)
        y_te = y_te.loc[X_te.index]
    try:
        r = permutation_importance(pipe, X_te, y_te, scoring=scoring, n_repeats=IMPORTANCE_REPEATS,
                                   random_state=42, n_jobs=1)
    except Exception:
        log.exception("Importance des variables impossible à calculer")
        return None
    items = [{"name": c, "mean": float(m), "std": float(s)}
             for c, m, s in zip(X_te.columns, r.importances_mean, r.importances_std)]
    items.sort(key=lambda i: i["mean"], reverse=True)
    return {"method": "permutation", "scoring": scoring, "n_repeats": IMPORTANCE_REPEATS,
            "n_rows": int(len(X_te)), "items": items}


def _auc(pipe, X_te, y_te):
    """AUC (pondérée en multi-classes). None si le modèle n'a pas de probabilités ou si le test est incomplet."""
    if not hasattr(pipe, "predict_proba"):
        return None
    try:
        proba = pipe.predict_proba(X_te)
        if proba.shape[1] == 2:
            auc = float(roc_auc_score(y_te, proba[:, 1]))
        else:
            auc = float(roc_auc_score(y_te, proba, multi_class="ovr", average="weighted", labels=pipe.classes_))
    except ValueError:
        return None
    return auc if np.isfinite(auc) else None   # une seule classe dans le test : AUC indéfinie


def rows_frame(card: dict, rows: list[dict]) -> pd.DataFrame:
    """Lignes saisies → tableau aux types attendus par le pipeline (lignes déjà validées)."""
    cols = [f["name"] for f in card["features"]]
    df = pd.DataFrame(rows).reindex(columns=cols)
    for f in card["features"]:
        c = f["name"]
        if f["type"] == "numeric":
            df[c] = df[c].map(lambda v: np.nan if (x := parse_number(v)) is None else x).astype(float)
        elif f["type"] in ("date", "text"):
            df[c] = df[c].map(lambda v: np.nan if is_empty(v) else str(v)).astype(object)
        else:
            df[c] = _as_text(df[c].map(lambda v: np.nan if is_empty(v) else v))
    return df


def predict(pipe, card: dict, rows: list[dict], df: pd.DataFrame | None = None):
    """À appeler après validation.validate_rows : les lignes sont supposées valides. `df` : rows_frame(card, rows)
    déjà calculé (réutilisé ensuite pour la dérive, sans refaire la conversion)."""
    df = rows_frame(card, rows) if df is None else df
    preds = pipe.predict(df).tolist()
    probas = None
    if card["task"] == "classification" and hasattr(pipe, "predict_proba"):
        classes = [str(c) for c in pipe.classes_]
        probas = [{k: float(v) for k, v in zip(classes, row)} for row in pipe.predict_proba(df)]
    return preds, probas
