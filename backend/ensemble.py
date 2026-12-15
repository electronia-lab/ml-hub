"""Modèles ensemblistes (algorithm = "ensemble") : plusieurs algorithmes combinés en un seul modèle.

Chaque membre est un Pipeline complet (prétraitement adapté à son algorithme + modèle), construit à partir
du registre avec ses propres paramètres. Classification : vote « souple », moyenne des probabilités de chaque
classe (tous les algorithmes du registre en donnent) ; vote majoritaire si un membre n'en donne pas.
Régression : moyenne des prédictions. L'ensemble est entraîné comme un modèle ordinaire, sur la partie
entraînement du découpage, et mesuré sur le même jeu de test : la fiche, la prédiction, les graphiques,
l'export et le réentraînement fonctionnent de la même façon.

Paramètres (champ « params » de la demande et de la fiche) : {"members": [{"algorithm", "params"}, …]}.
"""
import numpy as np
from sklearn.ensemble import VotingClassifier, VotingRegressor
from sklearn.metrics import accuracy_score, f1_score, mean_squared_error, r2_score

import registry

ENSEMBLE = "ensemble"
LABEL = "Ensemble"
MIN_MEMBERS, MAX_MEMBERS = 2, 8


def validate(task: str, params: dict | None, balance: bool) -> dict:
    """Vérifie la composition avant le job. Renvoie {"members": [{"algorithm", "label", "params"}]}."""
    members = (params or {}).get("members")
    if not isinstance(members, list) or not MIN_MEMBERS <= len(members) <= MAX_MEMBERS:
        raise ValueError(f"Un ensemble combine de {MIN_MEMBERS} à {MAX_MEMBERS} modèles.")
    out, seen = [], set()
    for m in members:
        if not isinstance(m, dict) or not isinstance(m.get("algorithm"), str):
            raise ValueError("Chaque membre de l'ensemble indique son algorithme.")
        algo = m["algorithm"]
        if algo in (ENSEMBLE, "auto"):
            raise ValueError("Un ensemble ne peut pas contenir un autre ensemble ni un choix automatique.")
        if algo not in registry.ALGORITHMS or task not in registry.ALGORITHMS[algo]["tasks"]:
            raise ValueError(f"Algorithme '{algo}' indisponible pour la tâche '{task}'.")
        spec = registry.ALGORITHMS[algo]["params"]
        p = {k: v for k, v in (m.get("params") or {}).items() if k in spec}
        if balance:
            registry.check_balance(algo, task, True)
            if registry.balance_mode(algo, task) == "sample_weight":
                raise ValueError(f"« {registry.ALGORITHMS[algo]['label']} » pondère les classes au moment de "
                                 "l'entraînement, ce qu'un ensemble ne sait pas transmettre : retire-le ou "
                                 "décoche la pondération.")
        registry.build_estimator(algo, task, p, balance)   # paramètres invalides : refusés avant le job
        key = (algo, tuple(sorted((k, str(v)) for k, v in p.items())))
        if key in seen:
            raise ValueError(f"« {registry.ALGORITHMS[algo]['label']} » figure deux fois avec les mêmes réglages.")
        seen.add(key)
        out.append({"algorithm": algo, "label": registry.ALGORITHMS[algo]["label"], "params": p})
    return {"members": out}


def build(X, task: str, params: dict, balance: bool, text_cols=()):
    """Ensemble non entraîné. Renvoie (modèle, paramètres retenus pour la fiche)."""
    from trainer import build_pipeline
    cfg = validate(task, params, balance)
    estimators, members = [], []
    for i, m in enumerate(cfg["members"]):
        pipe, used = build_pipeline(X, m["algorithm"], task, m["params"], balance, text_cols)
        estimators.append((f"m{i + 1}_{m['algorithm']}", pipe))
        members.append({**m, "params": used})
    if task == "classification":
        model = VotingClassifier(estimators, voting="soft")
    else:
        model = VotingRegressor(estimators)
    return model, {"members": members}


def members_of(model):
    """Pipelines membres d'un ensemble (non entraîné ou entraîné), ou None si ce n'est pas un ensemble."""
    if isinstance(model, (VotingClassifier, VotingRegressor)):
        return [p for _, p in model.estimators]
    return None


def fix_voting(model):
    """Vote majoritaire si un membre ne donne pas de probabilités (SVM sans calibrage, faute d'exemples)."""
    if isinstance(model, VotingClassifier) and not all(hasattr(p, "predict_proba") for p in members_of(model)):
        model.set_params(voting="hard")
    return model


def member_scores(model, X_te, y_te, task: str) -> list[dict]:
    """Score de chaque membre, entraîné dans l'ensemble, sur le jeu de test (pour information seulement :
    rien n'est choisi d'après ces chiffres)."""
    out = []
    for (name, _), fitted in zip(model.estimators, model.estimators_):
        pred = fitted.predict(X_te)
        if task == "classification":
            pred = model.le_.inverse_transform(pred)   # les membres travaillent sur des classes numérotées
            out.append({"name": name, "accuracy": float(accuracy_score(y_te, pred)),
                        "f1": float(f1_score(y_te, pred, average="weighted", zero_division=0))})
        else:
            out.append({"name": name, "r2": float(r2_score(y_te, pred)),
                        "rmse": float(np.sqrt(mean_squared_error(y_te, pred)))})
    return out
