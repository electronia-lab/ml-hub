import { useEffect, useState } from "react";
import { api, fmt } from "./api.js";

const AUTO_TIME = ["timestamp", "ts", "time", "temps", "t", "at", "date", "datetime"];   // ordre de dsmerge.py

// Colonne de temps que le serveur prendra d'office (pour l'afficher dans le choix « automatique »).
const guessTime = (cols) => {
  const lower = new Map((cols || []).map((c) => [c.name.toLowerCase(), c.name]));
  return AUTO_TIME.map((n) => lower.get(n)).find(Boolean) || null;
};

// Nom proposé par le serveur : « duck-imu » + « duck-joints » → « duck-imu-joints ».
const autoName = (a, b) => {
  const x = a.split("-"), y = b.split("-");
  let n = 0;
  while (n < Math.min(x.length, y.length) - 1 && x[n] === y[n]) n++;
  return n ? `${a}-${y.slice(n).join("-")}` : `${a}-${b}`;
};

// Fusion de deux datasets par horodatage (merge_asof côté serveur) : flux IMU + articulations d'un robot, etc.
function MergeForm({ list, onDone }) {
  const [left, setLeft] = useState(list[0] || "");
  const [right, setRight] = useState(list[1] || "");
  const [cols, setCols] = useState({});           // colonnes de chaque dataset choisi
  const [leftOn, setLeftOn] = useState("");
  const [rightOn, setRightOn] = useState("");
  const [tol, setTol] = useState("5");
  const [direction, setDirection] = useState("nearest");
  const [unit, setUnit] = useState("auto");
  const [name, setName] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  useEffect(() => {
    for (const id of [left, right]) {
      if (id && !cols[id]) {
        api.dataset(id).then((d) => setCols((c) => ({ ...c, [id]: d.columns }))).catch((e) => setError(e.message));
      }
    }
  }, [left, right]);
  useEffect(() => { setLeftOn(""); }, [left]);
  useEffect(() => { setRightOn(""); }, [right]);

  const tolMs = Number(String(tol).replace(",", "."));
  const valid = left && right && left !== right && tol !== "" && Number.isFinite(tolMs) && tolMs >= 0;

  const submit = async (e) => {
    e.preventDefault();
    setBusy(true); setError("");
    try {
      const out = await api.mergeDatasets({
        left, right, tolerance_ms: tolMs, direction, unit,
        left_on: leftOn || null, right_on: rightOn || null, name: name.trim() || null,
      });
      onDone(out);
    } catch (err) { setError(err.message); } finally { setBusy(false); }
  };

  const timeSelect = (id, value, set) => {
    const guess = guessTime(cols[id]);
    return (
      <select value={value} onChange={(e) => set(e.target.value)} disabled={!cols[id]}>
        <option value="">{guess ? `automatique (${guess})` : "automatique"}</option>
        {(cols[id] || []).map((c) => <option key={c.name} value={c.name}>{c.name}</option>)}
      </select>
    );
  };

  return (
    <form className="retrain" onSubmit={submit}>
      <p className="muted">
        Chaque ligne du dataset de référence reçoit la ligne de l’autre dataset la plus proche dans le temps, si
        l’écart ne dépasse pas la tolérance (sinon ses colonnes restent vides). Une colonne présente des deux côtés
        prend le suffixe <code>_x</code> (référence) ou <code>_y</code>. Les deux datasets ne sont pas modifiés.
      </p>
      <div className="row">
        <label><span>Dataset de référence (une ligne par ligne)</span>
          <select value={left} onChange={(e) => setLeft(e.target.value)}>
            {list.map((id) => <option key={id} value={id}>{id}</option>)}
          </select></label>
        <label><span>Colonne de temps</span>{timeSelect(left, leftOn, setLeftOn)}</label>
      </div>
      <div className="row">
        <label><span>Dataset à rattacher</span>
          <select value={right} onChange={(e) => setRight(e.target.value)}>
            {list.map((id) => <option key={id} value={id}>{id}</option>)}
          </select></label>
        <label><span>Colonne de temps</span>{timeSelect(right, rightOn, setRightOn)}</label>
      </div>
      <div className="row">
        <label><span>Tolérance (ms)</span>
          <input inputMode="decimal" value={tol} onChange={(e) => setTol(e.target.value)} /></label>
        <label><span>Ligne rattachée</span>
          <select value={direction} onChange={(e) => setDirection(e.target.value)}>
            <option value="nearest">la plus proche</option>
            <option value="backward">la plus proche avant (ou en même temps)</option>
            <option value="forward">la plus proche après (ou en même temps)</option>
          </select></label>
        <label><span>Unité des horodatages numériques</span>
          <select value={unit} onChange={(e) => setUnit(e.target.value)}>
            <option value="auto">automatique (s, ou ms au-delà de 10¹¹)</option>
            <option value="s">secondes</option>
            <option value="ms">millisecondes</option>
            <option value="us">microsecondes</option>
            <option value="ns">nanosecondes</option>
          </select></label>
        <label><span>Nom du nouveau dataset</span>
          <input value={name} maxLength={100} onChange={(e) => setName(e.target.value)}
            placeholder={left && right && left !== right ? autoName(left, right) : ""} /></label>
      </div>
      {left && left === right && <p className="error">Choisis deux datasets différents.</p>}
      <div className="actions">
        <button className="primary" disabled={busy || !valid}>{busy ? "Fusion en cours…" : "Fusionner"}</button>
      </div>
      {error && <p className="error" role="alert">{error}</p>}
    </form>
  );
}

