"""Catalogue des algorithmes disponibles.

Pour ajouter un modèle : ajoute une entrée dans ALGORITHMS.
Le front construit ses formulaires à partir de cette description.
"""
from sklearn.calibration import CalibratedClassifierCV
from sklearn.ensemble import (
    GradientBoostingClassifier, GradientBoostingRegressor,
    HistGradientBoostingClassifier, HistGradientBoostingRegressor,
    RandomForestClassifier, RandomForestRegressor,
)
from sklearn.linear_model import LogisticRegression, Ridge
from sklearn.neighbors import KNeighborsClassifier, KNeighborsRegressor
from sklearn.svm import SVC, SVR
from sklearn.tree import DecisionTreeClassifier, DecisionTreeRegressor


def _int(default, mn, mx, nullable=False):
    return {"type": "int", "default": default, "min": mn, "max": mx, "nullable": nullable}


def _float(default, mn, mx, step=None):
    return {"type": "float", "default": default, "min": mn, "max": mx, "step": step}


def _choice(default, options):
    return {"type": "choice", "default": default, "options": options}


ALGORITHMS = {
    "random_forest": {
        "label": "Forêt aléatoire",
        "tasks": {"classification": RandomForestClassifier, "regression": RandomForestRegressor},
        "params": {
            "n_estimators": _int(100, 10, 1000),
            "max_depth": _int(None, 1, 100, nullable=True),
            "min_samples_split": _int(2, 2, 50),
            "min_samples_leaf": _int(1, 1, 50),
        },
    },
    "gradient_boosting": {
        "label": "Gradient boosting",
        "tasks": {"classification": GradientBoostingClassifier, "regression": GradientBoostingRegressor},
        "params": {
            "n_estimators": _int(100, 10, 1000),
            "learning_rate": _float(0.1, 0.001, 1.0, 0.01),
            "max_depth": _int(3, 1, 20),
        },
    },
    "hist_gradient_boosting": {
        "label": "Gradient boosting rapide (histogrammes)",
        "tasks": {"classification": HistGradientBoostingClassifier, "regression": HistGradientBoostingRegressor},
        "params": {
            "max_iter": _int(100, 10, 1000),
            "learning_rate": _float(0.1, 0.001, 1.0, 0.01),
            "max_leaf_nodes": _int(31, 2, 255),
            "max_depth": _int(None, 1, 100, nullable=True),
            "l2_regularization": _float(0.0, 0.0, 10.0, 0.1),
        },
    },
    "decision_tree": {
        "label": "Arbre de décision",
        "tasks": {"classification": DecisionTreeClassifier, "regression": DecisionTreeRegressor},
        "params": {
            "max_depth": _int(None, 1, 100, nullable=True),
            "min_samples_split": _int(2, 2, 50),
            "min_samples_leaf": _int(1, 1, 50),
        },
    },
    "knn": {
        "label": "K plus proches voisins",
        "tasks": {"classification": KNeighborsClassifier, "regression": KNeighborsRegressor},
        "params": {
            "n_neighbors": _int(5, 1, 100),
            "weights": _choice("uniform", ["uniform", "distance"]),
        },
    },
    "logistic_regression": {
        "label": "Régression logistique",
        "tasks": {"classification": LogisticRegression},
        "params": {"C": _float(1.0, 0.001, 100.0, 0.1), "max_iter": _int(1000, 100, 10000)},
    },
    "ridge": {
        "label": "Régression linéaire (Ridge)",
        "tasks": {"regression": Ridge},
        "params": {"alpha": _float(1.0, 0.0, 100.0, 0.1)},
    },
    "svm": {
        "label": "SVM",
        "tasks": {"classification": SVC, "regression": SVR},
        "params": {
            "C": _float(1.0, 0.001, 100.0, 0.1),
            "kernel": _choice("rbf", ["rbf", "linear", "poly", "sigmoid"]),
        },
    },
}


