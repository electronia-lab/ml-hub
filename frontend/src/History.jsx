import { useEffect, useState } from "react";
import { api, fmt, METRIC_LABELS } from "./api.js";

// Historique des performances : une ligne (et un point) par version, dans l'ordre de création.
export default function History({ name, current, refresh, onOpen, onCompare }) {
  const [h, setH] = useState(null);
  const [error, setError] = useState("");

  useEffect(() => {
    setError("");
    api.history(name).then(setH).catch((e) => { setH(null); setError(e.message); });
  }, [name, refresh]);

  if (error) return <p className="error" role="alert">Historique indisponible : {error}</p>;
  if (!h || h.versions.length < 2) return null;

  const label = METRIC_LABELS[h.metric] || h.metric;
  const others = [...new Set(h.versions.flatMap((v) => Object.keys(v.metrics)))].filter((k) => k !== h.metric);
  return (
    <details className="history" open>
      <summary>Historique des versions ({h.versions.length})</summary>
      {h.metric && <Chart h={h} current={current} label={label} />}
      <p className={h.comparable ? "muted" : "warn"}>{h.note}</p>
      <div className="scroll">
        <table>
          <thead>
            <tr>
              <th>Version</th><th>Créée le</th><th>Algorithme</th><th>Dataset</th><th>Lignes (entr. / test)</th>
              {h.metric && <th>{label}</th>}
              {others.map((k) => <th key={k}>{METRIC_LABELS[k] || k}</th>)}
            </tr>
          </thead>
          <tbody>
            {h.versions.map((v) => (
              <tr key={v.version} className={v.version === current ? "sel" : ""}>
                <td>
                  <button className="link" onClick={() => onOpen(`${h.name}/${v.version}`)}>v{v.version}</button>
                  {v.promoted && <span className="badge"> par défaut</span>}
                  {v.version === h.best_version && <span className="badge"> meilleur score</span>}
                  {onCompare && v.version !== current && (
                    <button className="link small-link" onClick={() => onCompare(`${h.name}/${v.version}`)}
                      title={`Comparer v${current} et v${v.version} côte à côte`}>comparer</button>
                  )}
                </td>
                <td>{v.created_at.replace("T", " ")}</td>
                <td>{v.algorithm}</td>
                <td>{v.dataset ?? "—"}{v.retrained_from != null && <span className="muted"> (réentraînement de la v{v.retrained_from})</span>}</td>
                <td>{v.n_train ?? "—"} / {v.n_test ?? "—"}</td>
                {h.metric && <td><strong>{fmt(v.score)}</strong></td>}
                {others.map((k) => <td key={k}>{fmt(v.metrics[k])}</td>)}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </details>
  );
}

// Courbe du score principal : versions espacées régulièrement, dans l'ordre de création.
function Chart({ h, current, label }) {
  const pts = h.versions.filter((v) => typeof v.score === "number");
  if (pts.length < 2) return null;
  const W = 640, H = 200, L = 64, R = 40, T = 14, B = 44;
  const scores = pts.map((v) => v.score);
  let lo = Math.min(...scores), hi = Math.max(...scores);
  const pad = Math.max((hi - lo) * 0.15, 0.01);
  lo -= pad; hi += pad;
  const x = (i) => L + (pts.length === 1 ? 0 : (i * (W - L - R)) / (pts.length - 1));
  const y = (s) => T + ((hi - s) * (H - T - B)) / (hi - lo);
  const ticks = [lo + pad, (lo + hi) / 2, hi - pad];
  return (
    <svg className="history-chart" viewBox={`0 0 ${W} ${H}`} role="img"
      aria-label={`${label} de chaque version, de la plus ancienne à la plus récente`}>
      {ticks.map((t, i) => (
        <g key={i}>
          <line x1={L} x2={W - R} y1={y(t)} y2={y(t)} className="grid" />
          <text x={L - 6} y={y(t) + 4} textAnchor="end" className="axis">{fmt(t)}</text>
        </g>
      ))}
      <polyline points={pts.map((v, i) => `${x(i)},${y(v.score)}`).join(" ")} className="line" />
      {pts.map((v, i) => (
        <g key={v.version}>
          <circle cx={x(i)} cy={y(v.score)} r={v.version === current ? 6 : 4}
            className={v.version === h.best_version ? "dot best" : "dot"}>
            <title>v{v.version} · {v.algorithm} · {label} {fmt(v.score)} · {v.created_at.replace("T", " ")}</title>
          </circle>
          <text x={x(i)} y={H - B + 18} textAnchor="middle" className="axis">v{v.version}</text>
          <text x={x(i)} y={H - B + 33} textAnchor="middle" className="axis small">{v.created_at.slice(0, 10)}</text>
        </g>
      ))}
    </svg>
  );
}
