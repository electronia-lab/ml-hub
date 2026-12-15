import { useState } from "react";
import { fmt } from "./api.js";
import { seriesColor, svgToPng } from "./exportPng.js";

// Graphiques de performance d'une version (champ « plots » de la fiche, calculé sur le jeu de test).
// SVG sans bibliothèque ; couleurs des séries dans styles.css (--s1… : ordre fixe, palette validée
// pour les daltonismes) ; le texte reste dans les encres neutres. Survol : valeur du point le plus proche.

const W = 360, H = 250, L = 46, B = 38, T = 10, R = 12;

function frame(xmin, xmax, ymin, ymax) {
  const x = (v) => L + ((v - xmin) / (xmax - xmin || 1)) * (W - L - R);
  const y = (v) => T + (1 - (v - ymin) / (ymax - ymin || 1)) * (H - T - B);
  const ticks = (a, b) => [0, 1, 2, 3, 4].map((i) => a + ((b - a) * i) / 4);
  return { x, y, xt: ticks(xmin, xmax), yt: ticks(ymin, ymax), xmin, xmax, ymin, ymax };
}

function Axes({ f, xlabel, ylabel }) {
  return (
    <g className="axes">
      {f.yt.map((v, i) => (
        <g key={`y${i}`}>
          <line x1={L} x2={W - R} y1={f.y(v)} y2={f.y(v)} className="grid" />
          <text x={L - 5} y={f.y(v) + 4} textAnchor="end">{fmt(v)}</text>
        </g>
      ))}
      {f.xt.map((v, i) => (
        <text key={`x${i}`} x={f.x(v)} y={H - B + 14} textAnchor="middle">{fmt(v)}</text>
      ))}
      <text x={(L + W - R) / 2} y={H - 6} textAnchor="middle" className="label">{xlabel}</text>
      <text x={12} y={(T + H - B) / 2} textAnchor="middle" className="label"
        transform={`rotate(-90 12 ${(T + H - B) / 2})`}>{ylabel}</text>
    </g>
  );
}

// Position de la souris dans le repère du SVG (le SVG est mis à l'échelle par le CSS).
const svgPoint = (e) => {
  const r = e.currentTarget.getBoundingClientRect();
  return [((e.clientX - r.left) / r.width) * W, ((e.clientY - r.top) / r.height) * H];
};

function Tip({ x, y, lines }) {
  const w = 8 + Math.max(...lines.map((l) => l.length)) * 5.6, h = 6 + lines.length * 13;
  const left = x + w + 10 > W ? x - w - 8 : x + 8, top = Math.max(T, Math.min(y - h - 6, H - B - h));
  return (
    <g className="tip" pointerEvents="none">
      <rect x={left} y={top} width={w} height={h} rx={4} />
      {lines.map((l, i) => <text key={i} x={left + 5} y={top + 14 + i * 13}>{l}</text>)}
    </g>
  );
}

// Courbes (ROC ou précision / rappel) : une par classe, avec repère et survol.
export function Curves({ curves, xlabel, ylabel, xname, yname, diagonal, baseline, aria }) {
  const [hover, setHover] = useState(null);
  const f = frame(0, 1, 0, 1);
  const move = (e) => {
    const [mx, my] = svgPoint(e);
    let best = null;
    curves.forEach((c, ci) => c.points.forEach(([px, py]) => {
      const d = (f.x(px) - mx) ** 2 + (f.y(py) - my) ** 2;
      if (!best || d < best.d) best = { d, ci, px, py };
    }));
    setHover(best && best.d < 900 ? best : null);
  };
  return (
    <svg className="perf-chart" viewBox={`0 0 ${W} ${H}`} role="img" aria-label={aria}
      onMouseMove={move} onMouseLeave={() => setHover(null)}>
      <Axes f={f} xlabel={xlabel} ylabel={ylabel} />
      {diagonal && <line x1={f.x(0)} y1={f.y(0)} x2={f.x(1)} y2={f.y(1)} className="ref" />}
      {baseline != null && <line x1={f.x(0)} x2={f.x(1)} y1={f.y(baseline)} y2={f.y(baseline)} className="ref" />}
      {curves.map((c, i) => (
        <path key={c.label} className={`series s${(i % 8) + 1}`}
          d={c.points.map(([px, py], j) => `${j ? "L" : "M"}${f.x(px).toFixed(1)},${f.y(py).toFixed(1)}`).join("")} />
      ))}
      {hover && (
        <>
          <circle cx={f.x(hover.px)} cy={f.y(hover.py)} r={4.5} className={`dot s${(hover.ci % 8) + 1}`} />
          <Tip x={f.x(hover.px)} y={f.y(hover.py)}
            lines={[curves[hover.ci].label, `${xname} ${fmt(hover.px)}`, `${yname} ${fmt(hover.py)}`]} />
        </>
      )}
    </svg>
  );
}

