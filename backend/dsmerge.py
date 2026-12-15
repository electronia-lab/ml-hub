"""Fusion de deux datasets par horodatage (pandas.merge_asof).

Cas typique : deux flux d'un même robot enregistrés séparément (IMU et articulations), chacun avec sa colonne de
temps. Chaque ligne du dataset de gauche reçoit la ligne de droite la plus proche dans le temps, si l'écart ne
dépasse pas la tolérance ; sinon les colonnes de droite restent vides. Le résultat est un nouveau dataset CSV,
les deux datasets d'origine ne sont pas modifiés.
"""
import io
from typing import Optional

import pandas as pd

import storage

# colonnes de temps reconnues sans précision, dans cet ordre (`ts` et `at` : exports du module temps réel)
TIME_COLUMNS = ("timestamp", "ts", "time", "temps", "t", "at", "date", "datetime")
DIRECTIONS = ("nearest", "backward", "forward")
UNITS = ("auto", "s", "ms", "us", "ns")
_UNIT_SECONDS = {"s": 1.0, "ms": 1e-3, "us": 1e-6, "ns": 1e-9}
MAX_TOLERANCE_MS = 3_600_000        # une heure
_KEY = "__mlhub_merge_key__"


def _time_column(df: pd.DataFrame, wanted: Optional[str], side: str, ds_id: str) -> str:
    if wanted:
        if wanted not in df.columns:
            raise ValueError(f"Colonne de temps « {wanted} » absente du dataset {side} ({ds_id}).")
        return wanted
    lower = {str(c).lower(): c for c in df.columns}
    for name in TIME_COLUMNS:
        if name in lower:
            return lower[name]
    raise ValueError(f"Aucune colonne de temps reconnue dans le dataset {side} ({ds_id}) : "
                     f"indique-la (attendu par exemple {', '.join(TIME_COLUMNS[:4])}).")


def _seconds(s: pd.Series, unit: str, label: str) -> tuple[pd.Series, str]:
    """Horodatage converti en secondes (float). Renvoie aussi sa nature : « number » ou « date »."""
    if pd.api.types.is_bool_dtype(s):
        raise ValueError(f"La colonne de temps {label} n'est ni un nombre ni une date.")
    if pd.api.types.is_numeric_dtype(s):
        v = s.astype(float)
        if unit == "auto":
            # même règle que l'ingestion temps réel : au-delà de 1e11, ce sont des millisecondes
            med = v.abs().median()
            unit = "ms" if pd.notna(med) and med > 1e11 else "s"
        return v * _UNIT_SECONDS[unit], "number"
    d = pd.to_datetime(s, errors="coerce", utc=True, format="mixed")
    if d.notna().sum() == 0:
        raise ValueError(f"La colonne de temps {label} n'est ni un nombre ni une date.")
    # nanosecondes depuis 1970 (UTC) → secondes ; les valeurs illisibles restent vides
    return d.dt.tz_localize(None).astype("datetime64[ns]").astype("int64").where(d.notna()) / 1e9, "date"


def _range(v: pd.Series, kind: str) -> str:
    lo, hi = v.min(), v.max()
    if kind == "date":
        fmt = lambda x: pd.Timestamp(x, unit="s").isoformat(timespec="milliseconds")   # noqa: E731
    else:
        fmt = lambda x: f"{x:g} s"   # noqa: E731
    return f"{fmt(lo)} → {fmt(hi)}"


def _auto_name(left: str, right: str) -> str:
    """« duck-imu » + « duck-joints » → « duck-imu-joints » (préfixe commun écrit une fois)."""
    a, b = left.split("-"), right.split("-")
    n = 0
    while n < min(len(a), len(b)) - 1 and a[n] == b[n]:
        n += 1
    return f"{left}-{'-'.join(b[n:])}" if n else f"{left}-{right}"


