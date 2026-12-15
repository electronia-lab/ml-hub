import { useEffect, useState } from "react";
import { api } from "./api.js";

// Libellés des actions du journal (nom de la route côté serveur → phrase lisible).
const LABELS = {
  login: "Connexion", login_failed: "Connexion refusée", upload_dataset: "Import d'un dataset",
  delete_dataset: "Suppression d'un dataset", train: "Entraînement lancé", model_saved: "Modèle enregistré",
  retrain: "Réentraînement lancé", create_ensemble: "Ensemble lancé", scheduled_retrain: "Réentraînement planifié lancé", drift_alert: "Alerte de dérive", add_comment: "Commentaire ajouté", start_ab_test: "Test A/B lancé", import_external_model: "Modèle externe importé", stop_ab_test: "Test A/B arrêté",
  ab_test_feedback: "Retours de test A/B", delete_comment: "Commentaire supprimé", webhook_failed: "Webhook en échec",
  create_webhook: "Webhook créé", update_webhook: "Webhook modifié", delete_webhook: "Webhook supprimé",
  test_webhook: "Webhook testé",
  acknowledge_drift_alerts: "Alertes de dérive vues",
  create_schedule: "Planification créée", update_schedule: "Planification modifiée",
  delete_schedule: "Planification supprimée", run_schedule: "Planification lancée à la main", compare_cv: "Comparaison lancée", clear_jobs: "Historique des jobs effacé",
  cancel_job: "Job annulé", retry_job: "Job relancé", delete_model_all: "Modèle supprimé (toutes versions)",
  delete_model: "Version supprimée", export_model: "Modèle exporté", import_model: "Modèle importé",
  promote_model: "Version promue", unpromote_model: "Promotion retirée", rename_model: "Modèle renommé",
  predict: "Prédiction", api_predict: "Prédiction (API simple)", predict_csv: "Prédiction sur fichier",
  new_key: "Clé d'API créée", revoke_my_key: "Clé d'API révoquée", change_my_password: "Mot de passe changé",
  create_user: "Compte créé", update_user: "Compte modifié", delete_user: "Compte supprimé",
  new_user_key: "Clé d'API créée pour un compte", revoke_user_key: "Clé d'API d'un compte révoquée",
};
const label = (a) => LABELS[a] || a;

const detailText = (d) => {
  if (!d) return "";
  const parts = [];
  if (d.rows != null) parts.push(`${d.rows} ligne${d.rows > 1 ? "s" : ""}`);
  if (d.file) parts.push(d.file);
  if (d.algorithm) parts.push(d.algorithm);
  if (d.dataset) parts.push(`dataset ${d.dataset}`);
  if (d.level) parts.push(`dérive ${d.level}${d.columns?.length ? ` : ${d.columns.join(", ")}` : ""}`);
  if (d.schedule) parts.push(`planification n° ${d.schedule}`);
  if (d.event) parts.push(d.event);
  if (d.ab) parts.push(`test A/B : ${d.ab === "candidate" ? "candidat" : "contrôle"}`);
  if (d.error) parts.push(d.error);
  return parts.join(" · ");
};

// Journal d'activité (administrateurs) : qui a fait quoi, quand.
export default function Activity() {
  const [filters, setFilters] = useState({ user: "", action: "", refused: false });
  const [data, setData] = useState(null);
  const [error, setError] = useState("");
  const [loadingMore, setLoadingMore] = useState(false);

  const query = (before) => api.audit({ ...filters, before });
  useEffect(() => {
    setError("");
    query().then(setData).catch((e) => setError(e.message));
  }, [filters]);
  const more = async () => {
    setLoadingMore(true);
    try {
      const next = await query(data.items[data.items.length - 1].id);
      setData({ ...next, items: [...data.items, ...next.items] });
    } catch (e) {
      setError(e.message);
    } finally {
      setLoadingMore(false);
    }
  };

  return (
    <section>
      <h2>Activité</h2>
      <p className="muted">
        Qui a fait quoi : entraînements, prédictions, suppressions, comptes et clés, connexions et accès refusés.
        Les simples consultations ne sont pas notées.
      </p>
      <div className="inline-form">
        <label>
          <span>Utilisateur</span>
          <select value={filters.user} onChange={(e) => setFilters({ ...filters, user: e.target.value })}>
            <option value="">tous</option>
            {data?.users.map((u) => <option key={u} value={u}>{u}</option>)}
          </select>
        </label>
        <label>
          <span>Action</span>
          <select value={filters.action} onChange={(e) => setFilters({ ...filters, action: e.target.value })}>
            <option value="">toutes</option>
            {data?.actions.map((a) => <option key={a} value={a}>{label(a)}</option>)}
          </select>
        </label>
        <label className="check">
          <input type="checkbox" checked={filters.refused}
            onChange={(e) => setFilters({ ...filters, refused: e.target.checked })} />
          accès refusés seulement
        </label>
      </div>
      {error && <p className="error" role="alert">{error}</p>}
      {!data ? <p className="muted">Chargement…</p> : data.items.length === 0 ? (
        <p className="muted">Rien dans le journal pour ces filtres.</p>
      ) : (
        <div className="scroll">
          <table className="list">
            <thead><tr><th>Date</th><th>Utilisateur</th><th>Action</th><th>Cible</th><th>Détail</th><th>Résultat</th></tr></thead>
            <tbody>
              {data.items.map((i) => {
                const broken = i.action === "webhook_failed";   // envoi sans réponse ou refusé
                const failed = broken || i.status >= 400;
                return (
                  <tr key={i.id}>
                    <td>{i.at.replace("T", " ")}</td>
                    <td>{i.user || <span className="muted">—</span>}</td>
                    <td>{label(i.action)}</td>
                    <td>{i.target || ""}</td>
                    <td className="muted">{detailText(i.details)}</td>
                    <td className={failed ? "error" : ""} title={i.client ? `depuis ${i.client}` : ""}>
                      {broken ? "✗ échec" : failed ? `✗ refusé (${i.status})` : "✓ fait"}
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      )}
      {data?.more && (
        <button className="ghost" onClick={more} disabled={loadingMore}>
          {loadingMore ? "Chargement…" : "Voir plus ancien"}
        </button>
      )}
    </section>
  );
}
