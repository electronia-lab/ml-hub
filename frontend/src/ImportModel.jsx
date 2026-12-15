import { useEffect, useState } from "react";
import { api } from "./api.js";

// Import d'un modèle exporté (zip). La confirmation est obligatoire : un modèle contient du code (pickle).
// Modèle scikit-learn entraîné ailleurs (.joblib/.pkl) : évalué sur un dataset qui contient la cible.
function ExternalFields({ ext, setExt }) {
  const [datasets, setDatasets] = useState([]);
  const [columns, setColumns] = useState([]);
  useEffect(() => { api.datasets().then((d) => { setDatasets(d); if (!ext.dataset_id && d[0]) setExt((e) => ({ ...e, dataset_id: d[0] })); }).catch(() => {}); }, []);
  useEffect(() => {
    if (!ext.dataset_id) return;
    api.dataset(ext.dataset_id).then((d) => {
      const names = d.columns.map((c) => c.name);
      setColumns(names);
      setExt((e) => ({ ...e, target: names.includes(e.target) ? e.target : names[names.length - 1] || "" }));
    }).catch(() => setColumns([]));
  }, [ext.dataset_id]);
  const set = (k) => (e) => setExt({ ...ext, [k]: e.target.value });
  return (
    <>
      <div className="row">
        <label><span>Dataset d’évaluation (avec la colonne à prédire)</span>
          <select value={ext.dataset_id} onChange={set("dataset_id")}>
            {datasets.map((d) => <option key={d}>{d}</option>)}
          </select></label>
        <label><span>Colonne à prédire</span>
          <select value={ext.target} onChange={set("target")}>
            {columns.map((c) => <option key={c}>{c}</option>)}
          </select></label>
        <label><span>Type</span>
          <select value={ext.task} onChange={set("task")}>
            <option value="">détecter</option><option value="classification">classification</option>
            <option value="regression">régression</option>
          </select></label>
      </div>
      <label><span>Colonnes utilisées par le modèle, séparées par des virgules (vide = celles qu’il connaît, sinon toutes sauf la cible)</span>
        <input value={ext.columns} onChange={set("columns")} placeholder="ex. age, revenu, ville" /></label>
      <p className="muted">
        Le fichier doit contenir un Pipeline scikit-learn complet (prétraitement compris), qui prédit à partir des
        colonnes brutes. Ses scores sont calculés sur ce dataset : s’il a servi à l’entraîner, ils seront trop
        optimistes. Un modèle importé ainsi ne peut pas être réentraîné par ML Hub.
      </p>
    </>
  );
}

export default function ImportModel({ onImported }) {
  const [open, setOpen] = useState(false);
  const [kind, setKind] = useState("zip");   // zip (exporté par ML Hub) ou external (.joblib/.pkl)
  const [ext, setExt] = useState({ dataset_id: "", target: "", task: "", columns: "" });
  const [trusted, setTrusted] = useState(false);
  const [name, setName] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  const onFile = async (e) => {
    const file = e.target.files[0];
    e.target.value = "";
    if (!file) return;
    setBusy(true); setError("");
    try {
      const card = kind === "zip" ? await api.importModel(file, name.trim())
        : await api.importExternalModel(file, { ...ext, name: name.trim() });
      setOpen(false); setTrusted(false); setName("");
      onImported(`${card.name}/${card.version}`);
    } catch (err) { setError(err.message); }
    setBusy(false);
  };

  if (!open) return <button className="ghost" onClick={() => setOpen(true)}>Importer un modèle…</button>;
  return (
    <fieldset className="import">
      <legend>Importer un modèle</legend>
      <p className="warn-box" role="note">
        <strong>Attention :</strong> un modèle contient du code qui s’exécute quand on le charge (format pickle).
        Un fichier piégé pourrait agir sur ton ordinateur. N’importe que des fichiers exportés par toi-même ou par
        une personne de confiance.
      </p>
      <label className="check col">
        <input type="checkbox" checked={trusted} onChange={(e) => setTrusted(e.target.checked)} />
        <span>Je connais la source de ce fichier et je lui fais confiance</span>
      </label>
      <div className="actions" role="radiogroup" aria-label="Type de fichier">
        <label className="check"><input type="radio" checked={kind === "zip"} onChange={() => setKind("zip")} />
          <span>Archive .zip exportée par ML Hub</span></label>
        <label className="check"><input type="radio" checked={kind === "external"} onChange={() => setKind("external")} />
          <span>Modèle scikit-learn entraîné ailleurs (.joblib, .pkl)</span></label>
      </div>
      <label>
        <span>{kind === "zip" ? "Nom du modèle (vide = nom d’origine ; l’import crée une nouvelle version)" : "Nom du modèle (obligatoire ; un nom existant reçoit une nouvelle version)"}</span>
        <input value={name} onChange={(e) => setName(e.target.value)} placeholder="ex. churn-collegue" />
      </label>
      {kind === "external" && <ExternalFields ext={ext} setExt={setExt} />}
      <label>
        <span>{kind === "zip" ? "Fichier .zip exporté par ML Hub" : "Fichier du modèle (.joblib ou .pkl)"}</span>
        <input type="file" accept={kind === "zip" ? ".zip,application/zip" : ".joblib,.pkl,.pickle"}
          disabled={!trusted || busy || (kind === "external" && (!name.trim() || !ext.dataset_id || !ext.target))} onChange={onFile} />
      </label>
      {busy && <p className="muted">Import en cours…</p>}
      {error && <p className="error" role="alert">{error}</p>}
      <button className="ghost" onClick={() => { setOpen(false); setError(""); }}>Fermer</button>
    </fieldset>
  );
}
