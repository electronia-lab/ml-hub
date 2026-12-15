import { useEffect, useState } from "react";
import { api, fmt } from "./api.js";

// Alertes de dérive non vues d'un modèle : les lignes envoyées à la prédiction ne ressemblent plus à celles de
// l'entraînement (driftwatch.py). « Marquer comme vues » les retire de la fiche (elles restent dans l'historique).
const SOURCES = { csv: "fichier CSV", lot: "lot envoyé par l’API", flux: "dernières prédictions cumulées" };

export default function DriftAlerts({ name, refresh, onSeen }) {
  const [alerts, setAlerts] = useState([]);
  const [error, setError] = useState("");
  const load = () => api.driftAlerts(name).then(setAlerts).catch((e) => setError(e.message));
  useEffect(() => { setError(""); load(); }, [name, refresh]);

  if (error) return <p className="error" role="alert">Alertes de dérive indisponibles : {error}</p>;
  if (!alerts.length) return null;
  const ack = () => api.ackDriftAlerts(name).then(() => { setAlerts([]); onSeen?.(); }).catch((e) => setError(e.message));
  return (
    <div className="warn-box drift-alerts" role="status">
      <strong>Dérive des données : {alerts.length} alerte{alerts.length > 1 ? "s" : ""}</strong>
      <ul>
        {alerts.map((a) => (
          <li key={a.id}>
            {a.at.replace("T", " ")} · v{a.version} · dérive {a.level} sur {a.n_rows} lignes ({SOURCES[a.source] || a.source}
            {a.username ? `, ${a.username}` : ""}) :{" "}
            {a.columns.map((c) => `${c.name}${c.psi != null ? ` (PSI ${fmt(c.psi)})` : ""}${c.detail ? ` — ${c.detail}` : ""}`).join(" ; ")}
          </li>
        ))}
      </ul>
      <p>
        Les données à prédire ne ressemblent plus à celles de l’entraînement : les prédictions peuvent être moins
        fiables. Vérifie la source des données, ou réentraîne le modèle sur des données récentes.
      </p>
      <button className="ghost small" onClick={ack}>Marquer comme vues</button>
    </div>
  );
}
