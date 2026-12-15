"""Rapport imprimable d'une version de modèle : page HTML autonome, à imprimer ou enregistrer en PDF.

Tout vient de la fiche (card.json) : rien n'est recalculé. Les fiches anciennes n'ont pas toutes les sections :
une section absente est simplement omise. Chaque texte de la fiche est échappé (noms de colonnes, valeurs).
"""
from html import escape

METRIC_LABELS = {
    "accuracy": "Exactitude (accuracy)", "balanced_accuracy": "Exactitude équilibrée", "precision": "Précision",
    "recall": "Rappel", "f1": "F1", "roc_auc": "AUC", "r2": "R²", "rmse": "RMSE (erreur type)",
    "mae": "MAE (erreur moyenne)", "majority_baseline": "Repère : toujours la classe la plus fréquente",
}
THRESHOLD_METHODS = {"manual": "fixé à la main", "f1": "meilleur équilibre précision / rappel",
                     "recall": "rappel minimum", "cost": "coût d'un cas raté"}


def num(x, digits=3) -> str:
    """Nombre à la française : 0,935 ; 12 345 ; « — » si absent."""
    if x is None:
        return "—"
    if isinstance(x, bool):
        return "oui" if x else "non"
    if isinstance(x, int) or (isinstance(x, float) and x.is_integer() and abs(x) >= 1000):
        return f"{int(x):,}".replace(",", " ")
    if isinstance(x, float):
        if abs(x) >= 1000:
            return f"{x:,.0f}".replace(",", " ")
        return f"{x:.{digits}g}".replace(".", ",") if abs(x) < 1 else f"{x:.{digits}f}".rstrip("0").rstrip(".").replace(".", ",")
    return escape(str(x))


def pct(x) -> str:
    return "—" if x is None else f"{x * 100:.0f}".replace(".", ",") + " %"


def e(x) -> str:
    return escape(str(x)) if x is not None else "—"


# Couleurs des séries (ordre fixe, palette validée pour les daltonismes) ; texte toujours en encre neutre.
SERIES = ["#257de0", "#f47230", "#00b894", "#f2a600", "#ee7fac", "#008a17", "#6a4ce2", "#ec4647"]
_W, _H, _L, _B, _T, _R = 360, 240, 44, 34, 10, 12


def _frame(xmin, xmax, ymin, ymax, xlabel, ylabel, aria):
    """Repère d'un graphique SVG : renvoie (début du SVG avec grille et axes, fonction x, fonction y)."""
    sx = lambda v: _L + (v - xmin) / ((xmax - xmin) or 1) * (_W - _L - _R)
    sy = lambda v: _T + (1 - (v - ymin) / ((ymax - ymin) or 1)) * (_H - _T - _B)
    out = [f'<svg class="chart" viewBox="0 0 {_W} {_H}" role="img" aria-label="{e(aria)}">']
    for i in range(5):
        vx, vy = xmin + (xmax - xmin) * i / 4, ymin + (ymax - ymin) * i / 4
        out.append(f'<line x1="{_L}" x2="{_W - _R}" y1="{sy(vy):.1f}" y2="{sy(vy):.1f}" class="grid"/>'
                   f'<text x="{_L - 5}" y="{sy(vy) + 4:.1f}" text-anchor="end">{num(vy)}</text>'
                   f'<text x="{sx(vx):.1f}" y="{_H - _B + 14}" text-anchor="middle">{num(vx)}</text>')
    out.append(f'<text x="{(_L + _W - _R) / 2}" y="{_H - 4}" text-anchor="middle">{e(xlabel)}</text>'
               f'<text x="12" y="{(_T + _H - _B) / 2}" text-anchor="middle" '
               f'transform="rotate(-90 12 {(_T + _H - _B) / 2})">{e(ylabel)}</text>')
    return out, sx, sy


def _curves_svg(curves, key, xlabel, ylabel, diagonal, aria) -> str:
    out, sx, sy = _frame(0, 1, 0, 1, xlabel, ylabel, aria)
    if diagonal:
        out.append(f'<line x1="{sx(0)}" y1="{sy(0)}" x2="{sx(1)}" y2="{sy(1)}" class="ref"/>')
    for i, c in enumerate(curves[:len(SERIES)]):
        d = "".join(f'{"L" if j else "M"}{sx(x):.1f},{sy(y):.1f}' for j, (x, y) in enumerate(c["points"]))
        out.append(f'<path d="{d}" fill="none" stroke="{SERIES[i]}" stroke-width="2"/>')
    out.append("</svg>")
    legend = " · ".join(f'<span class="key" style="background:{SERIES[i]}"></span>{e(c["label"])} '
                        f'({key[1]} {num(c[key[0]])})' for i, c in enumerate(curves[:len(SERIES)]))
    return "<figure>" + "".join(out) + f'<figcaption class="muted legend">{legend}</figcaption></figure>'


