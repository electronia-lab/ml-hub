import { useEffect, useState } from "react";
import { api, ROLE_LABELS } from "./api.js";

const ROLES = ["admin", "data_analyst", "lecteur"];
const ROLE_HELP = {
  admin: "tout, dont les comptes et l'import de modèles",
  data_analyst: "datasets, entraînement, comparaison, gestion des modèles, prédiction",
  lecteur: "consulter les modèles et prédire",
};

// Administration des comptes (rôle admin) : création, rôle, activation, mot de passe, clés d'API.
export default function Users({ me }) {
  const [users, setUsers] = useState(null);
  const [error, setError] = useState("");
  const [form, setForm] = useState({ username: "", role: "lecteur", password: "" });
  const [openKeys, setOpenKeys] = useState(null);   // id du compte dont on affiche les clés
  const [keys, setKeys] = useState([]);
  const [fresh, setFresh] = useState(null);         // clé tout juste créée, affichée une seule fois

  const load = () => api.users().then(setUsers).catch((e) => setError(e.message));
  useEffect(() => { load(); }, []);
  const act = async (fn) => {
    setError("");
    try {
      await fn();
      load();
    } catch (e) {
      setError(e.message);
    }
  };
  const showKeys = (u) => {
    setFresh(null);
    if (openKeys === u.id) return setOpenKeys(null);
    setOpenKeys(u.id);
    api.userKeys(u.id).then(setKeys).catch((e) => setError(e.message));
  };
  const refreshKeys = (id) => api.userKeys(id).then(setKeys);

  const create = (e) => {
    e.preventDefault();
    act(async () => {
      await api.createUser({ username: form.username.trim(), role: form.role, password: form.password || null });
      setForm({ username: "", role: form.role, password: "" });
    });
  };
  const resetPassword = (u) => {
    const pw = window.prompt(`Nouveau mot de passe pour « ${u.username} » (8 caractères au moins) :`);
    if (pw) act(() => api.updateUser(u.id, { password: pw }));
  };
  const remove = (u) => {
    if (window.confirm(`Supprimer le compte « ${u.username} » et ses clés d'API ? Les modèles ne sont pas touchés.`))
      act(async () => { await api.deleteUser(u.id); if (openKeys === u.id) setOpenKeys(null); });
  };

  return (
    <section>
      <h2>Utilisateurs</h2>
      <p className="muted">
        Rôles : {ROLES.map((r) => <span key={r}><strong>{ROLE_LABELS[r]}</strong> ({ROLE_HELP[r]}). </span>)}
      </p>
      {error && <p className="error" role="alert">{error}</p>}
      {fresh && (
        <div className="card">
          <p><strong>Clé « {fresh.name} »</strong> : copie-la maintenant et transmets-la, elle ne sera plus affichée.</p>
          <pre>{fresh.key}</pre>
          <button className="ghost" onClick={() => setFresh(null)}>J'ai copié la clé</button>
        </div>
      )}
      {!users ? <p className="muted">Chargement…</p> : (
        <div className="table-wrap">
          <table className="list">
            <thead><tr><th>Nom</th><th>Rôle</th><th>État</th><th>Mot de passe</th><th>Clés</th><th></th></tr></thead>
            <tbody>
              {users.map((u) => (
                <tr key={u.id}>
                  <td>{u.username}{u.id === me.id && <span className="badge"> (toi)</span>}</td>
                  <td>
                    <select value={u.role} aria-label={`Rôle de ${u.username}`}
                      onChange={(e) => act(() => api.updateUser(u.id, { role: e.target.value }))}>
                      {ROLES.map((r) => <option key={r} value={r}>{ROLE_LABELS[r]}</option>)}
                    </select>
                  </td>
                  <td>
                    <label className="check">
                      <input type="checkbox" checked={u.active}
                        onChange={(e) => act(() => api.updateUser(u.id, { active: e.target.checked }))} />
                      {u.active ? "actif" : "désactivé"}
                    </label>
                  </td>
                  <td>{u.has_password ? "oui" : <span className="muted">non (clés seulement)</span>}</td>
                  <td><button className="link" onClick={() => showKeys(u)}>{u.keys} active{u.keys > 1 ? "s" : ""}</button></td>
                  <td className="actions">
                    <button className="ghost" onClick={() => resetPassword(u)}>Mot de passe…</button>
                    {u.id !== me.id && <button className="ghost danger" onClick={() => remove(u)}>Supprimer</button>}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}

      {openKeys != null && users && (
        <div className="card">
          <h3>Clés d'API de {users.find((u) => u.id === openKeys)?.username}</h3>
          {keys.length === 0 && <p className="muted">Aucune clé.</p>}
          {keys.length > 0 && (
            <table className="list">
              <thead><tr><th>Nom</th><th>Début</th><th>Créée</th><th>Dernière utilisation</th><th>Dernière minute</th><th></th></tr></thead>
              <tbody>
                {keys.map((k) => (
                  <tr key={k.id}>
                    <td>{k.name}</td>
                    <td><code>{k.prefix}…</code></td>
                    <td>{k.created_at.replace("T", " ")}</td>
                    <td>{k.last_used_at ? k.last_used_at.replace("T", " ") : "—"}</td>
                    <td title="Requêtes de la dernière minute / limite par minute">{k.revoked ? "—" : `${k.last_minute} / ${k.rate_limit || "sans limite"}`}</td>
                    <td>{k.revoked ? <span className="muted">révoquée</span> : (
                      <button className="ghost danger" onClick={() => act(async () => {
                        await api.revokeUserKey(openKeys, k.id);
                        await refreshKeys(openKeys);
                      })}>Révoquer</button>)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
          <button className="ghost" onClick={() => act(async () => {
            setFresh(await api.newUserKey(openKeys, ""));
            await refreshKeys(openKeys);
          })}>Générer une clé pour ce compte</button>
        </div>
      )}

      <form className="card" onSubmit={create}>
        <h3>Nouveau compte</h3>
        <div className="inline-form">
          <label>
            <span>Nom d'utilisateur</span>
            <input value={form.username} onChange={(e) => setForm({ ...form, username: e.target.value })} />
          </label>
          <label>
            <span>Rôle</span>
            <select value={form.role} onChange={(e) => setForm({ ...form, role: e.target.value })}>
              {ROLES.map((r) => <option key={r} value={r}>{ROLE_LABELS[r]}</option>)}
            </select>
          </label>
          <label>
            <span>Mot de passe (facultatif, 8 caractères au moins)</span>
            <input type="password" autoComplete="new-password" value={form.password}
              onChange={(e) => setForm({ ...form, password: e.target.value })} />
          </label>
          <button className="primary" disabled={!form.username.trim()}>Créer</button>
        </div>
        <p className="muted">Sans mot de passe, le compte ne peut se servir que de clés d'API (pour un programme).</p>
      </form>
    </section>
  );
}
