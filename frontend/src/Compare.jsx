import { useEffect, useMemo, useState } from "react";
import { api } from "./api.js";
import CrossVal from "./CrossVal.jsx";

export const SPECS = {
  classification: [
    { key: "accuracy", label: "Accuracy", better: "max", unit01: true, hint: "Part de prédictions correctes." },
    { key: "balanced_accuracy", label: "Accuracy équilibrée", better: "max", unit01: true, hint: "Moyenne du rappel de chaque classe : ne se laisse pas tromper par une classe majoritaire." },
    { key: "precision", label: "Précision", better: "max", unit01: true, hint: "Parmi les « oui » annoncés, part qui l'est vraiment (moyenne pondérée)." },
    { key: "recall", label: "Rappel", better: "max", unit01: true, hint: "Parmi les vrais « oui », part retrouvée (moyenne pondérée)." },
    { key: "f1", label: "F1", better: "max", unit01: true, hint: "Compromis entre précision et rappel." },
    { key: "roc_auc", label: "AUC", better: "max", unit01: true, hint: "Capacité à classer les cas dans le bon ordre : 0,5 = hasard, 1 = parfait." },
    { key: "train_seconds", label: "Temps", better: "min", unit: " s", hint: "Durée de l'entraînement." },
  ],
  regression: [
    { key: "r2", label: "R²", better: "max", hint: "Part de la variation expliquée : 1 = parfait, 0 = pas mieux que la moyenne." },
    { key: "rmse", label: "RMSE", better: "min", hint: "Erreur moyenne en unités de la cible, pénalise les grosses erreurs." },
    { key: "mae", label: "MAE", better: "min", hint: "Erreur absolue moyenne, en unités de la cible." },
    { key: "train_seconds", label: "Temps", better: "min", unit: " s", hint: "Durée de l'entraînement." },
  ],
};

const id = (c) => `${c.name}/${c.version}`;
export const valueOf = (c, k) => {
  const v = k === "train_seconds" ? c.train_seconds : c.metrics?.[k];
  return typeof v === "number" ? v : null;
};
const show = (v, spec) =>
  v == null ? "—" : v.toLocaleString("fr-FR", { maximumFractionDigits: Math.abs(v) >= 100 ? 0 : 3 }) + (spec.unit || "");

