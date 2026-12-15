"""Dérive des données : les lignes à prédire ressemblent-elles encore aux données d'entraînement ?

À l'entraînement, la fiche garde la répartition de chaque colonne (`distribution`) : déciles et part de vides
pour un nombre, part de chaque valeur pour une catégorie, part de vides pour une date. Sur un CSV à prédire,
chaque colonne est comparée à cette référence par l'indice de stabilité (PSI) :
somme de (part nouvelle − part d'origine) × ln(part nouvelle / part d'origine) sur les tranches.
Repères habituels : moins de 0,1 stable, de 0,1 à 0,25 dérive modérée, au-delà dérive forte.
Pour une date, ce qui compte est la part de lignes hors de la période apprise.

Un modèle entraîné avant cette fonction n'a pas de référence : on se contente alors des parts hors plage et
de valeurs inconnues, avec les mêmes paliers en pourcentage (10 % et 25 %).
"""
import numpy as np
import pandas as pd

import dates

N_BINS = 10
MIN_ROWS = 30
MAX_VALUES = 30
EPS = 1e-4
MODERATE, STRONG = 0.1, 0.25


def _fr(x: float) -> str:
    return f"{x:.3g}".replace(".", ",")


def _pct(x: float) -> str:
    return f"{round(x * 100)} %"


def _level(v: float) -> str:
    return "forte" if v >= STRONG else "modérée" if v >= MODERATE else "stable"


def reference(X: pd.DataFrame, features: list[dict]) -> dict:
    """Répartition de chaque colonne sur le jeu d'entraînement (pour la fiche)."""
    out = {}
    for f in features:
        s = X[f["name"]]
        miss = float(s.isna().mean())
        if f["type"] == "numeric":
            v = s.dropna().astype(float)
            edges = sorted(set(np.quantile(v, np.linspace(0, 1, N_BINS + 1)[1:-1]).round(10).tolist())) if len(v) else []
            props = _bin_props(v, edges)
            out[f["name"]] = {"type": "numeric", "edges": edges, "props": props, "missing": miss}
        elif f["type"] == "categorical":
            counts = s.dropna().astype(str).value_counts(normalize=True)
            top = counts.head(MAX_VALUES)
            out[f["name"]] = {"type": "categorical", "props": {k: float(p) for k, p in top.items()},
                              "other": float(max(0.0, 1 - top.sum())), "missing": miss}
        else:   # date ou texte libre : seule la part de vides est suivie
            out[f["name"]] = {"type": f["type"], "missing": miss}
    return out


def _valid(ref, kind: str) -> bool:
    try:
        if not isinstance(ref, dict) or ref.get("type") != kind or not 0 <= float(ref["missing"]) <= 1:
            return False
        if kind == "numeric":
            return len(ref["props"]) == len(ref["edges"]) + 1 and all(np.isfinite(ref["edges"]))
        if kind == "categorical":
            return isinstance(ref["props"], dict) and 0 <= float(ref["other"]) <= 1
        return True
    except (KeyError, TypeError, ValueError):
        return False


def _bin_props(v: pd.Series, edges: list[float]) -> list[float]:
    if not len(v):
        return [0.0] * (len(edges) + 1)
    idx = np.searchsorted(np.asarray(edges), v.to_numpy(), side="right")
    return (np.bincount(idx, minlength=len(edges) + 1) / len(v)).tolist()


def _psi(expected, actual) -> float:
    e = np.clip(np.asarray(expected, float), EPS, None)
    a = np.clip(np.asarray(actual, float), EPS, None)
    return float(np.sum((a - e) * np.log(a / e)))


def _with_missing(props, miss):
    return [p * (1 - miss) for p in props] + [miss]


