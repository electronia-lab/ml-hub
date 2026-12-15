import { useEffect, useState } from "react";
import { api, fmt, METRIC_LABELS } from "./api.js";

const KEYS = {
  classification: [["accuracy", "max"], ["balanced_accuracy", "max"], ["f1", "max"], ["roc_auc", "max"]],
  regression: [["r2", "max"], ["rmse", "min"], ["mae", "min"]],
};
const id = (c) => `${c.name}/${c.version}`;

// Comparaison des modèles cochés par validation croisée, sur les mêmes découpes d'un même dataset.
export default function CrossVal({ models, task }) {
  const [datasets, setDatasets] = useState([]);
  const [dataset, setDataset] = useState("");
  const [cv, setCv] = useState(5);
  const [busy, setBusy] = useState("");
  const [error, setError] = useState("");
  const [result, setResult] = useState(null);
  const [jobId, setJobId] = useState(null);
  const [notice, setNotice] = useState("");

  const sources = [...new Set(models.map((m) => m.dataset))];
  const selection = models.map(id).join(",");
  useEffect(() => { api.datasets().then(setDatasets).catch(() => {}); }, []);
  useEffect(() => {
    setResult(null); setError("");
    setDataset(sources.length === 1 && datasets.includes(sources[0]) ? sources[0] : "");
  }, [selection, datasets]);

  const run = async () => {
    setBusy("Envoi…"); setError(""); setNotice(""); setResult(null);
    try {
      const { job_id } = await api.compareCv({ models: models.map(id), cv: Number(cv), dataset_id: dataset || null });
      setJobId(job_id);
      const t0 = Date.now();
      for (;;) {
        const job = await api.job(job_id);
        if (job.status === "done") { setResult(job.result); break; }
        if (job.status === "error") throw new Error(job.error);
        if (job.status === "cancelled") { setNotice("Validation croisée annulée."); break; }
        const s = Math.round((Date.now() - t0) / 1000);
        setBusy(job.cancel_requested ? `Annulation… (fin du modèle en cours) ${s} s` : `Validation croisée en cours… ${s} s`);
        await new Promise((r) => setTimeout(r, 1000));
      }
    } catch (e) { setError(e.message); }
    setBusy(""); setJobId(null);
  };

  const keys = KEYS[task] || [];
  const best = result && Object.fromEntries(keys.map(([k, dir]) => {
    const v = result.results.map((r) => r.metrics[k]?.mean).filter((x) => x != null);
    return [k, v.length > 1 ? (dir === "max" ? Math.max(...v) : Math.min(...v)) : null];
  }));

  return (
    <section className="cv">
      <h3>Validation croisée</h3>
      <p className="muted">
        Chaque modèle coché est réentraîné plusieurs fois avec ses paramètres, sur les mêmes découpes du même dataset :
        chaque ligne sert une fois au test. Le score moyen est plus fiable qu’un seul découpage, surtout sur un petit
        dataset. Les modèles enregistrés ne sont pas modifiés.
      </p>
      <div className="row">
        <label>
          <span>Dataset</span>
          <select value={dataset} onChange={(e) => setDataset(e.target.value)}>
            <option value="">— choisir —</option>
            {datasets.map((d) => <option key={d}>{d}</option>)}
          </select>
        </label>
        <label>
          <span>Nombre de découpes</span>
          <input type="number" min="3" max="10" value={cv} onChange={(e) => setCv(e.target.value)} />
        </label>
      </div>
      {sources.length > 1 && <p className="muted">Les modèles cochés viennent de datasets différents : choisis-en un qui contient toutes leurs colonnes.</p>}
      <div className="actions">
        <button className="primary" disabled={!models.length || !dataset || !!busy} onClick={run}>
          {busy || `Lancer sur ${models.length} modèle${models.length > 1 ? "s" : ""}`}
        </button>
        {busy && jobId && (
          <button className="ghost danger" onClick={() => api.cancelJob(jobId).catch((e) => setError(e.message))}>Annuler</button>
        )}
      </div>
      {error && <p className="error" role="alert">{error}</p>}
      {notice && <p className="muted" role="status">{notice}</p>}

      {result && (
        <>
          <p className="muted">
            {result.cv} découpes{result.stratified ? " (proportions des classes respectées)" : ""}
            {result.mode === "chronological" ? " chronologiques (chacune apprend sur le passé et se teste sur la période suivante)" : ""} sur {result.n_rows} lignes
            de « {result.dataset} ». Moyenne ± écart-type entre les découpes : un écart-type élevé signale un score instable.
          </p>
          <div className="scroll">
            <table className="cmp">
              <thead>
                <tr>
                  <th>Modèle</th><th>Algorithme</th>
                  {keys.map(([k]) => <th key={k}>{METRIC_LABELS[k]}</th>)}
                  <th>Temps / entraînement</th>
                </tr>
              </thead>
              <tbody>
                {result.results.map((r) => (
                  <tr key={id(r)}>
                    <td>{r.name} · v{r.version}{r.searched ? " *" : ""}</td>
                    <td>{r.algorithm}</td>
                    {keys.map(([k]) => {
                      const m = r.metrics[k];
                      const isBest = m?.mean != null && m.mean === best[k];
                      return (
                        <td key={k} className={isBest ? "best num" : "num"} title={m?.folds?.map(fmt).join(" · ")}>
                          {m?.mean == null ? "—" : `${fmt(m.mean)} ± ${fmt(m.std)}`}{isBest ? " ★" : ""}
                        </td>
                      );
                    })}
                    <td className="num">{fmt(r.fit_seconds)} s</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <p className="muted">
            Survole une valeur pour voir le score de chaque découpe.
            {result.results.some((r) => r.searched) &&
              " * Paramètres choisis par recherche automatique sur une partie de ces données : score légèrement optimiste."}
          </p>
        </>
      )}
    </section>
  );
}
