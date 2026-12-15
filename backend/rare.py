"""Catégories très rares, signalées avant l'entraînement (rien n'est bloqué ni modifié).

Une catégorie vue sur quelques lignes seulement pose deux problèmes. Avec 20 % de test, elle peut tomber
entièrement dans le test : le modèle ne l'a jamais vue et l'ignore. Ou entièrement dans l'entraînement : le
modèle tire une règle de 2 ou 3 exemples, souvent du hasard. Une classe rare de la colonne à prédire est mal
apprise, et son score de test repose sur une ou deux lignes.
"""
import pandas as pd

MIN_COUNT = 5          # catégorie d'une colonne explicative : rare sous 5 lignes
MIN_CLASS = 10         # classe de la colonne à prédire : rare sous 10 lignes
SHOW = 8               # catégories citées au plus par colonne


def _values(counts: pd.Series, limit: int):
    rare = counts[counts < limit].sort_values(kind="stable")
    return rare, [{"value": str(k), "count": int(v)} for k, v in rare.head(SHOW).items()]


def check(df: pd.DataFrame, target: str | None, task: str | None, columns: list[str]) -> dict:
    """`columns` : colonnes catégorielles utilisables (ni ignorées d'office, ni texte libre)."""
    rows = df[df[target].notna()] if target and target in df.columns else df
    out = {"min_count": MIN_COUNT, "columns": [], "target": None}
    for c in columns:
        counts = rows[c].dropna().astype(str).str.strip().value_counts()
        if len(counts) < 2:
            continue
        rare, shown = _values(counts, MIN_COUNT)
        if rare.empty:
            continue
        n = int(rare.sum())
        out["columns"].append({"name": c, "n_categories": int(len(counts)), "n_rare": int(len(rare)),
                               "rows": n, "share": round(n / max(int(counts.sum()), 1), 4),
                               "categories": shown})
    out["columns"].sort(key=lambda x: -x["rows"])
    if target and target in rows.columns and task == "classification":
        counts = rows[target].astype(str).str.strip().value_counts()
        rare, shown = _values(counts, MIN_CLASS)
        if not rare.empty and len(counts) >= 2:
            out["target"] = {"min_count": MIN_CLASS, "classes": shown, "n_rare": int(len(rare))}
    return out