def plots_html(card: dict) -> str:
    """Graphiques de la fiche (`plots`), en SVG autonome. Vide pour un modèle antérieur."""
    pl = card.get("plots")
    if not pl:
        return ""
    if card.get("task") == "classification":
        html = "<h3>Courbes ROC et précision / rappel (jeu de test)</h3><div class=\"charts\">"
        html += _curves_svg(pl["roc"], ("auc", "AUC"), "taux de fausses alertes", "taux de détection (rappel)", True,
                            "Courbe ROC sur le jeu de test")
        html += _curves_svg(pl["pr"], ("average_precision", "précision moyenne"), "rappel", "précision", False,
                            "Courbe précision rappel sur le jeu de test")
        return html + "</div>"
    pts = pl["scatter"]
    if not pts:
        return ""
    lo = min(min(a, b) for a, b in pts)
    hi = max(max(a, b) for a, b in pts)
    out, sx, sy = _frame(lo, hi, lo, hi, "valeur réelle", "valeur prédite",
                         "Valeurs prédites contre valeurs réelles sur le jeu de test")
    out.append(f'<line x1="{sx(lo):.1f}" y1="{sy(lo):.1f}" x2="{sx(hi):.1f}" y2="{sy(hi):.1f}" class="ref"/>')
    out += [f'<circle cx="{sx(a):.1f}" cy="{sy(b):.1f}" r="3" fill="{SERIES[0]}" fill-opacity="0.55"/>' for a, b in pts]
    out.append("</svg>")
    r = pl["residuals"]
    edges, counts = r["edges"], r["counts"]
    h, hx, hy = _frame(edges[0], edges[-1], 0, max(counts) or 1, "erreur (réel − prédit)", "lignes",
                       "Répartition des erreurs sur le jeu de test")
    for a, b, c in zip(edges, edges[1:], counts):
        x0, x1 = hx(a) + 1, hx(b) - 1
        h.append(f'<rect x="{x0:.1f}" y="{hy(c):.1f}" width="{max(0.5, x1 - x0):.1f}" '
                 f'height="{hy(0) - hy(c):.1f}" fill="{SERIES[0]}"/>')
    h.append(f'<line x1="{hx(0):.1f}" x2="{hx(0):.1f}" y1="{_T}" y2="{_H - _B}" class="ref"/></svg>')
    sample = f"{num(len(pts))} lignes sur {num(pl.get('n_points'))}" if pl.get("n_points", 0) > len(pts) else "toutes les lignes"
    return ("<h3>Prédit contre réel et erreurs (jeu de test)</h3><div class=\"charts\">" + "".join(out) + "".join(h)
            + f'</div><p class="muted">Points sur la diagonale : prédiction exacte ({sample}). Erreurs centrées '
              f'sur 0 (trait) : pas de biais ; moyenne {num(r.get("mean"))}.</p>')


def _table(head, rows, cls="") -> str:
    h = "".join(f"<th>{c}</th>" for c in head)
    b = "".join("<tr>" + "".join(f"<td>{c}</td>" for c in r) + "</tr>" for r in rows)
    return f'<table class="{cls}"><thead><tr>{h}</tr></thead><tbody>{b}</tbody></table>'


