import { useEffect, useState } from "react";
import { api } from "./api.js";

// Réentraînement planifié d'un modèle : tous les N jours, à une heure donnée (heure de ce navigateur),
// sur un dataset fixe ou sur le plus récent import du même fichier.
const PRESETS = [[1, "chaque jour"], [7, "chaque semaine"], [30, "tous les 30 jours"]];
const TZ = Intl.DateTimeFormat().resolvedOptions().timeZone || "UTC";
const when = (t) => (t ? new Date(t * 1000).toLocaleString("fr-FR", { dateStyle: "short", timeStyle: "short" }) : "—");
const every = (n) => PRESETS.find(([d]) => d === n)?.[1] || `tous les ${n} jours`;
const family = (id) => (id || "").replace(/-\d+$/, "");

function LastRun({ s }) {
  if (!s.last_run_at) return <span className="muted">jamais lancé</span>;
  const job = s.last_job;
  const state = s.last_status === "skipped" ? `sauté : ${s.last_message}`
    : s.last_status === "error" ? <span className="err-inline">échec : {s.last_message}</span>
    : !job ? `lancé sur ${s.last_dataset}`
    : job.status === "done" ? `v${job.result?.version} créée sur ${s.last_dataset}`
    : job.status === "error" || job.status === "cancelled" ? <span className="err-inline">entraînement en échec : {job.error}</span>
    : `entraînement en cours sur ${s.last_dataset}`;
  return <span>{when(s.last_run_at)} · {state}</span>;
}

export default function Schedule({ card, canEdit }) {
  const [list, setList] = useState(null);
  const [open, setOpen] = useState(false);
  const [datasets, setDatasets] = useState([]);
  const [form, setForm] = useState(null);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  const load = () => api.schedules(card.name).then(setList).catch((e) => setError(e.message));
  useEffect(() => { setOpen(false); setError(""); load(); }, [card.name]);
  useEffect(() => {
    if (!open || !canEdit) return;
    api.datasets().then((d) => {
      setDatasets(d);
      setForm({ dataset_id: d.includes(card.dataset) ? card.dataset : d[0] || "", source: "latest", every_days: 7,
        hour: 3, only_new: true });
    }).catch((e) => setError(e.message));
  }, [open]);

  const act = async (fn) => {
    setError(""); setBusy(true);
    try { await fn(); await load(); } catch (e) { setError(e.message); } finally { setBusy(false); }
  };
  const create = () => act(async () => {
    await api.createSchedule(card.name, { ...form, every_days: Number(form.every_days), hour: Number(form.hour), tz: TZ });
    setOpen(false);
  });
  const set = (k) => (e) => setForm({ ...form, [k]: e.target.type === "checkbox" ? e.target.checked : e.target.value });

  if (!list) return null;
  if (!list.length && !canEdit) return null;
  return (
    <details className="history" open={list.length > 0 || open}>
      <summary>Réentraînement planifié{list.length ? ` (${list.length})` : ""}</summary>
      {list.length === 0 && !open && <p className="muted">Aucune planification : « {card.name} » n’est réentraîné qu’à la main.</p>}
      {list.length > 0 && (
        <div className="scroll">
          <table>
            <thead><tr><th>Fréquence</th><th>Données</th><th>Prochain passage</th><th>Dernier passage</th>{canEdit && <th></th>}</tr></thead>
            <tbody>
              {list.map((s) => (
                <tr key={s.id} className={s.enabled ? "" : "off"}>
                  <td>{every(s.every_days)} à {s.hour} h <span className="muted">({s.tz})</span></td>
                  <td>{s.source === "latest" ? <>dernier import de « {family(s.dataset_id)} »{s.only_new && <span className="muted"> (si nouveau)</span>}</> : s.dataset_id}</td>
                  <td>{s.enabled ? when(s.next_run_at) : <span className="muted">suspendu</span>}</td>
                  <td><LastRun s={s} /></td>
                  {canEdit && (
                    <td className="actions">
                      <button className="ghost small" disabled={busy} onClick={() => act(() => api.runSchedule(s.id))}>Lancer maintenant</button>
                      <button className="ghost small" disabled={busy} onClick={() => act(() => api.updateSchedule(s.id, { enabled: !s.enabled }))}>
                        {s.enabled ? "Suspendre" : "Reprendre"}
                      </button>
                      <button className="ghost small danger" disabled={busy}
                        onClick={() => window.confirm("Supprimer cette planification ?") && act(() => api.deleteSchedule(s.id))}>Supprimer</button>
                    </td>
                  )}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      {list.length > 0 && <p className="muted">Chaque passage réentraîne la version promue (sinon la plus récente) avec ses réglages, comme « Réentraîner… ». Heures de ton navigateur ; un passage manqué (serveur arrêté) n’est pas rattrapé.</p>}
      {canEdit && !open && <button className="ghost" onClick={() => setOpen(true)}>Planifier un réentraînement…</button>}
      {canEdit && open && form && (
        <div className="retrain">
          <div className="row">
            <label>
              <span>Données</span>
              <select value={form.dataset_id} onChange={set("dataset_id")}>
                {datasets.map((d) => <option key={d} value={d}>{d}</option>)}
              </select>
            </label>
            <label>
              <span>Fréquence</span>
              <select value={PRESETS.some(([d]) => d === Number(form.every_days)) ? form.every_days : "x"}
                onChange={(e) => setForm({ ...form, every_days: e.target.value === "x" ? 14 : Number(e.target.value) })}>
                {PRESETS.map(([d, l]) => <option key={d} value={d}>{l}</option>)}
                <option value="x">autre…</option>
              </select>
            </label>
            {!PRESETS.some(([d]) => d === Number(form.every_days)) && (
              <label><span>Tous les (jours)</span>
                <input type="number" min="1" max="365" value={form.every_days} onChange={set("every_days")} /></label>
            )}
            <label><span>À (heure)</span>
              <input type="number" min="0" max="23" value={form.hour} onChange={set("hour")} /></label>
          </div>
          <label className="check">
            <input type="checkbox" checked={form.source === "latest"}
              onChange={(e) => setForm({ ...form, source: e.target.checked ? "latest" : "dataset" })} />
            <span>Prendre à chaque fois le plus récent import de « {family(form.dataset_id)} » (« {family(form.dataset_id)}-2 », « -3 »…)</span>
          </label>
          {form.source === "latest" && (
            <label className="check">
              <input type="checkbox" checked={form.only_new} onChange={set("only_new")} />
              <span>Ne rien faire s’il n’y a pas eu de nouvel import depuis le passage précédent</span>
            </label>
          )}
          <p className="muted">
            Heure de ton navigateur ({TZ}). Pour de nouvelles données, importe simplement le même fichier mis à jour
            depuis « Entraîner » : il devient « {family(form.dataset_id)}-2 », puis « -3 »…
          </p>
          <div className="actions">
            <button className="primary" disabled={busy || !form.dataset_id} onClick={create}>Planifier</button>
            <button className="ghost" onClick={() => setOpen(false)}>Fermer</button>
          </div>
        </div>
      )}
      {error && <p className="error" role="alert">{error}</p>}
    </details>
  );
}