// Bouton d'export : dessine le SVG de la figure qui le contient en PNG (titre, modèle et version, légende).
export function PngButton({ title, subtitle, legend }) {
  const [error, setError] = useState(null);
  const click = (e) => {
    const svg = e.currentTarget.closest("figure")?.querySelector("svg");
    setError(null);
    if (svg) svgToPng(svg, title, subtitle, legend).catch((err) => setError(err.message));
  };
  return (
    <p className="png-export">
      <button type="button" className="ghost small" onClick={click} title={`Télécharger « ${title} » en image PNG`}>
        Télécharger (PNG)
      </button>
      {error && <span className="error"> {error}</span>}
    </p>
  );
}

const curveLegend = (curves, valueKey, valueLabel) =>
  curves.map((c, i) => ({ label: `${c.label} (${valueLabel} ${fmt(c[valueKey])})`, color: seriesColor(i) }));

export function Legend({ curves, valueKey, valueLabel }) {
  return (
    <p className="legend muted">
      {curves.map((c, i) => (
        <span key={c.label} className="item">
          <span className={`k s${(i % 8) + 1}`} />{c.label} ({valueLabel} {fmt(c[valueKey])})
        </span>
      ))}
    </p>
  );
}

function Scatter({ points, nPoints, subtitle }) {
  const [hover, setHover] = useState(null);
  const vals = points.flat();
  let lo = Math.min(...vals), hi = Math.max(...vals);
  const pad = (hi - lo) * 0.04 || 1;
  lo -= pad; hi += pad;
  const f = frame(lo, hi, lo, hi);
  const move = (e) => {
    const [mx, my] = svgPoint(e);
    let best = null;
    points.forEach(([a, b], i) => {
      const d = (f.x(a) - mx) ** 2 + (f.y(b) - my) ** 2;
      if (!best || d < best.d) best = { d, i };
    });
    setHover(best && best.d < 400 ? best.i : null);
  };
  const p = hover != null ? points[hover] : null;
  return (
    <figure>
      <svg className="perf-chart" viewBox={`0 0 ${W} ${H}`} role="img"
        aria-label="Valeurs prédites contre valeurs réelles sur le jeu de test"
        onMouseMove={move} onMouseLeave={() => setHover(null)}>
        <Axes f={f} xlabel="valeur réelle" ylabel="valeur prédite" />
        <line x1={f.x(lo)} y1={f.y(lo)} x2={f.x(hi)} y2={f.y(hi)} className="ref" />
        {points.map(([a, b], i) => <circle key={i} cx={f.x(a)} cy={f.y(b)} r={3} className="pt s1" />)}
        {p && (
          <>
            <circle cx={f.x(p[0])} cy={f.y(p[1])} r={5} className="dot s1" />
            <Tip x={f.x(p[0])} y={f.y(p[1])} lines={[`réel ${fmt(p[0])}`, `prédit ${fmt(p[1])}`, `erreur ${fmt(p[0] - p[1])}`]} />
          </>
        )}
      </svg>
      <figcaption className="muted">
        Prédit contre réel : un point sur la diagonale est une prédiction exacte
        {nPoints > points.length ? ` (${points.length} lignes tirées au hasard sur ${nPoints}).` : "."}
      </figcaption>
      <PngButton title="Prédit contre réel (jeu de test)" subtitle={subtitle} />
    </figure>
  );
}

