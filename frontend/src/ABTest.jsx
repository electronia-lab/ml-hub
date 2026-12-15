import { useEffect, useState } from "react";
import { api, fmt } from "./api.js";

// Test A/B : une part des appels de l'API simple (sans numéro de version) va à une version candidate.
const pct = (v) => (v == null ? "—" : `${(v * 100).toLocaleString("fr-FR", { maximumFractionDigits: 1 })} %`);
const OUTCOMES = { promoted: "candidat promu", stopped: "arrêté", version_deleted: "arrêté (version supprimée)" };

function Arms({ test, task }) {
  const { control: c, candidate: d } = test.arms;
  const row = (label, f, hint) => (
    <tr><th title={hint}>{label}</th><td>{f(c)}</td><td>{f(d)}</td></tr>
  );
  const top = (a) => Object.entries(a.classes || {}).slice(0, 3).map(([k, v]) => `${k} ${pct(v)}`).join(" · ") || "—";
  return (
    <table className="ab-arms">
      <thead><tr><th></th><th>Contrôle · v{c.version}</th><th>Candidat · v{d.version}</th></tr></thead>
      <tbody>
        {row("Appels", (a) => `${a.requests}${a.errors ? ` (${a.errors} refusés)` : ""}`)}
        {row("Lignes prédites", (a) => a.rows)}
        {row("Temps par appel", (a) => (a.ms_per_request == null ? "—" : `${fmt(a.ms_per_request)} ms`))}
        {task === "classification"
          ? row("Réponses", top, "Part de chaque classe prédite (les 3 premières)")
          : row("Prédiction moyenne", (a) => (a.mean == null ? "—" : `${fmt(a.mean)} ± ${fmt(a.std)}`))}
        {row("Retours (vraies valeurs)", (a) => a.feedback, "Cas dont la vraie valeur a été renvoyée par le programme")}
        {task === "classification"
          ? row("Exactitude sur les retours", (a) => pct(a.accuracy))
          : <>{row("Erreur absolue moyenne (MAE)", (a) => (a.mae == null ? "—" : fmt(a.mae)))}
              {row("RMSE", (a) => (a.rmse == null ? "—" : fmt(a.rmse)))}</>}
      </tbody>
    </table>
  );
}

export default function ABTest({ card, cards, manage, onChanged }) {
  const [tests, setTests] = useState(null);
  const [form, setForm] = useState(null);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const versions = cards.filter((c) => c.name === card.name).map((c) => c.version).sort((a, b) => b - a);

  const load = () => api.abTests(card.name).then(setTests).catch((e) => setError(e.message));
  useEffect(() => { setError(""); setForm(null); load(); }, [card.name]);
  useEffect(() => {
    if (!tests?.some((t) => t.status === "running")) return undefined;
    const id = setInterval(load, 10000);   // compteurs du test en cours
    return () => clearInterval(id);
  }, [tests, card.name]);

  const act = async (fn, changed) => {
    setError(""); setBusy(true);
    try { await fn(); await load(); if (changed) onChanged?.(); } catch (e) { setError(e.message); } finally { setBusy(false); }
  };
  if (!tests) return null;
  const running = tests.find((t) => t.status === "running");
  const past = tests.filter((t) => t.status !== "running");
  if (!running && !manage && !past.length) return null;
  const defaultVersion = (cards.find((c) => c.name === card.name && c.promoted) || cards.filter((c) => c.name === card.name)
    .sort((a, b) => b.version - a.version)[0])?.version;
  const candidates = versions.filter((v) => v !== defaultVersion);

  return (
    <details className="history" open={!!running || !!form}>
      <summary>Test A/B{running ? " (en cours)" : past.length ? ` (${past.length} terminé${past.length > 1 ? "s" : ""})` : ""}</summary>
      {running && (
        <>
          <p>
            Depuis le {running.started_at.replace("T", " ").slice(0, 16)}, <strong>{pct(running.share)}</strong> des appels
            à l’API simple (sans numéro de version) vont à la <strong>v{running.candidate_version}</strong>, les autres à la
            v{running.control_version}.
          </p>
          <div className="scroll"><Arms test={running} task={card.task} /></div>
          <p className="muted">
            Les réponses de l’API portent <code>ab_test</code> (bras et version). Pour comparer la justesse, renvoie les
            vraies valeurs quand elles sont connues : <code>POST /api/v1/ab-tests/{running.id}/feedback</code> avec
            {" "}<code>{`{"items": [{"arm": "candidate", "prediction": …, "actual": …}]}`}</code>. Avec <code>ab_key</code>
            {" "}(identifiant d’un client…), un même client reste sur la même version.
          </p>
          {manage && (
            <div className="actions">
              <button className="primary" disabled={busy}
                onClick={() => window.confirm(`Promouvoir la v${running.candidate_version} (elle deviendra la version par défaut) et arrêter le test ?`)
                  && act(() => api.stopAbTest(running.id, true), true)}>Promouvoir la v{running.candidate_version} et arrêter</button>
              <button className="ghost" disabled={busy}
                onClick={() => act(() => api.stopAbTest(running.id, false))}>Arrêter sans changer</button>
            </div>
          )}
        </>
      )}
      {!running && manage && !form && (
        candidates.length
          ? <button className="ghost" onClick={() => setForm({ candidate_version: candidates[0], share: 10 })}>Lancer un test A/B…</button>
          : <p className="muted">Un test A/B compare la version par défaut à une autre version de « {card.name} » : il en faut au moins deux.</p>
      )}
      {!running && form && (
        <div className="retrain">
          <div className="row">
            <label><span>Version candidate</span>
              <select value={form.candidate_version} onChange={(e) => setForm({ ...form, candidate_version: Number(e.target.value) })}>
                {candidates.map((v) => <option key={v} value={v}>v{v}</option>)}
              </select></label>
            <label><span>Part des appels pour elle (%)</span>
              <input type="number" min="1" max="99" value={form.share} onChange={(e) => setForm({ ...form, share: e.target.value })} /></label>
          </div>
          <p className="muted">
            Contrôle : v{defaultVersion}, la version par défaut. Seuls les appels de l’API simple sans numéro de version sont
            répartis ; la page « Prédire » et les appels avec <code>?version=</code> ne changent pas.
          </p>
          <div className="actions">
            <button className="primary" disabled={busy}
              onClick={() => act(async () => { await api.startAbTest(card.name, form.candidate_version, Number(form.share) / 100); setForm(null); })}>Lancer</button>
            <button className="ghost" onClick={() => setForm(null)}>Annuler</button>
          </div>
        </div>
      )}
      {past.length > 0 && (
        <details>
          <summary className="muted">Tests terminés ({past.length})</summary>
          {past.map((t) => (
            <div key={t.id} className="ab-past">
              <p className="muted">
                v{t.control_version} contre v{t.candidate_version} ({pct(t.share)}) · du {t.started_at.replace("T", " ").slice(0, 16)}
                {" "}au {(t.stopped_at || "").replace("T", " ").slice(0, 16)} · {OUTCOMES[t.outcome] || t.outcome}
              </p>
              <div className="scroll"><Arms test={t} task={card.task} /></div>
            </div>
          ))}
        </details>
      )}
      {error && <p className="error" role="alert">{error}</p>}
    </details>
  );
}
