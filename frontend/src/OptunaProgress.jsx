import { fmt, fmtParams, scoringLabel } from "./api.js";

// Avancement d'une optimisation Optuna en cours (champ `progress` du job).
export default function OptunaProgress({ p }) {
  if (!p || p.method !== "optuna") return null;
  const label = scoringLabel(p.scoring);
  const error = p.scoring?.startsWith("neg_");   // erreur : plus petit = meilleur
  const pct = p.n_trials ? Math.round((100 * p.trial) / p.n_trials) : 0;
  return (
    <div className="card optuna-progress" aria-live="polite">
      <header>
        <strong>
          {p.phase === "final" ? "Entraînement final avec les meilleurs paramètres…"
            : `Optimisation Optuna : essai ${p.trial} / ${p.n_trials}`}
        </strong>
        <span className="muted">{fmt(p.seconds)} s</span>
      </header>
      <div className="bar" role="progressbar" aria-valuemin={0} aria-valuemax={100} aria-valuenow={pct}>
        <i style={{ width: `${pct}%` }} />
      </div>
      <p className="muted">
        {label} en validation croisée : départ {fmt(p.baseline)}, meilleur {fmt(p.best)}
        {p.gain > 0 ? <> (<strong>{error ? "−" : "+"}{fmt(p.gain)}</strong>)</> : " (pas encore d’amélioration)"}.
      </p>
      <p className="muted">Meilleurs paramètres : {fmtParams(p.best_params) || "ceux du formulaire"}.</p>
    </div>
  );
}
