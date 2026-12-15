import { useEffect, useState } from "react";
import { api } from "./api.js";

const STATUS = { queued: "en attente", running: "en cours", done: "terminé", error: "échec", cancelled: "annulé" };
const active = (j) => j.status === "queued" || j.status === "running";

// Derniers entraînements, conservés par le serveur même après un redémarrage.
// Un entraînement interrompu ou annulé peut être relancé ; un entraînement en cours peut être annulé.
export default function RecentJobs({ refresh }) {
  const [list, setList] = useState([]);
  const [error, setError] = useState("");
  const load = () =>
    api.jobs().then((j) => setList(j.filter((x) => x.meta?.kind !== "cv_compare").slice(0, 5))).catch(() => {});
  useEffect(() => { load(); }, [refresh]);
  // Tant qu'un entraînement de la liste tourne, on la rafraîchit.
  const running = list.some(active);
  useEffect(() => {
    if (!running) return;
    const t = setInterval(load, 2000);
    return () => clearInterval(t);
  }, [running]);

  const act = async (fn) => {
    setError("");
    try { await fn(); await load(); } catch (e) { setError(e.message); }
  };
  const clear = () => {
    if (!window.confirm("Effacer l’historique des entraînements terminés ? Les modèles ne sont pas touchés.")) return;
    act(api.clearJobs);
  };

  if (!list.length) return null;
  return (
    <section className="recent">
      <h4>Derniers entraînements</h4>
      <ul className="features">
        {list.map((j) => (
          <li key={j.id}>
            {new Date(j.created_at * 1000).toLocaleString("fr-FR")} · <strong>{j.meta?.model_name}</strong> ({j.meta?.algorithm}{j.meta?.user ? `, par ${j.meta.user}` : ""}) :{" "}
            {j.status === "done" ? `terminé, version ${j.result.version}`
              : j.status === "error" ? <span className={j.interrupted ? "warn-inline" : "err-inline"}>{j.error}</span>
              : j.status === "cancelled" ? <span className="warn-inline">annulé</span>
              : j.cancel_requested ? "annulation en cours…"
              : STATUS[j.status]}
            {(j.interrupted || j.status === "cancelled") && !j.retried_as && j.meta?.request && (
              <> <button className="link" onClick={() => act(() => api.retryJob(j.id))}>Relancer</button></>
            )}
            {j.retried_as && <span className="muted"> (relancé)</span>}
            {active(j) && !j.cancel_requested && (
              <> <button className="link danger" onClick={() => act(() => api.cancelJob(j.id))}>Annuler</button></>
            )}
          </li>
        ))}
      </ul>
      {list.some((j) => !active(j)) && <button className="link" onClick={clear}>Effacer l’historique</button>}
      {error && <p className="error" role="alert">{error}</p>}
    </section>
  );
}