# Espaces explorés par la recherche aléatoire d'hyperparamètres (RandomizedSearchCV).
SEARCH_SPACES = {
    "random_forest": {"n_estimators": [100, 200, 400], "max_depth": [None, 5, 10, 20],
                      "min_samples_split": [2, 5, 10], "min_samples_leaf": [1, 2, 4]},
    "gradient_boosting": {"n_estimators": [100, 200, 300], "learning_rate": [0.03, 0.05, 0.1, 0.2],
                          "max_depth": [2, 3, 4, 5]},
    "hist_gradient_boosting": {"max_iter": [100, 200, 400], "learning_rate": [0.03, 0.05, 0.1, 0.2],
                               "max_leaf_nodes": [15, 31, 63], "l2_regularization": [0.0, 0.1, 1.0]},
    "decision_tree": {"max_depth": [3, 5, 8, 12, None], "min_samples_leaf": [1, 2, 5, 10]},
    "knn": {"n_neighbors": [3, 5, 7, 11, 15, 25], "weights": ["uniform", "distance"]},
    "logistic_regression": {"C": [0.01, 0.1, 1, 10, 100]},
    "ridge": {"alpha": [0.01, 0.1, 1, 10, 100]},
    "svm": {"C": [0.1, 1, 10, 100], "kernel": ["rbf", "linear"]},
}

# Espaces explorés par Optuna (recherche bayésienne, échantillonneur TPE) : des intervalles plutôt que des
# listes. int / float : bornes incluses, `log` pour explorer en échelle logarithmique ; `nullable` : l'essai
# peut aussi choisir « aucune limite » (None) ; choice : options possibles. Bornes dans celles de ALGORITHMS.
def _r_int(low, high, log=False, nullable=False):
    return {"type": "int", "low": low, "high": high, "log": log, "nullable": nullable}


def _r_float(low, high, log=False):
    return {"type": "float", "low": low, "high": high, "log": log}


def _r_choice(options):
    return {"type": "choice", "options": options}


OPTUNA_SPACES = {
    "random_forest": {"n_estimators": _r_int(50, 500, log=True), "max_depth": _r_int(2, 40, log=True, nullable=True),
                      "min_samples_split": _r_int(2, 20), "min_samples_leaf": _r_int(1, 10)},
    "gradient_boosting": {"n_estimators": _r_int(50, 500, log=True), "learning_rate": _r_float(0.01, 0.3, log=True),
                          "max_depth": _r_int(2, 8)},
    "hist_gradient_boosting": {"max_iter": _r_int(50, 500, log=True), "learning_rate": _r_float(0.01, 0.3, log=True),
                               "max_leaf_nodes": _r_int(8, 128, log=True),
                               "max_depth": _r_int(2, 20, nullable=True),
                               "l2_regularization": _r_float(0.001, 10.0, log=True)},
    "decision_tree": {"max_depth": _r_int(2, 40, log=True, nullable=True), "min_samples_split": _r_int(2, 40),
                      "min_samples_leaf": _r_int(1, 20)},
    "knn": {"n_neighbors": _r_int(1, 50, log=True), "weights": _r_choice(["uniform", "distance"])},
    "logistic_regression": {"C": _r_float(0.001, 100.0, log=True)},
    "ridge": {"alpha": _r_float(0.001, 100.0, log=True)},
    "svm": {"C": _r_float(0.001, 100.0, log=True), "kernel": _r_choice(["rbf", "linear"])},
}

# Pondération des classes (classification) : par le paramètre class_weight, ou par des poids d'échantillons.
BALANCE = {"random_forest": "class_weight", "decision_tree": "class_weight",
           "logistic_regression": "class_weight", "svm": "class_weight",
           "gradient_boosting": "sample_weight", "hist_gradient_boosting": "class_weight"}

# Algorithmes qui gèrent eux-mêmes les valeurs manquantes et n'ont pas besoin de mise à l'échelle :
# les nombres leur arrivent tels quels (un vide reste une information), les catégories en tableau dense.
NATIVE_MISSING = {"hist_gradient_boosting"}


def balance_mode(algo_id: str, task: str):
    return BALANCE.get(algo_id) if task == "classification" else None


