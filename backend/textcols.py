"""Colonnes de texte libre (commentaires, descriptions) transformées en mots-clés.

Une colonne de texte libre est écartée d'office (comme un identifiant) ; l'utilisateur peut la cocher pour
l'utiliser (`text_columns`). Elle passe alors par TF-IDF : chaque mot fréquent devient une colonne dont la
valeur dit combien il pèse dans la ligne (les mots présents partout pèsent peu). Le vocabulaire est appris
sur la partie entraînement seulement, comme le reste du préprocessing.
"""
import re

import numpy as np
import pandas as pd
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import FunctionTransformer

MAX_TERMS = 500          # mots gardés par colonne (les plus fréquents)
_WORD = re.compile(r"\w{2,}", re.UNICODE)


def looks_like_text(s: pd.Series) -> bool:
    """Texte libre : au moins la moitié des valeurs remplies comptent plusieurs mots."""
    v = s.dropna().astype(str)
    if v.empty or pd.api.types.is_numeric_dtype(s):
        return False
    words = v.head(2000).map(lambda t: len(_WORD.findall(t)))
    return float((words >= 2).mean()) >= 0.5


def as_strings(X) -> np.ndarray:
    """Tableau d'une colonne → textes à plat (vide pour une case vide)."""
    a = np.asarray(X, dtype=object).ravel()
    return np.array(["" if v is None or (isinstance(v, float) and np.isnan(v)) else str(v) for v in a], dtype=object)


def branch() -> Pipeline:
    return Pipeline([
        ("flat", FunctionTransformer(as_strings, validate=False)),
        ("tfidf", TfidfVectorizer(max_features=MAX_TERMS, strip_accents="unicode", lowercase=True,
                                  token_pattern=r"(?u)\b\w\w+\b", sublinear_tf=True)),
    ])


def validate(df: pd.DataFrame, target: str, exclude: list[str], text_cols: list[str]):
    for c in text_cols:
        if c not in df.columns:
            raise ValueError(f"Colonne de texte « {c} » absente du dataset.")
        if c == target:
            raise ValueError("La colonne à prédire ne peut pas être utilisée comme texte.")
        if c in exclude:
            raise ValueError(f"La colonne « {c} » est à la fois exclue et utilisée comme texte : choisis.")
        if pd.api.types.is_numeric_dtype(df[c]) and not pd.api.types.is_bool_dtype(df[c]):
            raise ValueError(f"La colonne « {c} » contient des nombres : elle ne peut pas être lue comme du texte.")
        if not df[c].dropna().astype(str).str.contains(r"\w\w", regex=True).any():
            raise ValueError(f"La colonne « {c} » ne contient aucun mot : rien à en tirer.")
