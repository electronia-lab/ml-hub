import { useEffect, useState } from "react";
import { api, fmt } from "./api.js";
import ParamField from "./ParamField.jsx";
import RecentJobs from "./RecentJobs.jsx";
import FileWithSheet from "./FileWithSheet.jsx";
import OptunaProgress from "./OptunaProgress.jsx";

// Plages Optuna lisibles : « n_estimators (50 à 500, échelle log) ; max_depth (2 à 40 ou aucune limite) ».
const describeSpace = (space) => Object.entries(space || {}).map(([k, d]) => d.type === "choice"
  ? `${k} (${d.options.join(", ")})`
  : `${k} (${fmt(d.low)} à ${fmt(d.high)}${d.log ? ", échelle log" : ""}${d.nullable ? " ou aucune limite" : ""})`).join(" ; ");

export default function Train({ onTrained }) {
  const [datasets, setDatasets] = useState([]);
  const [dsId, setDsId] = useState("");
  const [info, setInfo] = useState(null);
  const [target, setTarget] = useState("");
  const [task, setTask] = useState("classification");
  const [algos, setAlgos] = useState([]);
  const [algoId, setAlgoId] = useState("");
  const [params, setParams] = useState({});
  const [testSize, setTestSize] = useState(0.2);
  const [name, setName] = useState("");
  const [balance, setBalance] = useState(false);
  const [searchOn, setSearchOn] = useState(false);
  const [searchMethod, setSearchMethod] = useState("optuna");   // optuna (bayésienne) ou random
  const [nIter, setNIter] = useState(50);
  const [progress, setProgress] = useState(null);   // essais Optuna en cours (job.progress)
  const [cv, setCv] = useState(5);
  const [excluded, setExcluded] = useState(new Set());
  const [textCols, setTextCols] = useState(new Set());   // texte libre coché : lu en mots-clés
  const [chrono, setChrono] = useState(false);
  const [timeCol, setTimeCol] = useState("");
  const [busy, setBusy] = useState(false);
  const [status, setStatus] = useState("");
  const [jobId, setJobId] = useState(null);
  const [notice, setNotice] = useState("");
  const [error, setError] = useState("");
  const [leak, setLeak] = useState(null);
  const [rare, setRare] = useState(null);   // catégories très rares (signalées, rien n'est modifié)
  const [classes, setClasses] = useState(null);
  const [thrOn, setThrOn] = useState(false);
  const [thrMethod, setThrMethod] = useState("f1");
  const [thrPos, setThrPos] = useState("");
  const [thrValue, setThrValue] = useState("0,3");
  const [thrRecall, setThrRecall] = useState(80);
  const [thrCost, setThrCost] = useState(5);
  const [autoPick, setAutoPick] = useState(new Set());   // algorithmes essayés en automatique
  const [autoCv, setAutoCv] = useState(5);

  const fail = (e) => setError(e.message);

  useEffect(() => { api.datasets().then(setDatasets).catch(fail); }, []);

  useEffect(() => {
    setInfo(null); setTarget(""); setExcluded(new Set());
    if (dsId) api.dataset(dsId).then(setInfo).catch(fail);
  }, [dsId]);

  useEffect(() => { setExcluded(new Set()); setTextCols(new Set()); setError(""); setChrono(false); setTimeCol(""); }, [target, dsId]);
  const toggleText = (c) => {
    const next = new Set(textCols);
    next.has(c) ? next.delete(c) : next.add(c);
    setTextCols(next);
  };
  // Colonnes capables d'ordonner les lignes dans le temps : dates en priorité, puis nombres (ex. une année).
  const timeOptions = (info?.columns || [])
    .filter((c) => c.name !== target && (c.kind === "date" || c.kind === "numeric"))
    .sort((a, b) => (a.kind === "date" ? 0 : 1) - (b.kind === "date" ? 0 : 1));

  useEffect(() => {
    setClasses(null); setThrOn(false); setThrPos(""); setRare(null);
    if (dsId && target)
      api.dataset(dsId, target).then((i) => {
        if (i.suggested_task) setTask(i.suggested_task);
        setRare(i.rare || null);
        setClasses(i.target_classes || null);
        if (i.target_classes?.length === 2) setThrPos(i.target_classes[1].value);   // la plus rare
      }).catch(fail);
  }, [target]);
  const binary = task === "classification" && classes?.length === 2;

  useEffect(() => {
    api.algorithms(task).then((a) => {
      setAlgos(a); setAlgoId(a[0]?.id || ""); setAutoPick(new Set(a.map((x) => x.id)));
    }).catch(fail);
  }, [task]);

  const isAuto = algoId === "auto";
  // Choix automatique : pseudo-algorithme sans paramètres, pondération et recherche possibles.
  const AUTO = { id: "auto", params: {}, balance: true, search_space: { auto: [] } };
  const algo = isAuto ? AUTO : algos.find((a) => a.id === algoId);
  const toggleAuto = (id) => {
    const next = new Set(autoPick);
    next.has(id) ? next.delete(id) : next.add(id);
    setAutoPick(next);
  };
  useEffect(() => { setBalance(false); setSearchOn(false); }, [algoId, task]);
  // Fuites de données : chaque colonne seule, sur la partie entraînement du découpage choisi.
  useEffect(() => {
    setLeak(null);
    if (!dsId || !target || (chrono && !timeCol)) return;
    let stale = false;
    const t = setTimeout(() => {
      setLeak("…");
      api.leakCheck(dsId, {
        target, task, test_size: testSize,
        split: chrono ? { method: "chronological", time_column: timeCol } : null,
      }).then((r) => { if (!stale) setLeak(r); }).catch(() => { if (!stale) setLeak(null); });
    }, 400);
    return () => { stale = true; clearTimeout(t); };
  }, [dsId, target, task, testSize, chrono, timeCol]);
  const leakOf = (name) => (leak?.columns || []).find((c) => c.name === name);
  const leaking = (leak?.columns || []).filter((c) => c.suspect && !excluded.has(c.name));
  const rareOf = (name) => (rare?.columns || []).find((c) => c.name === name);
  const rareUsed = (rare?.columns || []).filter((c) => !excluded.has(c.name));
  const rareClasses = task === "classification" ? rare?.target : null;
  const listCats = (items) => items.map((x) => `${x.value} (${x.count})`).join(", ");
  useEffect(() => {
    if (!algo) return;
    setParams(Object.fromEntries(Object.entries(algo.params).map(([k, s]) => [k, s.default ?? ""])));
  }, [algoId, algos]);

  const onUpload = async (file, sheet) => {
    setError("");
    try {
      const { id } = await api.uploadDataset(file, sheet);
      setDatasets(await api.datasets());
      setDsId(id);
    } catch (err) { fail(err); }
  };

  const removeDataset = async () => {
    if (!window.confirm(`Supprimer le dataset « ${dsId} » ? Les modèles déjà entraînés sont conservés.`)) return;
    try {
      await api.deleteDataset(dsId);
      setDatasets(await api.datasets());
      setDsId("");
    } catch (err) { fail(err); }
  };

  const toggleColumn = (c) => {
    const next = new Set(excluded);
    next.has(c) ? next.delete(c) : next.add(c);
    setExcluded(next);
  };

  const ITER_BOUNDS = { optuna: [10, 200, 50], random: [5, 50, 20] };   // min, max, valeur proposée
  const changeMethod = (m) => { setSearchMethod(m); setNIter(ITER_BOUNDS[m][2]); };
  const searchSpec = () => (searchOn ? { method: searchMethod, n_iter: Number(nIter), cv: Number(cv) } : null);
  // « Optimiser les paramètres » : recherche Optuna, puis entraînement final avec les paramètres trouvés.
  const optimize = () => {
    const n = searchOn && searchMethod === "optuna" ? Number(nIter) : ITER_BOUNDS.optuna[2];
    setSearchOn(true);
    if (searchMethod !== "optuna") changeMethod("optuna");
    submit({ method: "optuna", n_iter: n, cv: Number(cv) });
  };

  const submit = async (search = searchSpec()) => {
    setBusy(true); setError(""); setNotice(""); setStatus("Envoi…"); setProgress(null);
    try {
      const { job_id } = await api.train({
        dataset_id: dsId, target, algorithm: algoId, task,
        model_name: name, params, test_size: testSize,
        exclude_columns: [...excluded],
        text_columns: [...textCols],
        balance_classes: balance,
        auto: isAuto ? {
          algorithms: autoPick.size === algos.length ? [] : algos.filter((a) => autoPick.has(a.id)).map((a) => a.id),
          cv: Number(autoCv),
        } : null,
        search,
        split: chrono ? { method: "chronological", time_column: timeCol } : null,
        threshold: thrOn && binary ? {
          method: thrMethod, positive_class: thrPos,
          value: thrMethod === "manual" ? Number(String(thrValue).replace(",", ".")) : null,
          min_recall: thrMethod === "recall" ? Number(thrRecall) / 100 : null,
          fn_cost: thrMethod === "cost" ? Number(String(thrCost).replace(",", ".")) : null,
        } : null,
      });
      setJobId(job_id);
      const t0 = Date.now();
      let lost = null; // moment où le serveur est devenu injoignable (redémarrage…)
      for (;;) {
        let job;
        try {
          job = await api.job(job_id);
          lost = null;
        } catch (err) {
          if (!err.unreachable) throw err;
          lost = lost ?? Date.now();
          if (Date.now() - lost > 60000) throw err;
          setStatus("Serveur injoignable, nouvel essai…");
          await new Promise((r) => setTimeout(r, 2000));
          continue;
        }
        if (job.status === "done") return onTrained(`${job.result.name}/${job.result.version}`);
        if (job.status === "error") throw new Error(job.error);
        if (job.status === "cancelled") { setNotice(job.error); return; }
        const s = Math.round((Date.now() - t0) / 1000);
        const p = job.progress;
        setProgress(p ?? null);
        setStatus(job.cancel_requested ? `Annulation… ${s} s`
          : job.status === "queued" ? `En attente… ${s} s`
          : p?.method === "optuna" && p.phase === "search" ? `Optimisation : essai ${p.trial}/${p.n_trials}… ${s} s`
          : p?.phase === "final" ? `Entraînement final… ${s} s`
          : `Entraînement en cours… ${s} s`);
        await new Promise((r) => setTimeout(r, 1000));
      }
    } catch (err) { fail(err); }
    finally { setBusy(false); setStatus(""); setJobId(null); setProgress(null); }
  };

  const cancel = async () => {
    try { await api.cancelJob(jobId); } catch (e) { fail(e); }
  };

  const ready = dsId && target && algoId && name.trim() && (!chrono || timeCol) && (!isAuto || autoPick.size >= 2);

  return (
    <section>
      <h2>Entraîner un modèle</h2>

      <fieldset>
        <legend>Données</legend>
        <div className="row">
          <label>
            <span>Dataset</span>
            <select value={dsId} onChange={(e) => setDsId(e.target.value)}>
              <option value="">— choisir —</option>
              {datasets.map((d) => <option key={d}>{d}</option>)}
            </select>
          </label>
          {dsId && <button className="ghost danger self-end" onClick={removeDataset}>Supprimer ce dataset</button>}
          <label>
            <span>Ou importer un CSV ou un fichier Excel</span>
            <FileWithSheet onFile={onUpload} onError={fail} />
          </label>
        </div>

        {info && (
          <>
            <p className="muted">{info.n_rows} lignes, {info.columns.length} colonnes</p>
            <div className="scroll">
              <table>
                <thead><tr>{info.columns.map((c) => <th key={c.name}>{c.name}</th>)}</tr></thead>
                <tbody>
                  {info.preview.map((r, i) => (
                    <tr key={i}>{info.columns.map((c) => <td key={c.name}>{String(r[c.name] ?? "")}</td>)}</tr>
                  ))}
                </tbody>
              </table>
            </div>
            <div className="row">
              <label>
                <span>Colonne à prédire</span>
                <select value={target} onChange={(e) => setTarget(e.target.value)}>
                  <option value="">— choisir —</option>
                  {info.columns.map((c) => <option key={c.name}>{c.name}</option>)}
                </select>
              </label>
              <label>
                <span>Type de problème</span>
                <select value={task} onChange={(e) => setTask(e.target.value)}>
                  <option value="classification">Classification</option>
                  <option value="regression">Régression</option>
                </select>
              </label>
            </div>
            {target && (
              <>
                <h4>Colonnes utilisées pour prédire « {target} »</h4>
                <p className="muted">
                  Décoche ce qui ne doit pas influencer le modèle : un identifiant, ou une colonne qui n'existera pas
                  au moment de la prédiction ou qui révèle la réponse.
                </p>
                {leaking.length > 0 && (
                  <p className="warn-box" role="status">
                    {leaking.length > 1 ? "Ces colonnes donnent" : "Cette colonne donne"} presque la réponse à elle{leaking.length > 1 ? "s" : ""} seule{leaking.length > 1 ? "s" : ""} :{" "}
                    <strong>{leaking.map((c) => c.name).join(", ")}</strong>. {leaking.length > 1 ? "Seront-elles connues" : "Sera-t-elle connue"} au
                    moment de prédire ? Si non, c’est une fuite de données : décoche-{leaking.length > 1 ? "les" : "la"}, sinon le modèle paraîtra
                    excellent au test puis se trompera en vrai.
                  </p>
                )}
                {(rareUsed.length > 0 || rareClasses) && (
                  <div className="warn-box" role="status">
                    <p>Catégories très rares : le modèle ne peut presque rien en apprendre. Avec quelques lignes, elles
                      peuvent tomber toutes dans le jeu de test (le modèle ne les a jamais vues) ou toutes dans
                      l’entraînement (il en tire une règle de 2 ou 3 exemples, souvent du hasard).</p>
                    <ul>
                      {rareUsed.map((c) => (
                        <li key={c.name}>
                          <strong>{c.name}</strong> : {c.n_rare} catégorie{c.n_rare > 1 ? "s" : ""} sur {c.n_categories} ont
                          moins de {rare.min_count} lignes ({listCats(c.categories)}{c.n_rare > c.categories.length ? ", …" : ""}),
                          soit {fmt(c.share * 100)} % des lignes.
                        </li>
                      ))}
                      {rareClasses && (
                        <li>
                          <strong>{target}</strong> (à prédire) : classe{rareClasses.n_rare > 1 ? "s" : ""} de moins
                          de {rareClasses.min_count} lignes ({listCats(rareClasses.classes)}).{" "}
                          {rareClasses.n_rare > 1
                            ? "Elles seront mal prédites, et leur score de test repose sur une ou deux lignes."
                            : "Elle sera mal prédite, et son score de test repose sur une ou deux lignes."}
                        </li>
                      )}
                    </ul>
                    <p>Pistes : regroupe-les dans ta source (par exemple en « autre »), ajoute des lignes, ou décoche la
                      colonne si elle compte peu{rareClasses ? " ; pour une classe rare, « Pondérer les classes » aide un peu" : ""}.
                      Ce n’est qu’un signal : l’entraînement reste possible.</p>
                  </div>
                )}
                {leak === "…" && <p className="muted">Recherche de fuites de données…</p>}
                {leak?.skipped && <p className="muted">Recherche de fuites impossible : {leak.skipped}</p>}
                {leak?.columns && !leak.skipped && !leaking.length && leak.columns.length > 0 && (
                  <p className="muted">
                    Aucune colonne ne donne la réponse à elle seule (la plus parlante, « {leak.columns[0].name} », atteint {fmt(leak.columns[0].score)} sur 1).
                  </p>
                )}
                <div className="grid cols">
                  {info.columns.filter((c) => c.name !== target).map((c) => (
                    <label key={c.name} className="check col">
                      {c.text_candidate ? (
                        <input type="checkbox" checked={textCols.has(c.name)} onChange={() => toggleText(c.name)} />
                      ) : (
                        <input type="checkbox" checked={!c.auto_ignore && !excluded.has(c.name)}
                          disabled={!!c.auto_ignore} onChange={() => toggleColumn(c.name)} />
                      )}
                      <span>
                        {c.name}
                        {c.text_candidate && (textCols.has(c.name)
                          ? <small> — texte libre, lu en mots-clés (les 500 mots les plus fréquents)</small>
                          : <small> — texte libre : coche-la pour l’utiliser en mots-clés</small>)}
                        {c.auto_ignore && !c.text_candidate && <small> — ignorée automatiquement : {c.auto_ignore}</small>}
                        {!c.auto_ignore && c.kind === "date" && <small> — date : utilisée comme année, mois et jour de la semaine</small>}
                        {rareOf(c.name) && !c.auto_ignore && (
                          <small className="warn-inline"> — {rareOf(c.name).n_rare} catégorie{rareOf(c.name).n_rare > 1 ? "s" : ""} très rare{rareOf(c.name).n_rare > 1 ? "s" : ""}</small>
                        )}
                        {leakOf(c.name)?.suspect && (
                          <small className="warn-inline"> — fuite probable : seule, elle prédit la réponse ({fmt(leakOf(c.name).score)} sur 1)</small>
                        )}
                      </span>
                    </label>
                  ))}
                </div>
              </>
            )}
          </>
        )}
      </fieldset>

      <fieldset>
        <legend>Modèle</legend>
        <label>
          <span>Algorithme</span>
          <select value={algoId} onChange={(e) => setAlgoId(e.target.value)}>
            <option value="auto">Automatique : essayer plusieurs algorithmes</option>
            {algos.map((a) => <option key={a.id} value={a.id}>{a.label}</option>)}
          </select>
        </label>
        {isAuto && (
          <>
            <p className="muted">
              Chaque algorithme coché est évalué avec ses réglages par défaut, par validation croisée sur la partie
              entraînement ; le meilleur est gardé. Le jeu de test ne sert qu’à mesurer le modèle retenu.
              {balance && " Avec la pondération, les algorithmes qui ne la gèrent pas sont écartés."}
            </p>
            <div className="grid cols">
              {algos.map((a) => (
                <label key={a.id} className="check col">
                  <input type="checkbox" checked={autoPick.has(a.id)} onChange={() => toggleAuto(a.id)} />
                  <span>{a.label}</span>
                </label>
              ))}
            </div>
            {autoPick.size < 2 && <p className="muted">Coche au moins 2 algorithmes.</p>}
            <label>
              <span>Découpes de validation croisée</span>
              <input type="number" min="3" max="10" value={autoCv} onChange={(e) => setAutoCv(e.target.value)} />
            </label>
          </>
        )}
        {algo && !searchOn && (
          <div className="grid">
            {Object.entries(algo.params).map(([k, s]) => (
              <ParamField key={k} name={k} spec={s} value={params[k]}
                onChange={(v) => setParams((p) => ({ ...p, [k]: v }))} />
            ))}
          </div>
        )}
        {algo && task === "classification" && (
          <label className="check col">
            <input type="checkbox" checked={balance} disabled={!algo.balance} onChange={(e) => setBalance(e.target.checked)} />
            <span>
              Pondérer les classes
              <small> — {algo.balance
                ? "à cocher si une classe est rare : le modèle se concentre davantage sur elle."
                : "indisponible pour cet algorithme."}</small>
            </span>
          </label>
        )}
        {algo && binary && (
          <>
            <label className="check col">
              <input type="checkbox" checked={thrOn} onChange={(e) => setThrOn(e.target.checked)} />
              <span>
                Régler le seuil de décision
                <small> — par défaut, le modèle répond « {thrPos} » quand il en est sûr à plus de 50 %. Tu peux le rendre plus
                  sensible (rater moins de cas, plus de fausses alertes) ou plus prudent. Choisi sur l’entraînement, jamais sur le test.</small>
              </span>
            </label>
            {thrOn && (
              <div className="row">
                <label>
                  <span>Classe surveillée</span>
                  <select value={thrPos} onChange={(e) => setThrPos(e.target.value)}>
                    {classes.map((c) => <option key={c.value} value={c.value}>{c.value} ({c.count} lignes)</option>)}
                  </select>
                </label>
                <label>
                  <span>Objectif</span>
                  <select value={thrMethod} onChange={(e) => setThrMethod(e.target.value)}>
                    <option value="f1">Meilleur équilibre précision / rappel</option>
                    <option value="recall">Rater peu de « {thrPos} » (rappel minimum)</option>
                    <option value="cost">Tenir compte du coût d’un « {thrPos} » raté</option>
                    <option value="manual">Fixer le seuil à la main</option>
                  </select>
                </label>
                {thrMethod === "recall" && (
                  <label>
                    <span>Part des « {thrPos} » à repérer au minimum (%)</span>
                    <input type="number" min="1" max="100" value={thrRecall} onChange={(e) => setThrRecall(e.target.value)} />
                  </label>
                )}
                {thrMethod === "cost" && (
                  <label>
                    <span>Un « {thrPos} » raté coûte combien de fausses alertes ?</span>
                    <input type="text" inputMode="decimal" value={thrCost} onChange={(e) => setThrCost(e.target.value)} />
                  </label>
                )}
                {thrMethod === "manual" && (
                  <label>
                    <span>Seuil (entre 0,01 et 0,99)</span>
                    <input type="text" inputMode="decimal" value={thrValue} onChange={(e) => setThrValue(e.target.value)} />
                  </label>
                )}
              </div>
            )}
          </>
        )}
        {algo && Object.keys(algo.search_space).length > 0 && (
          <>
            <label className="check col">
              <input type="checkbox" checked={searchOn} onChange={(e) => setSearchOn(e.target.checked)} />
              <span>
                Rechercher automatiquement les meilleurs paramètres
                <small> — teste des combinaisons par validation croisée sur les données d'entraînement ; plus long.</small>
              </span>
            </label>
            {searchOn && (
              <>
                <p className="muted">
                  {searchMethod === "optuna"
                    ? "Optuna choisit chaque essai d’après les précédents (recherche bayésienne) : il trouve en général de meilleurs réglages que des combinaisons tirées au hasard, pour le même nombre d’essais. "
                    : "Des combinaisons sont tirées au hasard dans une grille de valeurs. "}
                  {isAuto ? "Les paramètres de l’algorithme retenu sont ensuite affinés."
                    : searchMethod === "optuna" ? <>Plages explorées : {describeSpace(algo.optuna_space)}.
                      Les valeurs du formulaire servent de point de départ : elles sont gardées si aucun essai ne fait mieux.</>
                    : <>Paramètres explorés : {Object.entries(algo.search_space).map(([k, v]) => `${k} (${v.map((x) => x ?? "aucune limite").join(", ")})`).join(" ; ")}.
                  Les valeurs saisies à la main sont remplacées.</>}
                </p>
                <div className="row">
                  <label>
                    <span>Méthode</span>
                    <select value={searchMethod} onChange={(e) => changeMethod(e.target.value)}>
                      <option value="optuna">Optuna (bayésienne, recommandé)</option>
                      <option value="random">Aléatoire (grille de valeurs)</option>
                    </select>
                  </label>
                  <label>
                    <span>{searchMethod === "optuna" ? "Nombre d’essais" : "Nombre de combinaisons testées"}</span>
                    <input type="number" min={ITER_BOUNDS[searchMethod][0]} max={ITER_BOUNDS[searchMethod][1]}
                      value={nIter} onChange={(e) => setNIter(e.target.value)} />
                  </label>
                  <label>
                    <span>Découpes de validation croisée</span>
                    <input type="number" min="3" max="10" value={cv} onChange={(e) => setCv(e.target.value)} />
                  </label>
                </div>
              </>
            )}
          </>
        )}
        {target && timeOptions.length > 0 && (
          <>
            <label className="check col">
              <input type="checkbox" checked={chrono} onChange={(e) => {
                setChrono(e.target.checked);
                if (e.target.checked && !timeCol) setTimeCol(timeOptions[0].name);
              }} />
              <span>
                Découpage chronologique
                <small> — pour des données qui évoluent dans le temps (ventes, prix, fréquentation) : le modèle apprend
                  sur le passé et il est testé sur la période la plus récente, comme en conditions réelles.</small>
              </span>
            </label>
            {chrono && (
              <label>
                <span>Colonne de temps</span>
                <select value={timeCol} onChange={(e) => setTimeCol(e.target.value)}>
                  {timeOptions.map((c) => (
                    <option key={c.name} value={c.name}>{c.name} ({c.kind === "date" ? "date" : "nombre"})</option>
                  ))}
                </select>
              </label>
            )}
          </>
        )}
        <label>
          <span>
            {chrono ? "Part la plus récente réservée au test" : "Part réservée au test"} : {Math.round(testSize * 100)} %
          </span>
          <input type="range" min="0.1" max="0.5" step="0.05" value={testSize}
            onChange={(e) => setTestSize(Number(e.target.value))} />
        </label>
      </fieldset>

      <fieldset>
        <legend>Enregistrement</legend>
        <label>
          <span>Nom du modèle (chaque entraînement crée une nouvelle version)</span>
          <input value={name} onChange={(e) => setName(e.target.value)} placeholder="ex. prix-maisons" />
        </label>
      </fieldset>

      {error && <p className="error" role="alert">{error}</p>}
      {busy && <OptunaProgress p={progress} />}
      {busy && <p className="muted" aria-live="polite">Tu peux changer de page : l’entraînement continue sur le serveur et le modèle apparaîtra dans « Modèles ».</p>}
      {notice && <p className="muted" role="status">{notice}</p>}
      <div className="actions">
        <button className="primary" disabled={!ready || busy} onClick={() => submit()}>
          {busy ? status : "Entraîner"}
        </button>
        {!busy && algo && Object.keys(algo.search_space).length > 0 && (
          <button disabled={!ready} onClick={optimize}
            title="Cherche les meilleurs paramètres avec Optuna (validation croisée sur l’entraînement), puis entraîne le modèle avec eux">
            Optimiser les paramètres
          </button>
        )}
        {busy && jobId && <button className="ghost danger" onClick={cancel}>Annuler</button>}
      </div>
      <RecentJobs refresh={busy} />
    </section>
  );
}
