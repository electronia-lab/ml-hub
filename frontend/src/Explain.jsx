import { fmt } from "./api.js";

const SHOWN = 8;
const pct = (v) => `${(v * 100).toLocaleString("fr-FR", { maximumFractionDigits: 0 })} %`;

// Ce que chaque colonne a apporté à la prédiction, par rapport à un cas type.
export default function Explain({ data }) {
  if (!data) return null;
  const proba = data.output.kind === "probability";
  const amount = (c) => {
    const sign = c > 0 ? "+" : c < 0 ? "−" : "";
    return proba
      ? `${sign}${Math.abs(c * 100).toLocaleString("fr-FR", { maximumFractionDigits: 1 })} pts`
      : `${sign}${fmt(Math.abs(c))}`;
  };
  const shown = data.contributions.slice(0, SHOWN);
  const rest = data.contributions.slice(SHOWN).reduce((s, c) => s + c.contribution, 0);
  const max = Math.max(...data.contributions.map((c) => Math.abs(c.contribution)), 1e-12);
  const show = (v) => (v === null || v === undefined || v === "" ? "vide" : fmt(v));
  return (
    <section className="explain">
      <h4>Pourquoi cette réponse ?</h4>
      <p>
        {proba
          ? <>Un cas type a <strong>{pct(data.baseline.value)}</strong> de « {data.output.class} » ; cette ligne en a <strong>{pct(data.value)}</strong>.</>
          : <>Un cas type donne <strong>{fmt(data.baseline.value)}</strong> ; cette ligne donne <strong>{fmt(data.value)}</strong>.</>}
        {" "}Voici ce que chaque colonne a changé{proba ? " (en points de pourcentage)" : ""} :
      </p>
      <ul className="contrib">
        {shown.map((c) => (
          <li key={c.name}>
            <span className="name">
              {c.name} <small className="muted">{show(c.value)}{String(c.value ?? "") !== String(c.baseline ?? "") && ` (type : ${show(c.baseline)})`}</small>
            </span>
            <span className="track" aria-hidden="true">
              <i className={c.contribution >= 0 ? "up" : "down"}
                style={{ width: `${(Math.abs(c.contribution) / max) * 50}%` }} />
            </span>
            <span className="amount">{amount(c.contribution)}</span>
          </li>
        ))}
      </ul>
      {data.contributions.length > SHOWN && (
        <p className="muted">Autres colonnes ensemble : {amount(rest)}.</p>
      )}
      <p className="muted">
        Le cas type prend la médiane de chaque nombre, la valeur la plus fréquente de chaque catégorie et le milieu
        de la période pour une date ; un texte libre y est vide. Cette explication montre comment le modèle raisonne, pas une cause réelle.
      </p>
    </section>
  );
}