def limits(card: dict) -> list[str]:
    """Points d'attention tirés de la fiche, en phrases simples."""
    out = []
    m = card.get("metrics") or {}
    n_test = card.get("n_test")
    if isinstance(n_test, int) and n_test < 100:
        out.append(f"Le jeu de test ne compte que {n_test} lignes : les scores peuvent varier sensiblement "
                   "avec d'autres données.")
    if card.get("task") == "classification" and m.get("accuracy") is not None and m.get("majority_baseline") is not None:
        gain = m["accuracy"] - m["majority_baseline"]
        if gain < 0.05:
            out.append(f"L'exactitude ({num(m['accuracy'])}) dépasse à peine le repère « toujours la classe la plus "
                       f"fréquente » ({num(m['majority_baseline'])}) : le modèle apporte peu.")
    if card.get("task") == "regression" and m.get("r2") is not None and m["r2"] < 0.5:
        out.append(f"R² de {num(m['r2'])} : le modèle explique moins de la moitié des variations de la cible.")
    for s in (card.get("leakage") or {}).get("suspects") or []:
        name = s.get("name") if isinstance(s, dict) else s
        out.append(f"La colonne « {e(name)} » donne presque la réponse à elle seule : vérifie qu'elle sera connue "
                   "au moment de prédire (sinon, fuite de données).")
    split = card.get("split") or {}
    if split.get("warning"):
        out.append(e(split["warning"]))
    if split.get("method") != "chronological":
        out.append("Découpage aléatoire : si les données évoluent dans le temps, le score peut être optimiste.")
    thr = card.get("threshold") or {}
    if thr.get("warning"):
        out.append(e(thr["warning"]))
    if not card.get("distribution"):
        out.append("Modèle antérieur à l'alerte de dérive : seuls les valeurs hors plage et les catégories inconnues "
                   "sont signalées à la prédiction.")
    if card.get("imported_from"):
        out.append("Modèle importé depuis un fichier zip : son origine n'a pas pu être vérifiée.")
    out.append("Les scores mesurent le modèle sur des données passées ; ils ne garantissent pas le résultat sur des "
               "données nouvelles, surtout si elles diffèrent de celles de l'entraînement.")
    return out


