import { Fragment, useEffect, useState } from "react";
import { api, fmt } from "./api.js";
import Explain from "./Explain.jsx";
import FileWithSheet from "./FileWithSheet.jsx";

function Warnings({ items, limit = Infinity }) {
  const [all, setAll] = useState(false);
  if (!items?.length) return null;
  const shown = all ? items : items.slice(0, limit);
  return (
    <ul className="warn" role="status">
      {shown.map((w, i) => <li key={i}>{w}</li>)}
      {items.length > shown.length && (
        <li><button className="link" onClick={() => setAll(true)}>Voir les {items.length - shown.length} autres avertissements</button></li>
      )}
    </ul>
  );
}

// Les lignes du fichier ressemblent-elles aux données d'entraînement ?
function Drift({ data }) {
  if (!data) return null;
  if (data.skipped) return <p className="muted">Comparaison avec l’entraînement : {data.skipped}</p>;
  const moved = data.columns.filter((c) => c.level !== "stable");
  if (!moved.length)
    return <p className="muted">Les {data.n_rows} lignes ressemblent aux données d’entraînement : aucune dérive repérée.</p>;
  return (
    <div className="warn-box" role="status">
      <p>
        <strong>Ces données ne ressemblent plus tout à fait à celles de l’entraînement.</strong> Le score mesuré au
        test ne vaut peut-être plus pour elles : vérifie-les, ou réentraîne avec des données récentes.
      </p>
      <ul className="drift">
        {moved.map((c) => (
          <li key={c.name}>
            <strong>{c.name}</strong> : dérive {c.level}{c.detail ? ` (${c.detail})` : ""}.
          </li>
        ))}
      </ul>
      {data.method === "plage" && (
        <p className="muted">Modèle entraîné avant cette vérification : seules les valeurs hors plage ou jamais vues sont comptées.</p>
      )}
    </div>
  );
}

