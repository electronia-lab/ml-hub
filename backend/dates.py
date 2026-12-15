"""Colonnes de dates : détection, lecture, et transformation en année / mois / jour de la semaine.

Une colonne de dates reste une seule colonne pour l'utilisateur (dans la fiche et à la prédiction) :
c'est le Pipeline qui la découpe, grâce à DateParts. Le même code sert donc à l'entraînement et à la
prédiction. Formats reconnus : 2024-03-15, 2024/03/15, 15/03/2024, 15-03-24, 15.03.2024, avec une heure
éventuelle. Pour 03/04/2024, l'ordre jour/mois est déduit des autres valeurs (jour d'abord par défaut).
"""
import re

import numpy as np
import pandas as pd
from sklearn.base import BaseEstimator, TransformerMixin

DATE_RE = re.compile(r"^\s*(\d{4}[-/]\d{1,2}[-/]\d{1,2}|\d{1,2}[-/.]\d{1,2}[-/.]\d{2,4})([ T]\d{1,2}:\d{2}.*)?\s*$")
_DMY = re.compile(r"^\s*(\d{1,2})[-/.](\d{1,2})[-/.]\d{2,4}")
PARTS = ("annee", "mois", "jour_semaine")
PARTS_LABEL = "année, mois et jour de la semaine"


def looks_like_date(s: pd.Series) -> bool:
    if pd.api.types.is_numeric_dtype(s) or pd.api.types.is_bool_dtype(s):
        return False
    sample = s.dropna().astype(str).head(200)
    if not len(sample) or not sample.map(lambda v: DATE_RE.match(v) is not None).all():
        return False
    return bool(parse(sample.to_numpy(), detect_dayfirst(sample)).notna().all())   # 31/02/2024 : pas une date


def detect_dayfirst(s: pd.Series) -> bool:
    """Pour les dates « 12/03/2024 » : jour d'abord, sauf si une valeur prouve le contraire (03/25/2024)."""
    firsts, seconds = [], []
    for v in s.dropna().astype(str):
        m = _DMY.match(v)
        if m:
            firsts.append(int(m.group(1))); seconds.append(int(m.group(2)))
    if any(x > 12 for x in seconds) and not any(x > 12 for x in firsts):
        return False
    return True


def parse(values, dayfirst: bool = True) -> pd.Series:
    """Texte → dates (NaT si vide ou illisible). Le format est reconnu valeur par valeur."""
    s = pd.Series(values, dtype=object)
    text = s.where(s.notna(), None).map(lambda v: None if v is None or str(v).strip() == "" else str(v).strip())
    iso = text.str.match(r"^\d{4}", na=False)
    out = pd.Series(pd.NaT, index=s.index, dtype="datetime64[ns]")
    if iso.any():
        out[iso] = pd.to_datetime(text[iso], errors="coerce", format="mixed")
    other = text.notna() & ~iso
    if other.any():
        out[other] = pd.to_datetime(text[other], errors="coerce", format="mixed", dayfirst=dayfirst)
    return out


def parse_one(v, dayfirst: bool = True):
    r = parse([v], dayfirst).iloc[0]
    return None if pd.isna(r) else r


class DateParts(BaseEstimator, TransformerMixin):
    """Remplace chaque colonne de dates par 3 nombres : année, mois (1-12), jour de la semaine (0 = lundi)."""

    def __init__(self, dayfirst=None):
        self.dayfirst = dayfirst   # {colonne: bool}

    def fit(self, X, y=None):
        X = pd.DataFrame(X)
        self.columns_ = list(X.columns)
        self.n_features_in_ = len(self.columns_)
        return self

    def transform(self, X):
        X = pd.DataFrame(X, columns=self.columns_)
        out = []
        for c in self.columns_:
            d = parse(X[c].to_numpy(), (self.dayfirst or {}).get(c, True))
            out += [d.dt.year, d.dt.month, d.dt.day_of_week]
        return np.column_stack([o.astype(float).to_numpy() for o in out]) if out else np.empty((len(X), 0))

    def get_feature_names_out(self, input_features=None):
        return np.array([f"{c}_{p}" for c in self.columns_ for p in PARTS], dtype=object)
