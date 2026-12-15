"""Historique des performances d'un modèle : une ligne par version, dans l'ordre de création.

Chaque version est notée sur SON jeu de test. Les scores ne se comparent vraiment que si ce jeu est le
même pour toutes (même dataset, même part de test, même découpage) : `comparable` le dit.
"""
import storage

MAIN = {"classification": "accuracy", "regression": "r2"}
HIGHER_IS_BETTER = {"accuracy": True, "r2": True}


def _test_setup(card: dict):
    split = card.get("split") or {}
    return (card.get("dataset"), card.get("test_size"), card.get("n_test"),
            split.get("method", "random"), split.get("time_column"))


def history(name: str) -> dict:
    cards = storage.list_cards(name)   # seulement les versions de ce modèle (requête filtrée en base)
    if not cards:
        raise FileNotFoundError("Modèle introuvable.")
    cards.sort(key=lambda c: (c["created_at"], c["version"]))
    tasks = {c["task"] for c in cards}
    metric = MAIN[cards[-1]["task"]] if len(tasks) == 1 else None
    rows = []
    for c in cards:
        m = c.get("metrics") or {}
        rows.append({
            "version": c["version"], "created_at": c["created_at"], "algorithm": c["algorithm"],
            "dataset": c.get("dataset"), "n_train": c.get("n_train"), "n_test": c.get("n_test"),
            "metrics": {k: v for k, v in m.items() if isinstance(v, (int, float))},
            "score": m.get(metric) if metric else None,
            "promoted": bool(c.get("promoted")),
            "retrained_from": (c.get("retrained_from") or {}).get("version"),
            "imported": bool(c.get("imported_from")),
        })
    scored = [r for r in rows if isinstance(r["score"], (int, float))]
    best = max(scored, key=lambda r: r["score"])["version"] if scored else None
    setups = {_test_setup(c) for c in cards}
    if len(tasks) > 1:
        note = "Les versions ne résolvent pas le même type de problème : leurs scores ne se comparent pas."
    elif len(setups) == 1:
        note = "Toutes les versions sont notées sur le même jeu de test : les scores se comparent directement."
    else:
        note = ("Les versions ne sont pas notées sur le même jeu de test (dataset, part de test ou découpage "
                "différents) : un écart de score peut venir des données plutôt que du modèle. Pour trancher, "
                "utilise « Comparer » (validation croisée sur un même dataset).")
    return {"name": cards[0]["name"], "task": cards[-1]["task"] if len(tasks) == 1 else None,
            "metric": metric, "versions": rows, "best_version": best,
            "comparable": len(setups) == 1 and len(tasks) == 1, "note": note}