// Datasets importés, avec le nombre de modèles qui en viennent : pour faire le ménage.
export default function Datasets({ cards, refresh }) {
  const [list, setList] = useState(null);
  const [error, setError] = useState("");
  const [merging, setMerging] = useState(false);
  const [merged, setMerged] = useState(null);
  const load = () => api.datasets().then(setList).catch((e) => setError(e.message));
  useEffect(() => { load(); }, [refresh]);

  const remove = async (id, n) => {
    const note = n ? `\n${n} modèle${n > 1 ? "s" : ""} en vien${n > 1 ? "nent" : "t"} : ${n > 1 ? "ils sont conservés" : "il est conservé"}, mais la validation croisée ne pourra plus utiliser ce dataset.` : "";
    if (!window.confirm(`Supprimer le dataset « ${id} » ? Cette action est définitive.${note}`)) return;
    setError("");
    try { await api.deleteDataset(id); await load(); } catch (e) { setError(e.message); }
  };

  const onMerged = async (out) => {
    setMerging(false); setMerged(out);
    await load();
  };

  if (!list) return null;
  return (
    <section className="datasets">
      <h3>Datasets</h3>
      {list.length >= 2 && (
        <p>
          <button className="ghost small" aria-expanded={merging}
            onClick={() => { setMerging(!merging); setMerged(null); }}>
            {merging ? "Fermer la fusion" : "Fusionner par timestamp"}
          </button>
        </p>
      )}
      {merging && <MergeForm list={list} onDone={onMerged} />}
      {merged && (
        <p className="ok" role="status">
          Dataset « {merged.id} » créé : {fmt(merged.n_rows)} lignes, dont {fmt(merged.n_matched)} avec une
          correspondance à {fmt(merged.tolerance_ms)} ms près
          {merged.n_unmatched > 0 && ` (${fmt(merged.n_unmatched)} sans, colonnes rattachées vides)`}.
          Il est disponible dans Entraîner.
        </p>
      )}
      {!list.length && <p className="muted">Aucun dataset importé.</p>}
      {list.length > 0 && (
        <div className="scroll">
          <table className="list">
            <thead><tr><th>Dataset</th><th>Modèles qui en viennent</th><th><span className="sr">Action</span></th></tr></thead>
            <tbody>
              {list.map((id) => {
                const n = (cards || []).filter((c) => c.dataset === id).length;
                return (
                  <tr key={id}>
                    <td>{id}</td>
                    <td>{n || "aucun"}</td>
                    <td><button className="link danger" onClick={() => remove(id, n)}>Supprimer</button></td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      )}
      {error && <p className="error" role="alert">{error}</p>}
    </section>
  );
}