def render(card: dict) -> str:
    name, version = card.get("name", "?"), card.get("version", "?")
    task = card.get("task")
    m = card.get("metrics") or {}
    parts = []

    # Identité
    rows = [("Cible", e(card.get("target"))),
            ("Type de problème", "classification" if task == "classification" else "régression"),
            ("Algorithme", e(card.get("algorithm"))),
            ("Dataset", e(card.get("dataset"))),
            ("Lignes", f"{num(card.get('n_train'))} d'entraînement, {num(card.get('n_test'))} de test"),
            ("Créé le", e((card.get("created_at") or "").replace("T", " ")))]
    if card.get("promoted"):
        rows.append(("Statut", "version promue (proposée par défaut pour prédire)"))
    if card.get("retrained_from"):
        r = card["retrained_from"]
        rows.append(("Origine", f"réentraînement de la v{e(r.get('version'))} (dataset {e(r.get('dataset'))})"))
    if card.get("imported_from"):
        r = card["imported_from"]
        rows.append(("Origine", f"importé ({e(r.get('name'))} v{e(r.get('version'))})"))
    if card.get("balance_classes"):
        rows.append(("Pondération des classes", "oui"))
    parts.append("<h2>Identité</h2>" + _table(["", ""], rows, "kv"))

    # Résultats
    keys = [k for k in ("accuracy", "balanced_accuracy", "precision", "recall", "f1", "roc_auc", "r2", "rmse", "mae",
                        "majority_baseline") if k in m]
    html = "<h2>Résultats sur le jeu de test</h2>" + _table(["Mesure", "Valeur"],
                                                            [(METRIC_LABELS[k], num(m[k])) for k in keys], "kv")
    cm = m.get("confusion_matrix")
    if cm:
        labels = cm["labels"]
        html += "<h3>Matrice de confusion</h3><p class=\"muted\">Lignes : vraie classe ; colonnes : classe prédite.</p>"
        def cell(v, total):   # fond plus foncé quand la part de la vraie classe est grande
            share = v / total if total else 0
            ink = "#ffffff" if share > 0.55 else "#16222a"
            return f'<span class="cm" style="background:rgba(14,124,102,{share:.2f});color:{ink}">{num(v)}</span>'
        html += _table([""] + [e(l) for l in labels],
                       [[f"<strong>{e(l)}</strong>"] + [cell(v, sum(row)) for v in row]
                        for l, row in zip(labels, cm["values"])], "cmx")
    if m.get("per_class"):
        html += "<h3>Par classe</h3>" + _table(
            ["Classe", "Précision", "Rappel", "F1", "Exemples"],
            [(e(c["label"]), num(c["precision"]), num(c["recall"]), num(c["f1"]), num(c["support"]))
             for c in m["per_class"]])
    html += plots_html(card)
    parts.append(html)

    # Seuil
    thr = card.get("threshold")
    if thr:
        txt = (f"Le modèle répond « {e(thr.get('positive_class'))} » quand sa probabilité dépasse "
               f"<strong>{pct(thr.get('value'))}</strong> (au lieu de 50 %), objectif : "
               f"{THRESHOLD_METHODS.get(thr.get('method'), e(thr.get('method')))}.")
        cv = thr.get("cv") or {}
        if cv:
            txt += (f" En validation croisée sur l'entraînement : précision {num(cv.get('precision'))}, "
                    f"rappel {num(cv.get('recall'))}.")
        parts.append(f"<h2>Seuil de décision</h2><p>{txt}</p>")

    # Importance
    imp = card.get("feature_importance")
    if imp and imp.get("items"):
        top = max((i["mean"] for i in imp["items"]), default=0) or 1
        rows = [(e(i["name"]),
                 f'<span class="bar" style="width:{max(0.0, i["mean"]) / top * 100:.0f}%"></span>',
                 num(i["mean"]), num(i["std"])) for i in imp["items"]]
        parts.append("<h2>Importance des variables</h2>"
                     f"<p class=\"muted\">Baisse du score ({e(imp.get('scoring'))}) quand on mélange la colonne, "
                     f"{num(imp.get('n_repeats'))} essais sur {num(imp.get('n_rows'))} lignes de test.</p>"
                     + _table(["Colonne", "", "Baisse", "Écart-type"], rows, "imp"))

    # Comment le modèle a été choisi
    how = []
    auto = card.get("auto_selection")
    if auto:
        how.append(f"<h3>Choix automatique de l'algorithme</h3><p class=\"muted\">Validation croisée sur "
                   f"l'entraînement, {num(auto.get('cv'))} découpes, critère « {e(auto.get('scoring'))} ».</p>" + _table(
            ["Algorithme", "Score", "Écart-type"],
            [(f"<strong>{e(r['label'])} (retenu)</strong>" if r["algorithm"] == auto.get("chosen") else e(r["label"]),
              num(r["mean"]) if "mean" in r else f"écarté : {e(r.get('skipped'))}",
              num(r.get("std")) if "mean" in r else "") for r in auto.get("results", [])]))
    s = card.get("search")
    if s and s.get("method") == "optuna":
        how.append(f"<h3>Optimisation des paramètres (Optuna)</h3><p>{num(s.get('n_trials'))} essais × "
                   f"{num(s.get('cv'))} découpes, critère « {e(s.get('scoring'))} ». Score de départ (paramètres "
                   f"du formulaire) : {num(s.get('baseline_cv_mean'))} ; meilleur score en validation croisée : "
                   f"{num(s.get('cv_mean'))} (± {num(s.get('cv_std'))}) ; gain : +{num(s.get('gain'))}."
                   + (" Aucun essai n'a fait mieux : les paramètres de départ sont gardés." if s.get("kept_baseline")
                      else "") + "</p>")
    elif s:
        how.append(f"<h3>Recherche de paramètres</h3><p>{num(s.get('n_iter'))} combinaisons × {num(s.get('cv'))} "
                   f"découpes, critère « {e(s.get('scoring'))} ». Meilleur score en validation croisée : "
                   f"{num(s.get('cv_mean'))} (± {num(s.get('cv_std'))}).</p>")
    ens = card.get("ensemble")
    if ens:
        score = ["Accuracy", "F1"] if card.get("task") == "classification" else ["R²", "RMSE"]
        keys = ["accuracy", "f1"] if card.get("task") == "classification" else ["r2", "rmse"]
        how.append("<h3>Ensemble</h3><p class=\"muted\">"
                   + ("Moyenne des probabilités des membres (vote souple)." if ens.get("voting") == "soft"
                      else "Vote majoritaire des membres." if ens.get("voting") == "hard"
                      else "Moyenne des prédictions des membres.")
                   + " Score de chaque membre sur le même jeu de test, pour information.</p>" + _table(
            ["Membre", "Paramètres"] + score,
            [(e(m.get("label") or m.get("algorithm")),
              e(", ".join(f"{k} = {v}" for k, v in (m.get("params") or {}).items() if k != "random_state")) or "défaut",
              *[num(m.get(k)) for k in keys]) for m in ens.get("members", [])]))
    params = {k: v for k, v in (card.get("params") or {}).items() if k not in ("random_state", "members")}
    if params:
        how.append("<h3>Paramètres</h3>" + _table(["Paramètre", "Valeur"],
                                                   [(e(k), num(v) if v is not None else "aucune limite")
                                                    for k, v in params.items()], "kv"))
    split = card.get("split") or {}
    if split.get("method") == "chronological":
        tp, sp = split.get("train_period") or ["?", "?"], split.get("test_period") or ["?", "?"]
        how.append(f"<p>Découpage chronologique sur « {e(split.get('time_column'))} » : entraînement du "
                   f"{e(tp[0])} au {e(tp[1])}, test du {e(sp[0])} au {e(sp[1])}.</p>")
    elif card.get("test_size") is not None:
        how.append(f"<p>Découpage aléatoire : {pct(card['test_size'])} des lignes réservées au test.</p>")
    if how:
        parts.append("<h2>Comment le modèle a été construit</h2>" + "".join(how))

    # Données attendues
    feats = card.get("features") or []
    if feats:
        def desc(f):
            if f.get("type") == "numeric":
                return f"nombre, de {num(f.get('min'))} à {num(f.get('max'))} (médiane {num(f.get('median'))})"
            if f.get("type") == "date":
                return f"date, du {e(f.get('min'))} au {e(f.get('max'))}"
            if f.get("type") == "text":
                return f"texte libre, lu en mots-clés (ex. « {e((f.get('example') or '')[:80])} »)"
            vals = f.get("values") or []
            more = "" if f.get("values_complete", True) else "…"
            return f"catégorie : {', '.join(e(v) for v in vals[:12])}{'…' if len(vals) > 12 else more}"
        html = "<h2>Colonnes utilisées</h2>" + _table(["Colonne", "Valeurs vues à l'entraînement"],
                                                      [(e(f["name"]), desc(f)) for f in feats])
        ign = card.get("ignored_columns") or []
        if ign:
            html += "<h3>Colonnes ignorées</h3><ul>" + "".join(
                f"<li><strong>{e(i.get('name'))}</strong> : {e(i.get('reason'))}</li>" for i in ign) + "</ul>"
        parts.append(html)

    parts.append("<h2>Limites et points d'attention</h2><ul>" +
                 "".join(f"<li>{t}</li>" for t in limits(card)) + "</ul>")

    title = f"Rapport — {e(name)} v{e(version)}"
    return f"""<!DOCTYPE html>
<html lang="fr"><head><meta charset="utf-8"><title>{title}</title>
<style>
body {{ font: 14px/1.5 system-ui, -apple-system, "Segoe UI", sans-serif; color: #16222a; max-width: 820px;
       margin: 2rem auto; padding: 0 1rem; }}
h1 {{ font-size: 1.5rem; margin-bottom: 0.2rem; }} h2 {{ font-size: 1.15rem; margin-top: 1.6rem;
  border-bottom: 2px solid #0e7c66; padding-bottom: 0.2rem; }} h3 {{ font-size: 1rem; margin-bottom: 0.3rem; }}
table {{ border-collapse: collapse; margin: 0.4rem 0; }} th, td {{ border: 1px solid #c9d3d8; padding: 0.25rem 0.6rem;
  text-align: left; vertical-align: top; }} th {{ background: #e9eef0; }}
table.kv thead {{ display: none; }} table.kv td:first-child {{ color: #5b6b74; }}
table.imp td:nth-child(2) {{ width: 200px; }} .bar {{ display: inline-block; height: 0.7rem; background: #0e7c66;
  -webkit-print-color-adjust: exact; print-color-adjust: exact; }}
table.cmx td {{ padding: 0; }} .cm {{ display: block; padding: 0.25rem 0.6rem; text-align: center;
  -webkit-print-color-adjust: exact; print-color-adjust: exact; }}
.charts {{ display: flex; flex-wrap: wrap; gap: 1rem; }} figure {{ margin: 0; width: 360px; max-width: 100%; }} svg.chart {{ width: 360px; max-width: 100%; height: auto; }}
svg.chart text {{ font-size: 10px; fill: #5b6b74; }} svg.chart .grid {{ stroke: #e3e8eb; }}
svg.chart .ref {{ stroke: #5b6b74; stroke-dasharray: 4 3; }} svg.chart * {{ print-color-adjust: exact; }}
.legend .key {{ display: inline-block; width: 12px; height: 3px; vertical-align: middle; margin-right: 4px;
  print-color-adjust: exact; -webkit-print-color-adjust: exact; }}
.muted {{ color: #5b6b74; }} .noprint {{ margin: 1rem 0; }}
@media print {{ .noprint {{ display: none; }} body {{ margin: 0; }} h2 {{ break-after: avoid; }}
  table, li {{ break-inside: avoid; }} }}
</style></head><body>
<p class="noprint"><button onclick="window.print()">Imprimer ou enregistrer en PDF</button></p>
<h1>{title}</h1>
<p class="muted">Rapport généré par ML Hub à partir de la fiche du modèle.</p>
{"".join(parts)}
</body></html>"""
