import { useState } from "react";
import { api } from "./api.js";

// Choix d'un CSV ou d'un classeur Excel (.xlsx). Pour un classeur à plusieurs feuilles, on demande
// laquelle lire avant d'appeler onFile(file, sheet). onError reçoit les erreurs de lecture du classeur.
const isExcel = (file) => /\.(xlsx|xlsm)$/i.test(file.name);

export default function FileWithSheet({ onFile, onError }) {
  const [pending, setPending] = useState(null); // { file, sheets, sheet }

  const onChange = async (e) => {
    const file = e.target.files[0];
    e.target.value = ""; // permet de reprendre le même fichier
    setPending(null);
    if (!file) return;
    if (!isExcel(file)) return onFile(file, null);
    try {
      const { sheets } = await api.excelSheets(file);
      if (sheets.length > 1) setPending({ file, sheets, sheet: sheets[0].name });
      else onFile(file, null);
    } catch (err) { onError(err); }
  };

  return (
    <>
      <input type="file" accept=".csv,text/csv,.xlsx,.xlsm" onChange={onChange} />
      {pending && (
        <div className="sheet-pick">
          <span className="muted">Ce classeur a plusieurs feuilles : laquelle lire ?</span>
          <select aria-label="Feuille à lire" value={pending.sheet}
            onChange={(e) => setPending({ ...pending, sheet: e.target.value })}>
            {pending.sheets.map((s) => (
              <option key={s.name} value={s.name}>{s.name} ({s.n_rows} ligne{s.n_rows > 1 ? "s" : ""}, {s.n_cols} colonne{s.n_cols > 1 ? "s" : ""})</option>
            ))}
          </select>
          <button className="primary" onClick={() => { onFile(pending.file, pending.sheet); setPending(null); }}>
            Importer cette feuille
          </button>
          <button className="ghost" onClick={() => setPending(null)}>Annuler</button>
        </div>
      )}
    </>
  );
}
