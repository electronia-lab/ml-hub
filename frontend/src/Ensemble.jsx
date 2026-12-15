import { useEffect, useMemo, useState } from "react";
import { api, fmt } from "./api.js";

// Créer un ensemble : combiner cette version avec d'autres versions entraînées sur les mêmes données
// (même dataset, cible et découpage) et / ou d'autres algorithmes avec leurs réglages par défaut.
// L'ensemble est entraîné sur les mêmes lignes que cette version et mesuré sur le même jeu de test.
const MAX = 8;
const sameSplit = (a, b) =>
  (a.split?.method || "random") === (b.split?.method || "random") && a.split?.time_column === b.split?.time_column
  && Math.abs((a.test_size ?? 0.2) - (b.test_size ?? 0.2)) < 1e-9;
const testScore = (c) => (c.task === "classification" ? `accuracy ${fmt(c.metrics.accuracy)}` : `R² ${fmt(c.metrics.r2)}`);

export default function Ensemble({ card, cards, onDone }) {
  const [open, setOpen] = useState(false);
  const [algos, setAlgos] = useState([]);
  const [picked, setPicked] = useState(new Set());
  const [name, setName] = useState("");
  const [status, setStatus] = useState("");
  const [jobId, setJobId] = useState(null);
  const [error, setError] = useState("");

  const versions = useMemo(() => cards.filter((c) =>
    c.algorithm !== "ensemble" && c.dataset === card.dataset && c.target === card.target && c.task === card.task
    && sameSplit(c, card)), [cards, card]);
  // Classement de la sélection automatique (validation croisée sur l'entraînement), s'il existe.
  const ranking = useMemo(() => Object.fromEntries((card.auto_selection?.results || [])
    .filter((r) => r.mean != null).map((r, i) => [r.algorithm, { rank: i + 1, mean: r.mean }])), [card]);

  useEffect(() => { setOpen(false); setError(""); }, [card.name, card.version]);
  useEffect(() => {
    if (!open) return;
    setName(`${card.name}-ensemble`);
    api.algorithms(card.task).then((list) => {
      const sorted = [...list].sort((a, b) => (ranking[a.id]?.rank ?? 99) - (ranking[b.id]?.rank ?? 99));
      setAlgos(sorted);
      // Par défaut : cette version, puis les mieux classés de la sélection automatique (3 membres en tout).
      const pick = new Set([`v:${card.name}/${card.version}`]);
      sorted.filter((a) => ranking[a.id] && a.id !== card.algorithm).slice(0, 2).forEach((a) => pick.add(`a:${a.id}`));
      setPicked(pick);
    }).catch((e) => setError(e.message));
  }, [open]);

  const toggle = (k) => setPicked((s) => {
    const n = new Set(s);
    if (n.has(k)) n.delete(k); else if (n.size < MAX) n.add(k);
    return n;
  });

  const run = async () => {
    setError(""); setStatus("Envoi…");
    const members = [...picked].map((k) => {
      if (k.startsWith("a:")) return { algorithm: k.slice(2) };
      const [n, v] = k.slice(2).split("/");
      return { name: n, version: Number(v) };
    });
    try {
      const { job_id } = await api.createEnsemble({
        model_name: name.trim(), reference: { name: card.name, version: card.version }, members });
      setJobId(job_id);
      const t0 = Date.now();
      for (;;) {
        const job = await api.job(job_id);
        if (job.status === "done") { setOpen(false); return onDone(`${job.result.name}/${job.result.version}`); }
        if (job.status === "error") throw new Error(job.error);
        if (job.status === "cancelled") { setError(job.error); return; }
        setStatus(`Entraînement en cours… ${Math.round((Date.now() - t0) / 1000)} s`);
        await new Promise((r) => setTimeout(r, 1000));
      }
    } catch (e) { setError(e.message); }
    finally { setStatus(""); setJobId(null); }
  };

  if (!card.dataset || card.algorithm === "ensemble") return null;
  if (!open) return <button className="ghost" onClick={() => setOpen(true)}>Créer un ensemble…</button>;
  return (
    <div className="retrain">
      <p className="muted">
        Un ensemble combine plusieurs modèles : {card.task === "classification"
          ? "il moyenne leurs probabilités pour chaque classe (vote)"
          : "il moyenne leurs prédictions"}. Il est entraîné sur les mêmes lignes que cette version
        (dataset {card.dataset}, mêmes colonnes et même découpage) et mesuré sur le même jeu de test.
        Coche de 2 à {MAX} membres.
      </p>
      <div className="grid cols">
        <fieldset>
          <legend>Versions entraînées sur ces données</legend>
          {versions.map((c) => {
            const k = `v:${c.name}/${c.version}`;
            return (
              <label key={k} className="check">
                <input type="checkbox" checked={picked.has(k)} onChange={() => toggle(k)} />
                <span>{c.name} v{c.version} <span className="muted">· {c.algorithm} · {testScore(c)}</span></span>
              </label>
            );
          })}
        </fieldset>
        <fieldset>
          <legend>Algorithmes (réglages par défaut)</legend>
          {algos.map((a) => {
            const k = `a:${a.id}`, r = ranking[a.id];
            const off = card.balance_classes && !a.balance;
            return (
              <label key={k} className="check" title={off ? "Ne gère pas la pondération des classes de cette version" : undefined}>
                <input type="checkbox" checked={picked.has(k)} disabled={off} onChange={() => toggle(k)} />
                <span>{a.label}{r && <span className="muted"> · n° {r.rank} de la sélection automatique ({fmt(r.mean)})</span>}</span>
              </label>
            );
          })}
        </fieldset>
      </div>
      <div className="row">
        <label>
          <span>Nom du modèle</span>
          <input value={name} onChange={(e) => setName(e.target.value)} />
        </label>
        <div className="actions self-end">
          <button className="primary" disabled={picked.size < 2 || !name.trim() || !!status} onClick={run}>
            {status || `Créer l’ensemble (${picked.size} membres)`}
          </button>
          {jobId && <button className="ghost danger" onClick={() => api.cancelJob(jobId).catch((e) => setError(e.message))}>Annuler</button>}
          {!status && <button className="ghost" onClick={() => setOpen(false)}>Fermer</button>}
        </div>
      </div>
      {error && <p className="error" role="alert">{error}</p>}
    </div>
  );
}