def merge_by_timestamp(left_id: str, right_id: str, tolerance_ms: float = 5.0,
                       left_on: Optional[str] = None, right_on: Optional[str] = None,
                       direction: str = "nearest", unit: str = "auto", name: Optional[str] = None) -> dict:
    if storage.slug(left_id) == storage.slug(right_id):
        raise ValueError("Choisis deux datasets différents.")
    if direction not in DIRECTIONS:
        raise ValueError(f"Sens inconnu : {direction} (attendu : {', '.join(DIRECTIONS)}).")
    if unit not in UNITS:
        raise ValueError(f"Unité inconnue : {unit} (attendu : {', '.join(UNITS)}).")
    if not (0 <= tolerance_ms <= MAX_TOLERANCE_MS):
        raise ValueError(f"Tolérance invalide : entre 0 et {MAX_TOLERANCE_MS} ms.")

    left, right = storage.load_dataset(left_id), storage.load_dataset(right_id)
    lt = _time_column(left, left_on, "de gauche", left_id)
    rt = _time_column(right, right_on, "de droite", right_id)
    lkey, lkind = _seconds(left[lt], unit, f"« {lt} » ({left_id})")
    rkey, rkind = _seconds(right[rt], unit, f"« {rt} » ({right_id})")
    if lkind != rkind:
        raise ValueError(f"Colonnes de temps incompatibles : « {lt} » ({left_id}) est "
                         f"{'un nombre' if lkind == 'number' else 'une date'}, « {rt} » ({right_id}) "
                         f"{'un nombre' if rkind == 'number' else 'une date'}.")

    # Colonnes présentes des deux côtés : suffixes _x (gauche) et _y (droite). La colonne de temps de gauche,
    # qui sert de référence au résultat, garde son nom quand les deux colonnes de temps portent le même.
    common = set(left.columns) & set(right.columns)
    lren = {c: f"{c}_x" for c in common if not (c == lt and c == rt)}
    rren = {c: f"{c}_y" for c in common}
    out_cols = [lren.get(c, c) for c in left.columns] + [rren.get(c, c) for c in right.columns]
    dup = sorted({c for c in out_cols if out_cols.count(c) > 1})
    if dup:
        raise ValueError(f"Colonnes en double après fusion : {', '.join(dup)}. Renomme-les dans un des datasets.")

    l = left.rename(columns=lren).assign(**{_KEY: lkey})
    r = right.rename(columns=rren).assign(**{_KEY: rkey})
    l_missing, r_missing = int(l[_KEY].isna().sum()), int(r[_KEY].isna().sum())
    l = l[l[_KEY].notna()].sort_values(_KEY, kind="stable")
    r = r[r[_KEY].notna()].sort_values(_KEY, kind="stable")
    if l.empty or r.empty:
        raise ValueError("Aucun horodatage lisible dans " + (f"le dataset {left_id}." if l.empty else
                                                              f"le dataset {right_id}."))

    tol = float(tolerance_ms) / 1000.0
    # repère des lignes de droite retenues, pour compter les correspondances sans dépendre des valeurs vides
    r = r.assign(__mlhub_hit__=True)
    merged = pd.merge_asof(l, r, on=_KEY, direction=direction, tolerance=tol, allow_exact_matches=True)
    n_matched = int(merged["__mlhub_hit__"].notna().sum())
    if n_matched == 0:
        raise ValueError(
            f"Aucune ligne de {left_id} ne trouve de correspondance dans {right_id} à {tolerance_ms:g} ms près. "
            f"Plages de temps : {left_id} {_range(l[_KEY], lkind)} ; {right_id} {_range(r[_KEY], rkind)}. "
            "Les enregistrements ne se chevauchent pas, ou la tolérance est trop faible.")
    merged = merged.drop(columns=[_KEY, "__mlhub_hit__"])

    buf = io.StringIO()
    merged.to_csv(buf, index=False)
    base = name.strip() if name and name.strip() else _auto_name(storage.slug(left_id), storage.slug(right_id))
    ds_id = storage.save_dataset(f"{base}.csv", buf.getvalue().encode("utf-8"))
    return {
        "id": ds_id, "n_rows": len(merged), "n_matched": n_matched, "n_unmatched": len(merged) - n_matched,
        "dropped_rows": {"left": l_missing, "right": r_missing},
        "left_on": lt, "right_on": rt, "tolerance_ms": float(tolerance_ms), "direction": direction,
        "columns": list(merged.columns),
    }