function Bars({ spec, rows, best, baseline }) {
  const vals = rows.map((r) => valueOf(r, spec.key)).filter((v) => v != null);
  if (!vals.length) return null;
  const max = Math.max(...vals.map(Math.abs));
  // Une valeur négative (R² pire que la moyenne) donne une barre vide, pas une barre « positive ».
  const width = (v) => (spec.unit01 ? Math.max(0, Math.min(1, v)) : max ? Math.max(0, v) / max : 0) * 100;
  const ordered = [...rows].sort((a, b) => {
    const x = valueOf(a, spec.key), y = valueOf(b, spec.key);
    if (x == null) return 1;
    if (y == null) return -1;
    return spec.better === "max" ? y - x : x - y;
  });
  return (
    <figure className="bars">
      <figcaption title={spec.hint}>{spec.label}</figcaption>
      <ul>
        {ordered.map((c) => {
          const v = valueOf(c, spec.key);
          return (
            <li key={id(c)}>
              <span className="who">{c.name} v{c.version}</span>
              <div className="track">
                {v != null && <i className={v === best ? "top" : ""} style={{ width: `${width(v)}%` }} />}
                {baseline != null && <b style={{ left: `${baseline * 100}%` }} title="Classe majoritaire" />}
              </div>
              <span className="num">{show(v, spec)}</span>
            </li>
          );
        })}
      </ul>
      {baseline != null && <p className="muted">Trait vertical : score d'un modèle qui répond toujours la classe la plus fréquente ({show(baseline, spec)}).</p>}
    </figure>
  );
}

export default function Compare({ refresh }) {
  const [cards, setCards] = useState(null);
  const [error, setError] = useState("");
  const [group, setGroup] = useState("");
  const [picked, setPicked] = useState(new Set());
  const [sort, setSort] = useState(null);

  useEffect(() => { api.models().then(setCards).catch((e) => setError(e.message)); }, [refresh]);

  const groups = useMemo(() => {
    const m = new Map();
    (cards || []).forEach((c) => {
      const k = `${c.task}|${c.target}`;
      m.set(k, [...(m.get(k) || []), c]);
    });
    return [...m.entries()].sort((a, b) => b[1].length - a[1].length);
  }, [cards]);

  useEffect(() => {
    if (groups.length && !groups.some(([k]) => k === group)) setGroup(groups[0][0]);
  }, [groups]);

  const members = groups.find(([k]) => k === group)?.[1] ?? [];
  useEffect(() => { setPicked(new Set(members.map(id))); setSort(null); }, [group, cards]);

  if (error) return <p className="error" role="alert">{error}</p>;
  if (!cards) return <p className="muted">Chargement…</p>;
  if (!cards.length)
    return <section><h2>Comparer</h2><p>Aucun modèle pour l’instant. Entraîne-en au moins deux sur la même cible.</p></section>;

  const specs = SPECS[members[0]?.task] || [];
  const rows = members.filter((c) => picked.has(id(c)));
  const sortSpec = specs.find((s) => s.key === sort?.key) || specs[0];
  const dir = sort?.dir ?? (sortSpec?.better === "max" ? "desc" : "asc");
  const sorted = [...rows].sort((a, b) => {
    const x = valueOf(a, sortSpec.key), y = valueOf(b, sortSpec.key);
    if (x == null) return 1;
    if (y == null) return -1;
    return dir === "asc" ? x - y : y - x;
  });
  const best = Object.fromEntries(specs.map((s) => {
    const v = rows.map((r) => valueOf(r, s.key)).filter((x) => x != null);
    return [s.key, v.length > 1 ? (s.better === "max" ? Math.max(...v) : Math.min(...v)) : null];
  }));
  const baselines = rows.map((r) => r.metrics?.majority_baseline).filter((x) => x != null);
  const baseline = baselines.length ? Math.max(...baselines) : null;
  const comparable =
    new Set(rows.map((c) => c.dataset)).size <= 1 && new Set(rows.map((c) => c.test_size)).size <= 1;

  const toggleSort = (s) =>
    setSort(sort?.key === s.key
      ? { key: s.key, dir: dir === "asc" ? "desc" : "asc" }
      : { key: s.key, dir: s.better === "max" ? "desc" : "asc" });
  const toggle = (c) => {
    const next = new Set(picked);
    next.has(id(c)) ? next.delete(id(c)) : next.add(id(c));
    setPicked(next);
  };

  return (
    <section>
      <h2>Comparer les modèles</h2>
      <label>
        <span>Cible à comparer (on ne compare que des modèles qui prédisent la même chose)</span>
        <select value={group} onChange={(e) => setGroup(e.target.value)}>
          {groups.map(([k, list]) => (
            <option key={k} value={k}>
              {list[0].task === "classification" ? "Classification" : "Régression"} · {list[0].target} ({list.length} modèle{list.length > 1 ? "s" : ""})
            </option>
          ))}
        </select>
      </label>

      {members.length < 2 && <p className="muted">Entraîne au moins deux modèles sur cette cible pour les comparer.</p>}
      {!comparable && (
        <p className="warn" role="status">
          Ces modèles n’ont pas été entraînés sur le même dataset ou avec la même part de test : la comparaison reste indicative.
        </p>
      )}

      <div className="scroll">
        <table className="cmp">
          <thead>
            <tr>
              <th><span className="sr">Inclure</span></th>
              <th>Modèle</th>
              <th>Algorithme</th>
              {specs.map((s) => (
                <th key={s.key} title={s.hint} aria-sort={sortSpec.key === s.key ? (dir === "asc" ? "ascending" : "descending") : "none"}>
                  <button className="link head" onClick={() => toggleSort(s)}>
                    {s.label}{sortSpec.key === s.key ? (dir === "asc" ? " ▲" : " ▼") : ""}
                  </button>
                </th>
              ))}
              <th>Test</th>
            </tr>
          </thead>
          <tbody>
            {[...sorted, ...members.filter((c) => !picked.has(id(c)))].map((c) => {
              const on = picked.has(id(c));
              return (
                <tr key={id(c)} className={on ? "" : "off"}>
                  <td><input type="checkbox" checked={on} onChange={() => toggle(c)} aria-label={`Inclure ${c.name} v${c.version}`} /></td>
                  <td>{c.name} · v{c.version}</td>
                  <td>{c.algorithm}</td>
                  {specs.map((s) => {
                    const v = valueOf(c, s.key);
                    const isBest = on && v != null && v === best[s.key];
                    return <td key={s.key} className={isBest ? "best num" : "num"} title={isBest ? "Meilleur" : undefined}>{show(v, s)}{isBest ? " ★" : ""}</td>;
                  })}
                  <td className="num">{c.n_test} lignes</td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
      <p className="muted">★ = meilleure valeur parmi les modèles cochés. Clique sur un en-tête pour trier ; survole-le pour une explication.</p>

      {rows.length > 0 && <CrossVal models={rows} task={members[0]?.task} />}

      {rows.length > 0 && (
        <div className="bars-grid">
          {specs.map((s) => (
            <Bars key={s.key} spec={s} rows={rows} best={best[s.key]} baseline={s.key === "accuracy" ? baseline : null} />
          ))}
        </div>
      )}
    </section>
  );
}
