import { useState } from "react";
import { api, auth } from "./api.js";

// Commande prête à copier pour appeler le modèle depuis un autre programme (API simple /api/v1).
export default function ApiUsage({ card }) {
  const [example, setExample] = useState(null);
  const [error, setError] = useState("");
  const load = (e) => {
    if (!e.target.open || example) return;
    api.v1Model(card.name).then((m) => setExample(m)).catch((err) => setError(err.message));
  };
  const url = `http://127.0.0.1:8000/api/v1/predict/${card.name}`;
  const body = example ? JSON.stringify(example.example) : "";
  // Serveur avec clés d'API (MLHUB_AUTH) : l'exemple montre l'en-tête, sans jamais recopier la vraie clé.
  const secured = auth.secured();
  const psKey = secured ? ` -Headers @{"X-API-Key"="<ta clé>"}` : "";
  const curlKey = secured ? ` -H "X-API-Key: <ta clé>"` : "";
  return (
    <details className="api-usage" onToggle={load}>
      <summary>Utiliser depuis un programme</summary>
      <p className="muted">
        Cette adresse prend toujours la version promue de « {card.name} », sinon la plus récente
        {example && <> (aujourd’hui la v{example.version})</>}. Ajoute <code>?version={card.version}</code> pour
        viser cette version précise. Réponse : <code>prediction</code>, <code>probabilities</code> et <code>warnings</code>.
      </p>
      {error && <p className="error">{error}</p>}
      {example && (
        <>
          <p className="muted">PowerShell (Windows) :</p>
          <pre>{`Invoke-RestMethod -Method Post -Uri ${url} -ContentType "application/json"${psKey} -Body '${body.replace(/'/g, "''")}'`}</pre>
          <p className="muted">curl (Linux, macOS, Git Bash) :</p>
          <pre>{`curl -X POST ${url} -H "Content-Type: application/json"${curlKey} -d '${body.replace(/'/g, "'\\''")}'`}</pre>
        </>
      )}
      {secured && <p className="muted">Remplace &lt;ta clé&gt; par une clé d'API (page de ton compte).</p>}
      <p className="muted">Adresse valable sur cet ordinateur, serveur lancé sur le port 8000. Détails : docs/api.md, « API simple ».</p>
    </details>
  );
}
