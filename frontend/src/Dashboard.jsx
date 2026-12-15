import { useEffect, useState } from "react";
import { api, fmt, METRIC_LABELS } from "./api.js";

// Tableau de bord : un modèle par ligne (sa version par défaut), avec score, évolution, dérive et planification.
const MAIN = { classification: "accuracy", regression: "r2" };
const day = (iso) => (iso ? iso.replace("T", " ").slice(0, 16) : "—");
const when = (t) => (t ? new Date(t * 1000).toLocaleString("fr-FR", { dateStyle: "short", timeStyle: "short" }) : "—");

function Spark({ values }) {
  const pts = values.filter((v) => typeof v === "number");
  if (pts.length < 2) return <span className="muted">—</span>;
  const W = 90, H = 24, lo = Math.min(...pts), hi = Math.max(...pts), span = hi - lo || 1;
  const xy = pts.map((v, i) => [(i / (pts.length - 1)) * (W - 4) + 2, H - 2 - ((v - lo) / span) * (H - 4)]);
  return (
    <svg className="spark" width={W} height={H} viewBox={`0 0 ${W} ${H}`} role="img"
      aria-label={`Scores des ${pts.length} versions, de ${fmt(pts[0])} à ${fmt(pts[pts.length - 1])}`}>
      <polyline points={xy.map((p) => p.join(",")).join(" ")} fill="none" stroke="currentColor" strokeWidth="1.5" />
      <circle cx={xy[xy.length - 1][0]} cy={xy[xy.length - 1][1]} r="2.5" fill="currentColor" />
    </svg>
  );
}

function summarize(cards, alerts, schedules) {
  const byName = {};
  for (const c of cards) (byName[c.name] ||= []).push(c);
  return Object.entries(byName).map(([name, versions]) => {
    versions.sort((a, b) => a.version - b.version);
    const shown = versions.find((v) => v.promoted) || versions[versions.length - 1];
    const metric = MAIN[shown.task];
    const score = (c) => c.metrics?.[metric];
    const prev = versions.filter((v) => v.version < shown.version && v.task === shown.task).pop();
    const own = alerts.filter((a) => a.model_name === name);
    const plans = schedules.filter((s) => s.model_name === name);
    const next = plans.filter((s) => s.enabled).map((s) => s.next_run_at).sort((a, b) => a - b)[0];
    const failed = plans.find((s) => s.last_status === "error" || ["error", "cancelled"].includes(s.last_job?.status));
    return {
      name, shown, metric, score: score(shown), delta: prev && typeof score(prev) === "number" ? score(shown) - score(prev) : null,
      series: versions.filter((v) => v.task === shown.task).map(score), count: versions.length,
      lastTrained: versions[versions.length - 1].created_at,
      drift: own.length ? { n: own.length, level: own.some((a) => a.level === "forte") ? "forte" : "modérée",
        cols: [...new Set(own.flatMap((a) => a.columns.map((c) => c.name)))] } : null,
      plans: plans.length, next, failed,
    };
  }).sort((a, b) => (!!b.drift - !!a.drift) || (!!b.failed - !!a.failed) || a.name.localeCompare(b.name));
}

export default function Dashboard({ refresh, onOpen }) {
  const [rows, setRows] = useState(null);
  const [error, setError] = useState("");
  const [partial, setPartial] = useState("");

  useEffect(() => {
    setError(""); setPartial("");
    const soft = (p, what) => p.catch((e) => { setPartial(`${what} indisponibles : ${e.message}`); return []; });
    Promise.all([api.models(), soft(api.allDriftAlerts(), "Alertes de dérive"), soft(api.allSchedules(), "Planifications")])
      .then(([cards, alerts, schedules]) => setRows(summarize(cards, alerts, schedules)))
      .catch((e) => setError(e.message));
  }, [refresh]);

  if (error) return <section><h2>Tableau de bord</h2><p className="error" role="alert">{error}</p></section>;
  if (!rows) return <section><h2>Tableau de bord</h2><p className="muted">Chargement…</p></section>;
  const drifting = rows.filter((r) => r.drift).length;
  const planned = rows.filter((r) => r.next).length;
  const next = rows.map((r) => r.next).filter(Boolean).sort((a, b) => a - b)[0];
  return (
    <section>
      <h2>Tableau de bord</h2>
      <div className="tiles">
        <div className="tile"><span className="muted">Modèles</span><strong>{rows.length}</strong>
          <small className="muted">{rows.reduce((s, r) => s + r.count, 0)} versions</small></div>
        <div className={drifting ? "tile warn-inline" : "tile"}><span className="muted">Avec une dérive à voir</span><strong>{drifting}</strong>
          <small className="muted">{drifting ? "alertes non vues" : "aucune alerte"}</small></div>
        <div className="tile"><span className="muted">Réentraînements planifiés</span><strong>{planned}</strong>
          <small className="muted">{next ? `prochain : ${when(next)}` : "aucun"}</small></div>
      </div>
      {partial && <p className="warn" role="status">{partial}</p>}
      {rows.length === 0 ? <p className="muted">Aucun modèle pour l’instant : entraîne-en un depuis « Entraîner ».</p> : (
        <div className="scroll">
          <table className="list dashboard">
            <thead>
              <tr><th>Modèle</th><th>Cible</th><th>Score</th><th>Évolution</th><th>Dernier entraînement</th>
                <th>Dérive</th><th>Prochain réentraînement</th></tr>
            </thead>
            <tbody>
              {rows.map((r) => (
                <tr key={r.name}>
                  <td>
                    <button className="link" onClick={() => onOpen(`${r.name}/${r.shown.version}`)}>{r.name} · v{r.shown.version}</button>
                    {r.shown.promoted && <span className="badge"> par défaut</span>}
                    <div className="muted small">{r.shown.algorithm} · {r.count} version{r.count > 1 ? "s" : ""}</div>
                  </td>
                  <td>{r.shown.target}<div className="muted small">{r.shown.task === "classification" ? "classification" : "régression"}</div></td>
                  <td>
                    {METRIC_LABELS[r.metric]} {fmt(r.score)}
                    {r.delta != null && Math.abs(r.delta) > 1e-9 && (
                      <div className={`small ${r.delta > 0 ? "up" : "err-inline"}`}
                        title="Écart avec la version précédente (jeux de test peut-être différents : voir l’historique dans la fiche)">
                        {r.delta > 0 ? "▲ +" : "▼ "}{fmt(r.delta)} / v précédente</div>
                    )}
                  </td>
                  <td><Spark values={r.series} /></td>
                  <td>{day(r.lastTrained)}</td>
                  <td>{r.drift
                    ? <span className="warn-inline" title={`Colonnes : ${r.drift.cols.join(", ")}`}>
                        ⚠ {r.drift.level} · {r.drift.n} alerte{r.drift.n > 1 ? "s" : ""}
                        <div className="small">{r.drift.cols.slice(0, 3).join(", ")}{r.drift.cols.length > 3 ? "…" : ""}</div></span>
                    : <span className="muted">—</span>}</td>
                  <td>{r.next ? when(r.next) : <span className="muted">{r.plans ? "suspendu" : "—"}</span>}
                    {r.failed && <div className="small err-inline">dernier passage en échec</div>}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      <p className="muted">
        Une ligne par modèle, montrée avec sa version par défaut (sinon la plus récente). Clique sur un nom pour
        ouvrir sa fiche : historique, alertes de dérive et planification y sont détaillés.
      </p>
    </section>
  );
}
