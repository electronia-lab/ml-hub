import { useEffect, useState } from "react";
import { api } from "./api.js";

// Nouvelle version du modèle, entraînée sur un autre dataset avec les mêmes réglages.
export default function Retrain({ card, onDone }) {
  const [open, setOpen] = useState(false);
  const [datasets, setDatasets] = useState([]);
  const [dsId, setDsId] = useState("");
  const [status, setStatus] = useState("");
  const [jobId, setJobId] = useState(null);
  const [error, setError] = useState("");

  useEffect(() => {
    // Proposé d'abord : un autre import du même fichier (« maisons_prix-2 » pour « maisons_prix »).
    const base = (card.dataset || "").replace(/-\d+$/, "");
    if (open) api.datasets().then((d) => {
      setDatasets(d);
      setDsId(d.find((x) => x !== card.dataset && x.replace(/-\d+$/, "") === base) || d.find((x) => x !== card.dataset) || d[0] || "");
    })
      .catch((e) => setError(e.message));
  }, [open]);
  useEffect(() => { setOpen(false); setError(""); }, [card.name, card.version]);

  const run = async () => {
    setError(""); setStatus("Envoi…");
    try {
      const { job_id } = await api.retrain(card.name, card.version, dsId);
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

  if (!open) return <button className="ghost" onClick={() => setOpen(true)}>Réentraîner…</button>;
  return (
    <div className="retrain">
      <p className="muted">
        Crée la v suivante de « {card.name} » sur un autre dataset, avec les mêmes réglages : mêmes colonnes,
        algorithme {card.algorithm}, paramètres retenus, pondération, part de test, découpage et objectif de seuil.
        Les colonnes en plus sont ignorées ; il en faut au moins les mêmes.
        {card.search && " La recherche de paramètres n’est pas refaite : les paramètres trouvés sont repris."}
      </p>
      <div className="row">
        <label>
          <span>Nouvelles données</span>
          <select value={dsId} onChange={(e) => setDsId(e.target.value)}>
            {datasets.map((d) => <option key={d} value={d}>{d}{d === card.dataset ? " (celui d’origine)" : ""}</option>)}
          </select>
        </label>
        <div className="actions self-end">
          <button className="primary" disabled={!dsId || !!status} onClick={run}>{status || "Réentraîner"}</button>
          {jobId && <button className="ghost danger" onClick={() => api.cancelJob(jobId).catch((e) => setError(e.message))}>Annuler</button>}
          {!status && <button className="ghost" onClick={() => setOpen(false)}>Fermer</button>}
        </div>
      </div>
      <p className="muted">Pour importer un nouveau CSV, passe par « Entraîner » : il apparaîtra ensuite dans cette liste.</p>
      {error && <p className="error" role="alert">{error}</p>}
    </div>
  );
}
