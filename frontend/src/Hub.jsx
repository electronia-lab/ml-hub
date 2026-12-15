import { useEffect, useState } from "react";
import Retrain from "./Retrain.jsx";
import Ensemble from "./Ensemble.jsx";
import SideBySide from "./SideBySide.jsx";
import Schedule from "./Schedule.jsx";
import DriftAlerts from "./DriftAlerts.jsx";
import Comments from "./Comments.jsx";
import ABTest from "./ABTest.jsx";
import ApiUsage from "./ApiUsage.jsx";
import { api, can, fmt, fmtParams, METRIC_LABELS, scoringLabel } from "./api.js";
import Metrics from "./Metrics.jsx";
import Importance from "./Importance.jsx";
import Threshold from "./Threshold.jsx";
import ImportModel from "./ImportModel.jsx";
import Datasets from "./Datasets.jsx";
import History from "./History.jsx";

const mainMetric = (c) => (c.task === "classification" ? ["accuracy", c.metrics.accuracy] : ["r2", c.metrics.r2]);

// Données exactes de l'entraînement (copie figée côté serveur) : empreinte, téléchargement, réimport.
function TrainingData({ card, manage, onError, onRestored }) {
  const [restored, setRestored] = useState("");
  useEffect(() => setRestored(""), [card.name, card.version]);
  if (!card.dataset_sha256) return null;
  const size = card.dataset_bytes != null ? ` · ${fmt(card.dataset_bytes / 1e6)} Mo` : "";
  const restore = () => api.restoreModelDataset(card.name, card.version)
    .then((r) => { setRestored(r.dataset_id); onRestored?.(); }).catch((e) => onError(e.message));
  return (
    <p className="muted small">
      Données d’entraînement gardées telles quelles : empreinte <code title={card.dataset_sha256}>{card.dataset_sha256.slice(0, 12)}</code>{size}
      {manage && <>
        {" · "}<button className="link" onClick={() => api.modelDataset(card.name, card.version, card.dataset).catch((e) => onError(e.message))}>Télécharger</button>
        {" · "}<button className="link" onClick={restore} title="Recrée un dataset identique, pour réentraîner à l’identique">Réimporter comme dataset</button>
      </>}
      {restored && <> · réimporté sous « {restored} » (choisis-le dans « Entraîner » ou « Réentraîner… »)</>}
    </p>
  );
}

