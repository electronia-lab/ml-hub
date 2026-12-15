import { useEffect, useState } from "react";
import { api } from "./api.js";

// Webhooks (administrateurs) : adresses appelées à la fin des entraînements et à chaque alerte de dérive.
const EMPTY = { name: "", url: "", events: ["train.succeeded", "train.failed"] };

function Last({ h }) {
  if (!h.last_at) return <span className="muted">aucun envoi</span>;
  const when = h.last_at.replace("T", " ");
  return h.last_error
    ? <span className="err-inline">{when} · {h.last_event} · {h.last_error}</span>
    : <span>{when} · {h.last_event} · ✓ {h.last_status}</span>;
}

export default function Webhooks() {
  const [data, setData] = useState(null);
  const [form, setForm] = useState(EMPTY);
  const [error, setError] = useState("");
  const [info, setInfo] = useState("");
  const [busy, setBusy] = useState(false);
  const [shown, setShown] = useState(null);   // webhook dont le secret est affiché

  const load = () => api.webhooks().then(setData).catch((e) => setError(e.message));
  useEffect(() => { load(); }, []);

  const act = async (fn, done) => {
    setError(""); setInfo(""); setBusy(true);
    try { const r = await fn(); if (done) setInfo(done(r)); await load(); }
    catch (e) { setError(e.message); }
    finally { setBusy(false); }
  };
  const toggle = (ev) => setForm({ ...form, events: form.events.includes(ev)
    ? form.events.filter((e) => e !== ev) : [...form.events, ev] });
  const create = (e) => {
    e.preventDefault();
    act(async () => { const h = await api.createWebhook(form); setForm(EMPTY); setShown(h.id); return h; },
      (h) => `Webhook « ${h.name} » créé.`);
  };
  const test = (h) => act(() => api.testWebhook(h.id),
    (r) => r.error ? `Essai vers « ${h.name} » : ${r.error}.` : `Essai vers « ${h.name} » : réponse ${r.status}, reçu.`);

  if (!data) return <section><h2>Webhooks</h2>{error ? <p className="error" role="alert">{error}</p> : <p className="muted">Chargement…</p>}</section>;
  const label = (ev) => data.events[ev] || ev;
  return (
    <section>
      <h2>Webhooks</h2>
      <p className="muted">
        ML Hub appelle ces adresses (requête POST avec un corps JSON) quand un entraînement se termine ou qu’une
        alerte de dérive est enregistrée : pour prévenir une équipe (Slack, Teams, Mattermost via un connecteur),
        ou lancer la suite d’un traitement. Chaque envoi est signé avec le secret du webhook
        (en-tête <code>X-MLHub-Signature</code>, HMAC-SHA256 du corps), pour que le destinataire vérifie qu’il vient
        bien de ce serveur.
      </p>
      {data.items.length === 0 ? <p className="muted">Aucun webhook pour l’instant.</p> : (
        <div className="scroll">
          <table className="list">
            <thead><tr><th>Nom</th><th>Adresse</th><th>Événements</th><th>Dernier envoi</th><th></th></tr></thead>
            <tbody>
              {data.items.map((h) => (
                <tr key={h.id} className={h.enabled ? "" : "off"}>
                  <td>{h.name}{!h.enabled && <span className="muted"> (suspendu)</span>}</td>
                  <td className="wrap">{h.url}
                    {shown === h.id && <div className="muted">secret : <code>{h.secret}</code></div>}
                  </td>
                  <td>{h.events.map(label).join(", ")}</td>
                  <td><Last h={h} /></td>
                  <td className="actions">
                    <button className="ghost small" disabled={busy} onClick={() => test(h)}>Tester</button>
                    <button className="ghost small" onClick={() => setShown(shown === h.id ? null : h.id)}>
                      {shown === h.id ? "Cacher le secret" : "Voir le secret"}</button>
                    <button className="ghost small" disabled={busy}
                      onClick={() => act(() => api.updateWebhook(h.id, { enabled: !h.enabled }))}>
                      {h.enabled ? "Suspendre" : "Reprendre"}</button>
                    <button className="ghost small" disabled={busy}
                      onClick={() => window.confirm(`Tirer un nouveau secret pour « ${h.name} » ? L’ancien ne sera plus accepté par le destinataire qui le vérifie.`)
                        && act(() => api.updateWebhook(h.id, { new_secret: true }).then((r) => { setShown(h.id); return r; }),
                          () => "Nouveau secret tiré : mets-le à jour chez le destinataire.")}>Nouveau secret</button>
                    <button className="ghost small danger" disabled={busy}
                      onClick={() => window.confirm(`Supprimer le webhook « ${h.name} » ?`) && act(() => api.deleteWebhook(h.id))}>Supprimer</button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      {info && <p className="ok" role="status">{info}</p>}
      {error && <p className="error" role="alert">{error}</p>}

      <h3>Ajouter un webhook</h3>
      <form className="retrain" onSubmit={create}>
        <div className="row">
          <label><span>Nom</span>
            <input value={form.name} maxLength={100} onChange={(e) => setForm({ ...form, name: e.target.value })} placeholder="Équipe data" /></label>
          <label><span>Adresse</span>
            <input type="url" value={form.url} onChange={(e) => setForm({ ...form, url: e.target.value })} placeholder="https://…" /></label>
        </div>
        <div className="row">
          {Object.entries(data.events).map(([ev, l]) => (
            <label key={ev} className="check">
              <input type="checkbox" checked={form.events.includes(ev)} onChange={() => toggle(ev)} />
              <span>{l}</span>
            </label>
          ))}
        </div>
        <div className="actions">
          <button className="primary" disabled={busy || !form.name.trim() || !form.url.trim() || !form.events.length}>Ajouter</button>
        </div>
      </form>
      <p className="muted">
        Un envoi sans réponse (ou avec une erreur 5xx) est retenté une fois 5 s plus tard ; un échec est noté dans
        la page Activité. Le serveur appelle l’adresse lui-même : elle doit être joignable depuis lui (attention,
        dans un conteneur, <code>localhost</code> désigne le conteneur).
      </p>
    </section>
  );
}
