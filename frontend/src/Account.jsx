import { useEffect, useState } from "react";
import { api, auth, ROLE_LABELS } from "./api.js";

// Compte connecté : mot de passe et clés d'API personnelles (pour appeler l'API depuis un programme).
export default function Account({ user }) {
  const [keys, setKeys] = useState(null);
  const [name, setName] = useState("");
  const [fresh, setFresh] = useState(null);   // clé tout juste créée, affichée une seule fois
  const [error, setError] = useState("");

  const [pw, setPw] = useState({ current: "", next: "", again: "" });
  const [pwMsg, setPwMsg] = useState("");

  const load = () => api.myKeys().then(setKeys).catch((e) => setError(e.message));
  useEffect(() => { load(); }, []);

  const create = async (e) => {
    e.preventDefault();
    setError("");
    try {
      setFresh(await api.newKey(name.trim()));
      setName("");
      load();
    } catch (err) {
      setError(err.message);
    }
  };
  const changePassword = async (e) => {
    e.preventDefault();
    setPwMsg("");
    setError("");
    if (pw.next !== pw.again) return setError("Les deux saisies du nouveau mot de passe diffèrent.");
    try {
      await api.changePassword(pw.current, pw.next);
      setPw({ current: "", next: "", again: "" });
      // les jetons donnés avant ne valent plus : nouvelle connexion avec le nouveau mot de passe
      if (auth.token()) auth.setToken((await api.login(user.username, pw.next)).access_token);
      setPwMsg("Mot de passe changé.");
    } catch (err) {
      setError(err.message);
    }
  };
  const revoke = async (k) => {
    if (!window.confirm(`Révoquer la clé « ${k.name} » (${k.prefix}…) ? Les programmes qui l'utilisent n'auront plus accès.`)) return;
    try {
      await api.revokeKey(k.id);
      load();
    } catch (err) {
      setError(err.message);
    }
  };

  return (
    <section>
      <h2>Mon compte</h2>
      <p className="muted">{user.username} · rôle {ROLE_LABELS[user.role] || user.role}</p>
      {error && <p className="error" role="alert">{error}</p>}

      <form onSubmit={changePassword} className="card">
        <h3>Mot de passe</h3>
        <div className="inline-form">
          {user.has_password && (
            <label>
              <span>Mot de passe actuel</span>
              <input type="password" autoComplete="current-password" value={pw.current}
                onChange={(e) => setPw({ ...pw, current: e.target.value })} />
            </label>
          )}
          <label>
            <span>Nouveau (8 caractères au moins)</span>
            <input type="password" autoComplete="new-password" value={pw.next}
              onChange={(e) => setPw({ ...pw, next: e.target.value })} />
          </label>
          <label>
            <span>Nouveau, encore</span>
            <input type="password" autoComplete="new-password" value={pw.again}
              onChange={(e) => setPw({ ...pw, again: e.target.value })} />
          </label>
          <button className="primary" disabled={!pw.next}>Changer</button>
        </div>
        {pwMsg && <p className="muted" role="status">{pwMsg}</p>}
      </form>

      <h3>Clés d'API</h3>
      <p className="muted">À mettre dans l'en-tête <code>X-API-Key</code> d'un programme qui appelle l'API.</p>
      {fresh && (
        <div className="card">
          <p><strong>Nouvelle clé « {fresh.name} »</strong> : copie-la maintenant, elle ne sera plus affichée.</p>
          <pre>{fresh.key}</pre>
          <button className="ghost" onClick={() => setFresh(null)}>J'ai copié la clé</button>
        </div>
      )}
      {keys && (
        <table className="list">
          <thead><tr><th>Nom</th><th>Début</th><th>Créée</th><th>Dernière utilisation</th><th>Dernière minute</th><th></th></tr></thead>
          <tbody>
            {keys.map((k) => (
              <tr key={k.id}>
                <td>{k.name}</td>
                <td><code>{k.prefix}…</code></td>
                <td>{k.created_at.replace("T", " ")}</td>
                <td>{k.last_used_at ? k.last_used_at.replace("T", " ") : "—"}</td>
                <td title="Requêtes faites avec cette clé dans la dernière minute, et limite par minute">
                  {k.revoked ? "—" : `${k.last_minute} / ${k.rate_limit || "sans limite"}`}</td>
                <td>{k.revoked ? <span className="muted">révoquée</span>
                  : <button className="ghost danger" onClick={() => revoke(k)}>Révoquer</button>}</td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
      <form onSubmit={create} className="inline-form">
        <label>
          <span>Nom (facultatif)</span>
          <input value={name} onChange={(e) => setName(e.target.value)} placeholder="par exemple : script de suivi" />
        </label>
        <button className="primary">Générer une clé</button>
      </form>
    </section>
  );
}
