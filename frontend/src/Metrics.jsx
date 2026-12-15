import { fmt, METRIC_LABELS } from "./api.js";
import Charts from "./Charts.jsx";
import { confusionToPng } from "./exportPng.js";

// Barre horizontale dans une cellule (valeur entre 0 et 1), le nombre reste écrit à côté.
const Bar = ({ v }) => (
  <span className="cell-bar"><span style={{ width: `${Math.max(0, Math.min(1, v)) * 100}%` }} /></span>
);

export default function Metrics({ card }) {
  const { confusion_matrix: cm, majority_baseline: base, per_class: perClass, ...scalars } = card.metrics;
  return (
    <div>
      <dl className="metrics">
        {Object.entries(scalars).map(([k, v]) => (
          <div key={k}><dt>{METRIC_LABELS[k] || k}</dt><dd>{fmt(v)}</dd></div>
        ))}
      </dl>
      {base != null && (
        <p className="muted">
          Repère : répondre toujours la classe la plus fréquente donnerait {fmt(base)} d’accuracy.
          Un modèle utile doit faire nettement mieux.
        </p>
      )}
      {perClass && (
        <div className="scroll">
          <table>
            <caption>Résultats par classe (jeu de test)</caption>
            <thead><tr><th>Classe</th><th>Précision</th><th>Rappel</th><th>F1</th><th>Exemples</th></tr></thead>
            <tbody>
              {perClass.map((p) => (
                <tr key={p.label}>
                  <td>{p.label}</td>
                  <td><Bar v={p.precision} />{fmt(p.precision)}</td>
                  <td><Bar v={p.recall} />{fmt(p.recall)}</td>
                  <td><Bar v={p.f1} />{fmt(p.f1)}</td>
                  <td>{p.support}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      {cm && <ConfusionMatrix card={card} />}
      <Charts card={card} />
    </div>
  );
}

// Matrice de confusion en couleurs (part de chaque vraie classe), avec export PNG. Aussi utilisée par la
// comparaison de deux versions (SideBySide.jsx).
export function ConfusionMatrix({ card, caption = true }) {
  const cm = card.metrics.confusion_matrix;
  const rowTotals = cm.values.map((r) => r.reduce((a, b) => a + b, 0));
  return (
    <div className="scroll">
      <table className="cm">
        <caption>
          Matrice de confusion (réel en ligne, prédit en colonne).
          {caption && " Couleur : part de la vraie classe ; la diagonale foncée est ce qui est bien classé."}
        </caption>
        <thead>
          <tr><th></th>{cm.labels.map((l) => <th key={l}>{l}</th>)}</tr>
        </thead>
        <tbody>
          {cm.values.map((row, i) => (
            <tr key={i}>
              <th>{cm.labels[i]}</th>
              {row.map((v, j) => {
                const share = rowTotals[i] ? v / rowTotals[i] : 0;
                return (
                  <td key={j} className={`heat${share > 0.55 ? " strong" : ""}${i === j ? " diag" : ""}`}
                    style={{ "--share": `${Math.round(share * 100)}%` }}
                    title={`Réel « ${cm.labels[i]} », prédit « ${cm.labels[j]} » : ${v} ligne${v > 1 ? "s" : ""} (${Math.round(share * 100)} % des « ${cm.labels[i]} »)`}>
                    {v}<small>{Math.round(share * 100)} %</small>
                  </td>
                );
              })}
            </tr>
          ))}
        </tbody>
      </table>
      <p className="png-export">
        <button type="button" className="ghost small" title="Télécharger la matrice de confusion en image PNG"
          onClick={() => confusionToPng(cm, `${card.name} v${card.version}`)}>
          Télécharger (PNG)
        </button>
      </p>
    </div>
  );
}
