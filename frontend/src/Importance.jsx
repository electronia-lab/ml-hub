import { fmt } from "./api.js";

const SCORING = { accuracy: "Baisse de l'accuracy", balanced_accuracy: "Baisse de l'accuracy équilibrée", r2: "Baisse du R²" };

// Importance des variables (permutation sur le jeu de test), stockée dans la fiche.
export default function Importance({ data }) {
  if (data === undefined)
    return <p className="muted">Non calculée pour ce modèle, entraîné avant l’ajout de cette fonction : réentraîne-le pour l’obtenir.</p>;
  if (data === null) return <p className="muted">Le calcul a échoué pour ce modèle.</p>;
  const max = Math.max(...data.items.map((i) => i.mean), 0);
  return (
    <figure className="bars importance">
      <ul>
        {data.items.map((i) => (
          <li key={i.name}>
            <span className="who" title={i.name}>{i.name}</span>
            <div className="track">
              {max > 0 && <i className={i === data.items[0] ? "top" : ""} style={{ width: `${(Math.max(0, i.mean) / max) * 100}%` }} />}
            </div>
            <span className="num" title={`± ${fmt(i.std)}`}>{fmt(i.mean)}</span>
          </li>
        ))}
      </ul>
      <p className="muted">
        {SCORING[data.scoring] || `Baisse du score ${data.scoring}`} quand on mélange la colonne ({data.n_repeats} essais sur{" "}
        {data.n_rows} lignes de test). Proche de 0 : le modèle ne s’en sert presque pas. Une colonne suspecte en tête
        (identifiant, information connue après coup) signale souvent une fuite de données.
      </p>
    </figure>
  );
}