function Residuals({ r, subtitle }) {
  const [hover, setHover] = useState(null);
  const { edges, counts } = r;
  const f = frame(edges[0], edges[edges.length - 1], 0, Math.max(...counts, 1));
  return (
    <figure>
      <svg className="perf-chart" viewBox={`0 0 ${W} ${H}`} role="img"
        aria-label="Répartition des erreurs (réel moins prédit) sur le jeu de test" onMouseLeave={() => setHover(null)}>
        <Axes f={f} xlabel="erreur (réel − prédit)" ylabel="lignes" />
        {counts.map((c, i) => {
          const x0 = f.x(edges[i]) + 1, x1 = f.x(edges[i + 1]) - 1, h = f.y(0) - f.y(c);
          return (
            <g key={i} onMouseEnter={() => setHover(i)}>
              <rect x={f.x(edges[i])} y={T} width={f.x(edges[i + 1]) - f.x(edges[i])} height={H - T - B} className="hit" />
              {c > 0 && <rect x={x0} y={f.y(c)} width={Math.max(0.5, x1 - x0)} height={h} rx={Math.min(2, h / 2)} className="hbar s1" />}
            </g>
          );
        })}
        {edges[0] < 0 && edges[edges.length - 1] > 0 && <line x1={f.x(0)} x2={f.x(0)} y1={T} y2={H - B} className="ref" />}
        {hover != null && (
          <Tip x={f.x((edges[hover] + edges[hover + 1]) / 2)} y={f.y(counts[hover])}
            lines={[`de ${fmt(edges[hover])} à ${fmt(edges[hover + 1])}`, `${counts[hover]} ligne${counts[hover] > 1 ? "s" : ""}`]} />
        )}
      </svg>
      <figcaption className="muted">
        Erreurs : centrées sur 0 (pointillés), le modèle ne se trompe pas plus dans un sens que dans l’autre
        (erreur moyenne {fmt(r.mean)}).
      </figcaption>
      <PngButton title="Répartition des erreurs (jeu de test)" subtitle={subtitle} />
    </figure>
  );
}

export default function Charts({ card }) {
  const pl = card.plots;
  if (!pl) {
    return card.task === "regression" || card.metrics?.roc_auc != null ? (
      <p className="muted">
        Courbes non disponibles : cette version a été entraînée avant leur ajout. Réentraîne-la pour les obtenir.
      </p>
    ) : null;
  }
  const subtitle = `${card.name} v${card.version}`;
  if (card.task === "regression") {
    return (
      <div className="perf-charts">
        <Scatter points={pl.scatter} nPoints={pl.n_points} subtitle={subtitle} />
        <Residuals r={pl.residuals} subtitle={subtitle} />
      </div>
    );
  }
  const several = pl.roc.length > 1;
  return (
    <>
      <div className="perf-charts">
        <figure>
          <Curves curves={pl.roc} xlabel="taux de fausses alertes" ylabel="taux de détection (rappel)"
            xname="fausses alertes" yname="détection" diagonal aria="Courbe ROC sur le jeu de test" />
          <figcaption className="muted">
            ROC : plus la courbe monte vite vers le coin en haut à gauche, mieux le modèle sépare
            {several ? " chaque classe des autres" : ` « ${pl.roc[0].label} » du reste`} ; la diagonale correspond au hasard.
          </figcaption>
          {several && <Legend curves={pl.roc} valueKey="auc" valueLabel="AUC" />}
          {!several && <p className="legend muted">AUC {fmt(pl.roc[0].auc)}</p>}
          <PngButton title="Courbe ROC (jeu de test)" subtitle={subtitle} legend={curveLegend(pl.roc, "auc", "AUC")} />
        </figure>
        <figure>
          <Curves curves={pl.pr} xlabel="rappel" ylabel="précision" xname="rappel" yname="précision"
            baseline={several ? null : pl.pr[0].base_rate} aria="Courbe précision rappel sur le jeu de test" />
          <figcaption className="muted">
            Précision / rappel : en repérant plus de cas (rappel), combien d’alertes restent justes (précision).
            {!several && " Les pointillés : la part de « " + pl.pr[0].label + " » dans le test (niveau du hasard)."}
          </figcaption>
          {several && <Legend curves={pl.pr} valueKey="average_precision" valueLabel="précision moyenne" />}
          {!several && <p className="legend muted">Précision moyenne {fmt(pl.pr[0].average_precision)}</p>}
          <PngButton title="Précision / rappel (jeu de test)" subtitle={subtitle}
            legend={curveLegend(pl.pr, "average_precision", "précision moyenne")} />
        </figure>
      </div>
      {pl.truncated && <p className="muted">Courbes des 8 premières classes seulement (sur {pl.n_classes}).</p>}
    </>
  );
}
