import { fmt } from "./api.js";

const pct = (v) => `${Math.round(v * 100)} %`;
const GOAL = {
  manual: () => "fixé à la main",
  f1: () => "pour le meilleur équilibre précision / rappel (F1)",
  recall: (t) => `pour ne rater qu’au plus ${pct(1 - t.min_recall)} des « ${t.positive_class} » (rappel minimum de ${pct(t.min_recall)})`,
  cost: (t) => `en comptant qu’un « ${t.positive_class} » raté coûte ${fmt(t.fn_cost)} fois plus qu’une fausse alerte`,
};

// Courbe précision / rappel selon le seuil (validation croisée sur l'entraînement), seuil retenu marqué.
function Curve({ t }) {
  const W = 420, H = 160, L = 34, B = 22, T = 8, R = 8;
  const x = (v) => L + v * (W - L - R);
  const y = (v) => T + (1 - v) * (H - T - B);
  const line = (key) => t.curve.filter((p) => p[key] != null)
    .map((p, i) => `${i ? "L" : "M"}${x(p.threshold).toFixed(1)},${y(p[key]).toFixed(1)}`).join("");
  return (
    <svg className="thr-curve" viewBox={`0 0 ${W} ${H}`} role="img"
      aria-label={`Précision et rappel selon le seuil ; seuil retenu ${fmt(t.value)}`}>
      {[0, 0.5, 1].map((v) => (
        <g key={v}>
          <line x1={L} x2={W - R} y1={y(v)} y2={y(v)} className="grid" />
          <text x={L - 6} y={y(v) + 4} textAnchor="end">{fmt(v)}</text>
          <text x={x(v)} y={H - 6} textAnchor="middle">{fmt(v)}</text>
        </g>
      ))}
      <line x1={x(0.5)} x2={x(0.5)} y1={T} y2={H - B} className="std" />
      <path d={line("precision")} className="prec" />
      <path d={line("recall")} className="rec" />
      <line x1={x(t.value)} x2={x(t.value)} y1={T} y2={H - B} className="chosen" />
    </svg>
  );
}

export default function Threshold({ t }) {
  if (!t) return null;
  const cv = t.cv, std = t.cv_at_default;
  return (
    <section className="threshold">
      <p>
        Le modèle répond « <strong>{t.positive_class}</strong> » dès que sa probabilité dépasse{" "}
        <strong>{pct(t.value)}</strong> (au lieu de 50 %), seuil choisi {GOAL[t.method]?.(t)}.
      </p>
      <p className="muted">
        Sur l’entraînement (validation croisée, {cv.n_folds} découpes, {cv.n_rows} lignes) : précision {fmt(cv.precision)},
        rappel {fmt(cv.recall)} ; avec 50 % : précision {fmt(std.precision)}, rappel {fmt(std.recall)}.
        Le jeu de test n’a pas servi à ce choix : ses résultats ci-dessus tiennent compte du seuil.
      </p>
      {t.warning && <p className="warn" role="status">{t.warning}</p>}
      <Curve t={t} />
      <p className="legend muted">
        <span className="k prec" /> précision (part de vraies alertes) · <span className="k rec" /> rappel (part des « {t.positive_class} » repérés) ·
        trait plein : seuil retenu · pointillés : 50 %
      </p>
    </section>
  );
}