export default function Predict({ refresh, initial }) {
  const [cards, setCards] = useState([]);
  const [key, setKey] = useState(initial || "");
  const [mode, setMode] = useState("form");
  const [values, setValues] = useState({});
  const [result, setResult] = useState(null);
  const [explanation, setExplanation] = useState(null);
  const [rowWhy, setRowWhy] = useState(null);   // {i, data, error} : explication d'une ligne du fichier
  const [csvResult, setCsvResult] = useState(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  useEffect(() => {
    api.models().then((c) => {
      setCards(c);
      // Par défaut : la version promue la plus récente, sinon le modèle le plus récent.
      const first = c.find((x) => x.promoted) || c[0];
      if (!c.some((x) => `${x.name}/${x.version}` === key)) setKey(first ? `${first.name}/${first.version}` : "");
    }).catch((e) => setError(e.message));
  }, [refresh]);

  const card = cards.find((c) => `${c.name}/${c.version}` === key);

  useEffect(() => { setValues({}); setResult(null); setExplanation(null); setCsvResult(null); setError(""); }, [key]);
  useEffect(() => { setRowWhy(null); }, [csvResult]);

  // « Pourquoi ? » sur une ligne d'un fichier prédit : même explication que pour le formulaire.
  const explainRow = (i) => {
    if (rowWhy?.i === i) return setRowWhy(null);
    const [n, v] = key.split("/");
    const r = csvResult.rows[i];
    const row = Object.fromEntries(card.features.map((f) => [f.name, r[f.name] ?? ""]));
    setRowWhy({ i, data: null, error: "" });
    api.explain(n, v, row)
      .then((data) => setRowWhy((w) => (w?.i === i ? { i, data, error: "" } : w)))
      .catch((e) => setRowWhy((w) => (w?.i === i ? { i, data: null, error: e.message } : w)));
  };

  const run = async (fn) => {
    setBusy(true); setError("");
    try { await fn(); } catch (e) { setError(e.message); }
    setBusy(false);
  };

  const submitForm = () => run(async () => {
    const [n, v] = key.split("/");
    // Chaque colonne attendue est envoyée, même vide : le serveur la remplace alors (avec un avertissement).
    const row = Object.fromEntries(card.features.map((f) => [f.name, values[f.name] ?? ""]));
    setExplanation(null);
    const res = await api.predict(n, v, [row]);
    setResult({ value: res.predictions[0], proba: res.probabilities?.[0], warnings: res.warnings });
    // L'explication est un complément : si elle échoue, la prédiction reste affichée.
    api.explain(n, v, row).then(setExplanation).catch(() => {});
  });

  const submitCsv = (file, sheet) => {
    run(async () => {
      const [n, v] = key.split("/");
      setCsvResult(await api.predictCsv(n, v, file, sheet));
    });
  };

  const downloadCsv = () => {
    const { rows, columns } = csvResult;
    const esc = (x) => `"${String(x ?? "").replace(/"/g, '""')}"`;
    const text = [columns.map(esc).join(","), ...rows.map((r) => columns.map((c) => esc(r[c])).join(","))].join("\n");
    const a = document.createElement("a");
    a.href = URL.createObjectURL(new Blob([text], { type: "text/csv" }));
    a.download = `${card.name}-v${card.version}-predictions.csv`;
    a.click();
  };

  if (!cards.length)
    return <section><h2>Prédire</h2><p>Aucun modèle disponible. Entraîne-en un d’abord.</p></section>;

  return (
    <section>
      <h2>Prédire</h2>
      <label>
        <span>Modèle</span>
        <select value={key} onChange={(e) => setKey(e.target.value)}>
          {[...cards.filter((c) => c.promoted), ...cards.filter((c) => !c.promoted)].map((c) => (
            <option key={`${c.name}/${c.version}`} value={`${c.name}/${c.version}`}>
              {c.name} · v{c.version} ({c.algorithm}){c.promoted ? " — par défaut" : ""}
            </option>
          ))}
        </select>
      </label>

      {card && (
        <>
          <div className="tabs" role="tablist">
            <button role="tab" aria-selected={mode === "form"} className={mode === "form" ? "tab on" : "tab"} onClick={() => setMode("form")}>Saisie manuelle</button>
            <button role="tab" aria-selected={mode === "csv"} className={mode === "csv" ? "tab on" : "tab"} onClick={() => setMode("csv")}>Fichier CSV ou Excel</button>
          </div>

          {mode === "form" && (
            <>
              <div className="grid">
                {card.features.map((f) => (
                  <label key={f.name}>
                    <span>{f.name}</span>
                    {f.type === "date" ? (
                      <input type="text" placeholder={`ex. ${f.example}`} title={`Date (vue à l’entraînement : du ${f.min} au ${f.max})`}
                        value={values[f.name] ?? ""}
                        onChange={(e) => setValues({ ...values, [f.name]: e.target.value })} />
                    ) : f.type === "text" ? (
                      <textarea rows={2} placeholder={`ex. ${f.example}`} value={values[f.name] ?? ""}
                        onChange={(e) => setValues({ ...values, [f.name]: e.target.value })} />
                    ) : f.type === "numeric" ? (
                      <input type="text" inputMode="decimal" placeholder={`ex. ${fmt(f.median)}`}
                        value={values[f.name] ?? ""}
                        onChange={(e) => setValues({ ...values, [f.name]: e.target.value })} />
                    ) : (
                      <select value={values[f.name] ?? ""}
                        onChange={(e) => setValues({ ...values, [f.name]: e.target.value })}>
                        <option value="">—</option>
                        {f.values.map((v) => <option key={v}>{v}</option>)}
                      </select>
                    )}
                  </label>
                ))}
              </div>
              <button className="primary" disabled={busy} onClick={submitForm}>
                {busy ? "Calcul…" : "Prédire"}
              </button>

              {result && (
                <div className="result" aria-live="polite">
                  <p className="muted">{card.target}</p>
                  <p className="value">{fmt(result.value)}</p>
                  <Warnings items={result.warnings} />
                  {result.proba && (
                    <ul className="proba">
                      {Object.entries(result.proba).sort((a, b) => b[1] - a[1]).map(([k, p]) => (
                        <li key={k}>
                          <span>{k}</span>
                          <div className="bar"><i style={{ width: `${p * 100}%` }} /></div>
                          <span>{(p * 100).toLocaleString("fr-FR", { minimumFractionDigits: 1, maximumFractionDigits: 1 })} %</span>
                        </li>
                      ))}
                    </ul>
                  )}
                  {result.proba && card.threshold && (
                    <p className="muted">
                      Seuil de ce modèle : il répond « {card.threshold.positive_class} » dès{" "}
                      {Math.round(card.threshold.value * 100)} % de probabilité pour cette classe (au lieu de 50 %).
                    </p>
                  )}
                  <Explain data={explanation} />
                </div>
              )}
            </>
          )}

          {mode === "csv" && (
            <>
              <p className="muted">Le CSV ou le fichier Excel doit contenir les colonnes : {card.features.map((f) => f.name).join(", ")}.</p>
              <FileWithSheet onFile={submitCsv} onError={(err) => setError(err.message)} />
              {csvResult && (
                <>
                  <Drift data={csvResult.drift} />
                  {csvResult.drift_alert && (
                    <p className="warn" role="status">
                      Alerte de dérive enregistrée : elle apparaît dans la fiche du modèle et dans le journal d’activité.
                    </p>
                  )}
                  <Warnings items={csvResult.warnings} limit={10} />
                  <p>{csvResult.rows.length} lignes prédites. <button className="link" onClick={downloadCsv}>Télécharger le CSV</button></p>
                  <div className="scroll">
                    <table>
                      <thead><tr><th></th>{csvResult.columns.map((c) => <th key={c}>{c}</th>)}</tr></thead>
                      <tbody>
                        {csvResult.rows.slice(0, 50).map((r, i) => (
                          <Fragment key={i}>
                            <tr className={rowWhy?.i === i ? "selected" : ""}>
                              <td><button className="ghost small" aria-expanded={rowWhy?.i === i}
                                title="Ce que chaque colonne a apporté à cette prédiction" onClick={() => explainRow(i)}>
                                {rowWhy?.i === i ? "Fermer" : "Pourquoi ?"}</button></td>
                              {csvResult.columns.map((c) => <td key={c}>{String(r[c] ?? "")}</td>)}
                            </tr>
                            {rowWhy?.i === i && (
                              <tr className="row-why">
                                <td colSpan={csvResult.columns.length + 1} aria-live="polite">
                                  {rowWhy.error ? <p className="error" role="alert">Explication impossible : {rowWhy.error}</p>
                                    : rowWhy.data ? <Explain data={rowWhy.data} /> : <p className="muted">Calcul de l’explication…</p>}
                                </td>
                              </tr>
                            )}
                          </Fragment>
                        ))}
                      </tbody>
                    </table>
                  </div>
                  {csvResult.rows.length > 50 && <p className="muted">Aperçu des 50 premières lignes.</p>}
                </>
              )}
            </>
          )}
        </>
      )}
      {error && <p className="error" role="alert">{error}</p>}
    </section>
  );
}