export default function Hub({ user, refresh, initial, onPredict, onChanged }) {
  // Droits du compte connecté (tout est permis sans authentification) : on masque ce qui serait refusé.
  const manage = can(user, "train"), admin = can(user, "admin");
  const [cards, setCards] = useState(null);
  const [open, setOpen] = useState(initial || null);
  const [error, setError] = useState("");
  const [actionError, setActionError] = useState("");
  const [compareWith, setCompareWith] = useState(null);
  const [drifting, setDrifting] = useState(new Set());   // modèles avec des alertes de dérive non vues   // null : fermé ; "" : version par défaut ; "nom/version"

  useEffect(() => {
    api.models().then(setCards).catch((e) => setError(e.message));
    api.allDriftAlerts().then((a) => setDrifting(new Set(a.map((x) => x.model_name)))).catch(() => {});
  }, [refresh]);
  useEffect(() => { if (initial) setOpen(initial); }, [initial]);
  useEffect(() => { setCompareWith(null); }, [open]);
  const imported = (key) => { setOpen(key); onChanged(); };

  if (error) return <p className="error" role="alert">{error}</p>;
  if (!cards) return <p className="muted">Chargement…</p>;
  if (!cards.length)
    return (
      <section>
        <h2>Modèles</h2>
        <p>Aucun modèle pour l’instant.{manage && " Entraîne-en un depuis la page « Entraîner », ou importe-le."}</p>
        {admin && <ImportModel onImported={imported} />}
        {manage && <Datasets cards={cards} refresh={refresh} />}
      </section>
    );

  const act = async (fn) => {
    setActionError("");
    try { await fn(); onChanged(); } catch (e) { setActionError(e.message); }
  };
  const remove = (c) => {
    if (!window.confirm(`Supprimer ${c.name} v${c.version} ? Cette action est définitive.`)) return;
    act(async () => { await api.deleteModel(c.name, c.version); setOpen(null); });
  };
  const removeAll = (c, n) => {
    if (!window.confirm(`Supprimer les ${n} versions de ${c.name} ? Cette action est définitive.`)) return;
    act(async () => { await api.deleteModelAll(c.name); setOpen(null); });
  };
  const rename = (c) => {
    const n = window.prompt("Nouveau nom (toutes les versions de ce modèle seront renommées) :", c.name);
    if (!n || !n.trim() || n.trim() === c.name) return;
    act(async () => { const r = await api.renameModel(c.name, n.trim()); setOpen(`${r.name}/${c.version}`); });
  };

  const key = (c) => `${c.name}/${c.version}`;
  const current = cards.find((c) => key(c) === open);
  const versionCount = current ? cards.filter((c) => c.name === current.name).length : 0;

  return (
    <section>
      <div className="title-row">
        <h2>Modèles</h2>
        {admin && <ImportModel onImported={imported} />}
      </div>
      <div className="scroll">
        <table className="list">
          <thead>
            <tr><th>Modèle</th><th>Algorithme</th><th>Type</th><th>Cible</th><th>Score</th><th>Créé le</th></tr>
          </thead>
          <tbody>
            {cards.map((c) => {
              const [m, v] = mainMetric(c);
              return (
                <tr key={key(c)} className={open === key(c) ? "sel" : ""}>
                  <td><button className="link" onClick={() => setOpen(key(c))}>{c.name} · v{c.version}</button>
                    {c.promoted && <span className="badge"> par défaut</span>}
                    {drifting.has(c.name) && <span className="badge warn-inline" title="Alertes de dérive à voir dans la fiche"> dérive</span>}</td>
                  <td>{c.algorithm}</td>
                  <td>{c.task === "classification" ? "classification" : "régression"}</td>
                  <td>{c.target}</td>
                  <td>{METRIC_LABELS[m]} {fmt(v)}</td>
                  <td>{c.created_at.replace("T", " ")}</td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>

      {current && (
        <article className="card">
          <header>
            <h3>{current.name} · v{current.version}{current.promoted && <span className="badge"> par défaut</span>}</h3>
            <div className="actions">
              <button className="ghost" onClick={() => setCompareWith(compareWith == null ? "" : null)}
                aria-expanded={compareWith != null}>Comparer avec…</button>
              <button className="ghost" onClick={() => api.openReport(current.name, current.version).catch((e) => setActionError(e.message))}>Rapport</button>
              {manage && <>
              <button className="ghost" onClick={() => api.exportModel(current.name, current.version).catch((e) => setActionError(e.message))}>Exporter (.zip)</button>
              {current.promoted
                ? <button className="ghost" onClick={() => act(() => api.unpromote(current.name))}>Retirer « par défaut »</button>
                : <button className="ghost" onClick={() => act(() => api.promote(current.name, current.version))}
                    title="Prédire proposera cette version en premier">Promouvoir</button>}
              <button className="ghost" onClick={() => rename(current)}>Renommer</button>
              <button className="ghost danger" onClick={() => remove(current)}>
                {versionCount > 1 ? `Supprimer la v${current.version}` : "Supprimer"}
              </button>
              {versionCount > 1 && (
                <button className="ghost danger" onClick={() => removeAll(current, versionCount)}>
                  Supprimer les {versionCount} versions
                </button>
              )}
              </>}
              <button className="primary" onClick={() => onPredict(key(current))}>Faire une prédiction</button>
            </div>
          </header>
          {actionError && <p className="error" role="alert">{actionError}</p>}
          <p className="muted">
            {current.external
              ? <>Modèle importé ({current.external.class}, fichier {current.external.file}) · évalué sur {current.external.rows} lignes du dataset {current.external.evaluated_on}, qui ont pu servir à l’entraîner</>
              : <>Dataset {current.dataset} · {current.n_train} lignes d’entraînement · {current.n_test} de test</>}
            {current.train_seconds != null && <> · entraîné en {fmt(current.train_seconds)} s</>}
            {current.created_by && <> par {current.created_by}</>}
            {current.retrained_from && <> · réentraînement de la v{current.retrained_from.version} (dataset {current.retrained_from.dataset ?? "inconnu"})</>}
          </p>
          <TrainingData card={current} manage={manage} onError={setActionError} onRestored={onChanged} />
          <DriftAlerts name={current.name} refresh={refresh}
            onSeen={() => setDrifting((s) => { const n = new Set(s); n.delete(current.name); return n; })} />
          {compareWith != null && (
            <SideBySide card={current} cards={cards} initial={compareWith} onClose={() => setCompareWith(null)}
              onOpen={setOpen} />
          )}
          {versionCount > 1 && (
            <History name={current.name} current={current.version} refresh={refresh} onOpen={setOpen}
              onCompare={(k) => setCompareWith(k)} />
          )}
          {manage && !current.external && <Retrain card={current} onDone={(k) => { setOpen(k); onChanged(); }} />}
          <Comments card={current} user={user} />
          <ABTest card={current} cards={cards} manage={manage} onChanged={onChanged} />
          {!current.external && <Schedule card={current} canEdit={manage} />}
          {manage && <Ensemble card={current} cards={cards} onDone={(k) => { setOpen(k); onChanged(); }} />}
          <ApiUsage card={current} />
          <h4>{current.external ? `Résultats sur le dataset ${current.external.evaluated_on}` : "Résultats sur le jeu de test"}</h4>
          <Metrics card={current} />
          {current.imported_from && (
            <p className="muted">
              Importé le {current.imported_from.imported_at?.replace("T", " ")} (à l’origine
              {" "}{current.imported_from.name} v{current.imported_from.version}, créé le {current.imported_from.created_at?.replace("T", " ")}).
            </p>
          )}
          {current.split?.method === "chronological" && (
            <p className="muted">
              Découpage chronologique sur « {current.split.time_column} » : entraînement du {current.split.train_period.map(fmt).join(" au ")},
              test du {current.split.test_period.map(fmt).join(" au ")}
              {current.split.n_dropped > 0 && ` (${current.split.n_dropped} lignes sans valeur de temps écartées)`}.
            </p>
          )}
          {current.split?.warning && <p className="warn" role="status">{current.split.warning}</p>}
          {current.leakage?.suspects?.length > 0 && (
            <p className="warn-box" role="status">
              Fuite de données possible : {current.leakage.suspects.map((s) => `${s.name} (${fmt(s.score)} sur 1 à elle seule)`).join(", ")}.
              Si {current.leakage.suspects.length > 1 ? "ces colonnes ne sont pas connues" : "cette colonne n’est pas connue"} au moment de prédire, le score de test est trop
              optimiste : réentraîne sans {current.leakage.suspects.length > 1 ? "elles" : "elle"}.
            </p>
          )}
          {current.balance_classes && <p className="muted">Classes pondérées à l’entraînement.</p>}
          {current.threshold && (
            <>
              <h4>Seuil de décision</h4>
              <Threshold t={current.threshold} />
            </>
          )}
          {current.ensemble && (
            <>
              <h4>Membres de l’ensemble</h4>
              <p className="muted">
                {current.ensemble.voting === "soft" ? "Moyenne des probabilités des membres (vote souple)."
                  : current.ensemble.voting === "hard" ? "Vote majoritaire des membres."
                  : "Moyenne des prédictions des membres."}
                {" "}Score de chaque membre, entraîné dans l’ensemble, sur le même jeu de test (pour information).
              </p>
              <div className="scroll">
                <table>
                  <thead><tr><th>Membre</th><th>Paramètres</th>
                    {current.task === "classification" ? <><th>Accuracy</th><th>F1</th></> : <><th>R²</th><th>RMSE</th></>}</tr></thead>
                  <tbody>
                    {current.ensemble.members.map((m, i) => (
                      <tr key={i}><td>{m.label || m.algorithm}</td>
                        <td>{fmtParams(Object.fromEntries(Object.entries(m.params || {}).filter(([k]) => k !== "random_state"))) || "défaut"}</td>
                        {current.task === "classification"
                          ? <><td>{fmt(m.accuracy)}</td><td>{fmt(m.f1)}</td></>
                          : <><td>{fmt(m.r2)}</td><td>{fmt(m.rmse)}</td></>}</tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </>
          )}
          <h4>Importance des variables</h4>
          <Importance data={current.feature_importance} />
          {current.auto_selection && (
            <>
              <h4>Choix automatique de l’algorithme</h4>
              <p className="muted">
                Chaque algorithme, avec ses réglages par défaut, a été évalué en validation croisée ({current.auto_selection.cv} découpes,
                critère « {current.auto_selection.scoring} ») sur la partie entraînement. Le jeu de test n’a pas servi à choisir.
              </p>
              <div className="scroll">
                <table>
                  <thead><tr><th>Rang</th><th>Algorithme</th><th>Score</th><th>Écart-type</th><th>Durée</th></tr></thead>
                  <tbody>
                    {current.auto_selection.results.map((r, i) => (
                      <tr key={r.algorithm}>
                        {r.skipped ? (
                          <><td>—</td><td>{r.label}</td><td colSpan={3} className="muted">écarté : {r.skipped}</td></>
                        ) : (
                          <><td>{i + 1}</td><td>{r.algorithm === current.auto_selection.chosen ? <strong>{r.label} (retenu)</strong> : r.label}</td>
                            <td>{fmt(r.mean)}</td><td>{fmt(r.std)}</td><td>{fmt(r.seconds)} s</td></>
                        )}
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </>
          )}
          {current.search && (
            <>
              {current.search.method === "optuna" ? (
                <>
                  <h4>Optimisation des paramètres (Optuna)</h4>
                  <dl className="optuna-summary">
                    <dt>Essais</dt>
                    <dd>{current.search.n_trials}{current.search.n_failed > 0 && ` (dont ${current.search.n_failed} en échec)`} × {current.search.cv} découpes</dd>
                    <dt>{scoringLabel(current.search.scoring)} de départ</dt>
                    <dd>{fmt(current.search.baseline_cv_mean)} (paramètres du formulaire)</dd>
                    <dt>Meilleur {scoringLabel(current.search.scoring)}</dt>
                    <dd>{fmt(current.search.cv_mean)} (± {fmt(current.search.cv_std)})</dd>
                    <dt>Gain de {scoringLabel(current.search.scoring)}</dt>
                    <dd><strong>{current.search.scoring?.startsWith("neg_") ? "−" : "+"}{fmt(current.search.gain)}</strong></dd>
                  </dl>
                  <p className="muted">
                    Scores en validation croisée sur les données d’entraînement ({fmt(current.search.seconds)} s de recherche).
                    {current.search.kept_baseline && " Aucun essai n’a fait mieux : les paramètres de départ sont gardés."}
                    {" "}Le score du jeu de test ci-dessus n’a pas servi à choisir les paramètres.
                  </p>
                </>
              ) : (
                <>
                  <h4>Recherche de paramètres</h4>
                  <p className="muted">
                    {current.search.n_iter} combinaisons × {current.search.cv} découpes = {current.search.n_fits} entraînements,
                    critère « {current.search.scoring} ». Meilleur score en validation croisée : {fmt(current.search.cv_mean)} (± {fmt(current.search.cv_std)}).
                    Le score du jeu de test ci-dessus n’a pas servi à choisir les paramètres.
                  </p>
                </>
              )}
              <div className="scroll">
                <table>
                  <thead><tr><th>Rang</th><th>Paramètres</th><th>Score</th><th>Écart-type</th></tr></thead>
                  <tbody>
                    {current.search.top.map((t, i) => (
                      <tr key={i}><td>{i + 1}</td><td>{fmtParams(t.params)}</td><td>{fmt(t.mean)}</td><td>{fmt(t.std)}</td></tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </>
          )}
          <h4>Paramètres</h4>
          <pre>{JSON.stringify(current.params, null, 2)}</pre>
          {current.ignored_columns?.length > 0 && (
            <>
              <h4>Colonnes ignorées à l’entraînement</h4>
              <ul className="features">
                {current.ignored_columns.map((c) => <li key={c.name}><strong>{c.name}</strong> : {c.reason}</li>)}
              </ul>
            </>
          )}
          <h4>Colonnes attendues</h4>
          <ul className="features">
            {current.features.map((f) => (
              <li key={f.name}>
                <strong>{f.name}</strong>{" "}
                {f.type === "numeric" ? `nombre (${fmt(f.min)} à ${fmt(f.max)})`
                  : f.type === "date" ? `date, du ${f.min} au ${f.max} (utilisée comme année, mois et jour de la semaine)`
                  : f.type === "text" ? "texte libre, lu en mots-clés"
                  : `catégorie (${f.values.length} valeurs)`}
              </li>
            ))}
          </ul>
        </article>
      )}
      {manage && <Datasets cards={cards} refresh={refresh} />}
    </section>
  );
}
