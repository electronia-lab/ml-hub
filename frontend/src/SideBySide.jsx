import { useEffect, useMemo, useState } from "react";
import { fmt } from "./api.js";
import Charts, { Curves, Legend } from "./Charts.jsx";
import { SPECS, valueOf } from "./Compare.jsx";
import { ConfusionMatrix } from "./Metrics.jsx";

// Deux versions côte à côte : mesures avec l'écart, résultats par classe, courbes superposées
// (ROC, précision / rappel) et matrices de confusion. A = la version ouverte, B = celle choisie.
const key = (c) => `${c.name}/${c.version}`;
const tag = (c) => `${c.name} v${c.version}`;

function Delta({ a, b, better, who }) {
  if (a == null || b == null) return <td className="num">—</td>;
  const d = b - a;
  if (Math.abs(d) < 1e-12) return <td className="num muted">=</td>;
  const good = better === "max" ? d > 0 : d < 0;
  return (
    <td className={`num ${good ? "delta-good" : "delta-bad"}`} title={good ? `${who} fait mieux` : `${who} fait moins bien`}>
      {d > 0 ? "+" : "−"}{fmt(Math.abs(d))} {good ? "▲" : "▼"}
    </td>
  );
}

export default function SideBySide({ card, cards, initial, onClose, onOpen }) {
  // Versions comparables : même tâche et même cible ; celles du même modèle d'abord, les plus récentes en tête.
  const candidates = useMemo(() => cards
    .filter((c) => key(c) !== key(card) && c.task === card.task && c.target === card.target)
    .sort((x, y) => (x.name === card.name) === (y.name === card.name)
      ? x.name.localeCompare(y.name) || y.version - x.version
      : x.name === card.name ? -1 : 1), [cards, card]);
  const defaultOther = () => {
    if (initial && candidates.some((c) => key(c) === initial)) return initial;
    const prev = candidates.find((c) => c.name === card.name && c.version < card.version);
    return prev ? key(prev) : candidates[0] ? key(candidates[0]) : "";
  };
  const [other, setOther] = useState(defaultOther);
  useEffect(() => { setOther(defaultOther()); }, [key(card), initial]);
  const b = candidates.find((c) => key(c) === other);
  const a = card;
  const [cls, setCls] = useState(null);

  if (!candidates.length) {
    return (
      <section className="side-by-side">
        <header className="title-row"><h4>Comparer avec…</h4><button className="ghost" onClick={onClose}>Fermer</button></header>
        <p className="muted">Aucune autre version ne prédit « {card.target} » : entraînes-en une autre pour comparer.</p>
      </section>
    );
  }
  const specs = SPECS[a.task] || [];
  const sameTest = b && a.dataset === b.dataset && a.test_size === b.test_size && a.n_test === b.n_test
    && (a.split?.method || "random") === (b.split?.method || "random") && a.split?.time_column === b.split?.time_column;

  // Courbes superposées : une classe à la fois (celle qu'on choisit), A en bleu et B en orange.
  const curvesOf = (kind) => {
    if (!b || !a.plots?.[kind] || !b.plots?.[kind]) return null;
    const labels = a.plots[kind].map((c) => c.label).filter((l) => b.plots[kind].some((c) => c.label === l));
    if (!labels.length) return null;
    const l = labels.includes(cls) ? cls : labels[0];
    const pick = (c) => ({ ...c.plots[kind].find((x) => x.label === l), label: tag(c) });
    return { labels, label: l, curves: [pick(a), pick(b)] };
  };
  const roc = curvesOf("roc"), pr = curvesOf("pr");
  const perClass = a.metrics.per_class && b?.metrics.per_class
    ? a.metrics.per_class.filter((p) => b.metrics.per_class.some((q) => q.label === p.label)) : null;

  return (
    <section className="side-by-side">
      <header className="title-row">
        <h4>Comparaison : {tag(a)} et…</h4>
        <div className="actions">
          <select value={other} onChange={(e) => setOther(e.target.value)} aria-label="Version à comparer">
            {candidates.map((c) => (
              <option key={key(c)} value={key(c)}>{tag(c)} · {c.algorithm} · {c.created_at.slice(0, 10)}</option>
            ))}
          </select>
          {b && <button className="ghost" onClick={() => onOpen(key(b))} title={`Ouvrir la fiche de ${tag(b)}`}>Ouvrir</button>}
          <button className="ghost" onClick={onClose}>Fermer la comparaison</button>
        </div>
      </header>
      {b && (
        <>
          {!sameTest && (
            <p className="warn" role="status">
              Ces deux versions n’ont pas été mesurées sur le même jeu de test (dataset, part de test ou découpage
              différents) : l’écart reste indicatif. « Comparer » les départage par validation croisée sur les mêmes données.
            </p>
          )}
          <div className="scroll">
            <table className="cmp">
              <thead>
                <tr><th></th><th>{tag(a)}</th><th>{tag(b)}</th><th title={`${tag(b)} moins ${tag(a)}`}>Écart</th></tr>
              </thead>
              <tbody>
                <tr><th>Algorithme</th><td>{a.algorithm}</td><td>{b.algorithm}</td><td></td></tr>
                <tr><th>Dataset</th><td>{a.dataset ?? "—"}</td><td>{b.dataset ?? "—"}</td><td></td></tr>
                <tr><th>Lignes (entr. / test)</th><td>{a.n_train} / {a.n_test}</td><td>{b.n_train} / {b.n_test}</td><td></td></tr>
                <tr><th>Créée le</th><td>{a.created_at.replace("T", " ")}</td><td>{b.created_at.replace("T", " ")}</td><td></td></tr>
                {specs.map((s) => {
                  const va = valueOf(a, s.key), vb = valueOf(b, s.key);
                  if (va == null && vb == null) return null;
                  return (
                    <tr key={s.key} title={s.hint}>
                      <th>{s.label}</th>
                      <td className="num">{fmt(va)}{s.unit && va != null ? s.unit : ""}</td>
                      <td className="num">{fmt(vb)}{s.unit && vb != null ? s.unit : ""}</td>
                      <Delta a={va} b={vb} better={s.better} who={tag(b)} />
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
          <p className="muted">▲ : {tag(b)} fait mieux que {tag(a)} sur cette mesure ; ▼ : moins bien. Le temps est celui de l’entraînement.</p>

          {perClass?.length > 0 && (
            <div className="scroll">
              <table className="cmp">
                <caption>F1 par classe (jeu de test)</caption>
                <thead><tr><th>Classe</th><th>{tag(a)}</th><th>{tag(b)}</th><th>Écart</th></tr></thead>
                <tbody>
                  {perClass.map((p) => {
                    const q = b.metrics.per_class.find((x) => x.label === p.label);
                    return (
                      <tr key={p.label}><th>{p.label}</th><td className="num">{fmt(p.f1)}</td><td className="num">{fmt(q.f1)}</td>
                        <Delta a={p.f1} b={q.f1} better="max" who={tag(b)} /></tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
          )}

          {(roc || pr) && (
            <>
              {roc && roc.labels.length > 1 && (
                <label className="inline">
                  <span>Courbes de la classe </span>
                  <select value={roc.label} onChange={(e) => setCls(e.target.value)}>
                    {roc.labels.map((l) => <option key={l} value={l}>{l}</option>)}
                  </select>
                </label>
              )}
              <div className="perf-charts">
                {roc && (
                  <figure>
                    <Curves curves={roc.curves} xlabel="taux de fausses alertes" ylabel="taux de détection (rappel)"
                      xname="fausses alertes" yname="détection" diagonal aria={`Courbes ROC de ${tag(a)} et ${tag(b)}`} />
                    <figcaption className="muted">ROC, classe « {roc.label} » contre les autres : la courbe la plus haute sépare le mieux.</figcaption>
                    <Legend curves={roc.curves} valueKey="auc" valueLabel="AUC" />
                  </figure>
                )}
                {pr && (
                  <figure>
                    <Curves curves={pr.curves} xlabel="rappel" ylabel="précision" xname="rappel" yname="précision"
                      aria={`Courbes précision rappel de ${tag(a)} et ${tag(b)}`} />
                    <figcaption className="muted">Précision / rappel, classe « {pr.label} ».</figcaption>
                    <Legend curves={pr.curves} valueKey="average_precision" valueLabel="précision moyenne" />
                  </figure>
                )}
              </div>
            </>
          )}

          <div className="two-cols">
            {[a, b].map((c) => (
              <div key={key(c)}>
                <h5>{tag(c)}</h5>
                {c.metrics.confusion_matrix && <ConfusionMatrix card={c} caption={false} />}
                {c.task === "regression" && <Charts card={c} />}
              </div>
            ))}
          </div>
        </>
      )}
    </section>
  );
}