# Paramètres affichés sous leur nom habituel mais passés au modèle sous un autre : scikit-learn 1.10 remplace
# C par alpha = 1/C dans la régression logistique (C disparaît en 1.14). L'interface, les fiches et la
# recherche gardent C ; seul le modèle reçoit alpha. Résultats identiques.
INVERSE_ALIASES = {"logistic_regression": {"C": "alpha"}}


def _inv(v):
    return float(f"{1.0 / v:.12g}")


def to_model_params(algo_id: str, params: dict) -> dict:
    out = dict(params)
    for shown, real in INVERSE_ALIASES.get(algo_id, {}).items():
        if shown in out:
            v = out.pop(shown)
            if v is None or v <= 0:
                raise ValueError(f"{shown} doit être strictement positif.")
            out[real] = _inv(v)
    return out


def from_model_params(algo_id: str, params: dict) -> dict:
    out = dict(params)
    for shown, real in INVERSE_ALIASES.get(algo_id, {}).items():
        if real in out:
            out[shown] = _inv(out.pop(real))
    return out


def model_search_space(algo_id: str) -> dict:
    """Espace de recherche aux noms du modèle (alpha pour la régression logistique)."""
    space = SEARCH_SPACES[algo_id]
    aliases = INVERSE_ALIASES.get(algo_id, {})
    return {aliases.get(k, k): ([_inv(x) for x in v] if k in aliases else v) for k, v in space.items()}


def check_balance(algo_id: str, task: str, balance: bool):
    if balance and balance_mode(algo_id, task) is None:
        if task != "classification":
            raise ValueError("La pondération des classes ne concerne que la classification.")
        raise ValueError(f"« {ALGORITHMS[algo_id]['label']} » ne gère pas la pondération des classes : "
                         "choisis un autre algorithme ou décoche l'option.")


def list_algorithms(task: str):
    return [
        {"id": k, "label": v["label"], "params": v["params"],
         "balance": balance_mode(k, task) is not None, "search_space": SEARCH_SPACES.get(k, {}),
         "optuna_space": OPTUNA_SPACES.get(k, {})}
        for k, v in ALGORITHMS.items()
        if task in v["tasks"]
    ]


def build_estimator(algo_id: str, task: str, raw_params: dict, balance: bool = False):
    if algo_id not in ALGORITHMS or task not in ALGORITHMS[algo_id]["tasks"]:
        raise ValueError(f"Algorithme '{algo_id}' indisponible pour la tâche '{task}'.")
    spec = ALGORITHMS[algo_id]["params"]
    cls = ALGORITHMS[algo_id]["tasks"][task]
    kwargs = {}
    for name, s in spec.items():
        v = raw_params.get(name)
        if v in ("", None):
            if s.get("nullable"):
                kwargs[name] = None
            continue
        if s["type"] == "int":
            kwargs[name] = int(float(v))
        elif s["type"] == "float":
            kwargs[name] = float(v)
        elif s["type"] == "choice":
            if v not in s["options"]:
                raise ValueError(f"Valeur invalide pour {name}: {v}")
            kwargs[name] = v
        else:
            kwargs[name] = bool(v)
    check_balance(algo_id, task, balance)
    if balance and balance_mode(algo_id, task) == "class_weight":
        kwargs["class_weight"] = "balanced"
    if "random_state" in cls().get_params():
        kwargs["random_state"] = 42
    if algo_id == "svm" and task == "classification":
        # SVC(probability=True) est déprécié (retiré dans scikit-learn 1.11) : les probabilités viennent
        # d'un calibrage sigmoïde par validation croisée, équivalent à l'ancien calcul interne.
        # Le nombre de découpes est ajusté à l'entraînement (trainer.adapt_calibration).
        return CalibratedClassifierCV(cls(**kwargs), method="sigmoid", cv=5, ensemble=False), kwargs
    return cls(**to_model_params(algo_id, kwargs)), kwargs


def model_param_prefix(estimator) -> str:
    """Préfixe des paramètres du modèle dans le Pipeline (le SVM calibré enveloppe le vrai modèle)."""
    return "model__estimator__" if isinstance(estimator, CalibratedClassifierCV) else "model__"