def compare(card: dict, X: pd.DataFrame) -> dict:
    """`X` : lignes à prédire, aux types du pipeline (trainer.rows_frame)."""
    n = int(len(X))
    out = {"n_rows": n, "columns": [], "method": "psi" if card.get("distribution") else "plage"}
    if n < MIN_ROWS:
        out["skipped"] = f"Seulement {n} lignes : il en faut au moins {MIN_ROWS} pour juger d'une dérive."
        return out
    ref_all = card.get("distribution") or {}
    for f in card["features"]:
        name = f["name"]
        s = X[name]
        miss = float(s.isna().mean())
        ref = ref_all.get(name) if isinstance(ref_all, dict) else None
        if not _valid(ref, f["type"]):
            ref = None   # fiche abîmée ou importée d'ailleurs : repère simplifié
        item = {"name": name}
        details = []
        if f["type"] == "date":
            d = dates.parse(s.to_numpy(), f.get("dayfirst", True))
            ok = d.dropna()
            after = float((ok > pd.Timestamp(f["max"]) + pd.Timedelta(days=1)).mean()) if len(ok) else 0.0
            before = float((ok < pd.Timestamp(f["min"])).mean()) if len(ok) else 0.0
            share = after + before
            item.update(psi=None, share=share, level=_level(share))
            if after:
                details.append(f"{_pct(after)} des dates après la période apprise (fin {f['max']})")
            if before:
                details.append(f"{_pct(before)} avant son début ({f['min']})")
        elif ref and f["type"] == "numeric":
            v = s.dropna().astype(float)
            psi = _psi(_with_missing(ref["props"], ref["missing"]), _with_missing(_bin_props(v, ref["edges"]), miss))
            item.update(psi=psi, level=_level(psi))
            if len(v):
                details.append(f"médiane {_fr(v.median())} contre {_fr(f['median'])} à l'entraînement")
        elif ref and f["type"] == "categorical":
            v = s.dropna().astype(str)
            new = v.value_counts(normalize=True)
            keys = list(ref["props"])
            actual = [float(new.get(k, 0.0)) for k in keys] + [float(new[~new.index.isin(keys)].sum())]
            expected = list(ref["props"].values()) + [ref["other"]]
            psi = _psi(_with_missing(expected, ref["missing"]), _with_missing(actual, miss))
            item.update(psi=psi, level=_level(psi))
            diffs = sorted(((float(new.get(k, 0.0)) - p, k, p) for k, p in ref["props"].items()), key=lambda t: -abs(t[0]))
            unknown = float(new[~new.index.isin(keys)].sum())
            if diffs and abs(diffs[0][0]) >= 0.05:
                d, k, p = diffs[0]
                details.append(f"« {k} » : {_pct(p + d)} des lignes contre {_pct(p)}")
            if unknown >= 0.05 and ref["other"] < 0.05:
                details.append(f"{_pct(unknown)} de valeurs jamais vues")
        else:   # modèle sans référence : parts hors plage ou inconnues
            v = s.dropna()
            if f["type"] == "numeric":
                share = float(((v.astype(float) < f["min"]) | (v.astype(float) > f["max"])).mean()) if len(v) else 0.0
                if share:
                    details.append(f"{_pct(share)} hors de la plage apprise ({_fr(f['min'])} à {_fr(f['max'])})")
            else:
                known = set(map(str, f.get("values") or []))
                share = float((~v.astype(str).isin(known)).mean()) if len(v) and f.get("values_complete") else 0.0
                if share:
                    details.append(f"{_pct(share)} de valeurs jamais vues")
            item.update(psi=None, share=share, level=_level(share))
        ref_miss = ref["missing"] if ref else None
        if ref_miss is not None and abs(miss - ref_miss) >= 0.05:
            details.append(f"vides : {_pct(miss)} contre {_pct(ref_miss)}")
        item["detail"] = " ; ".join(details)
        out["columns"].append(item)
    rank = {"forte": 2, "modérée": 1, "stable": 0}
    out["columns"].sort(key=lambda c: (-rank[c["level"]], -(c["psi"] if c["psi"] is not None else c.get("share", 0))))
    return out
