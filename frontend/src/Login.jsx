import { useState } from "react";
import { api, auth } from "./api.js";

// Écran de connexion, affiché quand le serveur demande une authentification (MLHUB_AUTH) :
// nom et mot de passe, ou clé d'API pour un compte sans mot de passe.
export default function Login({ onLogged }) {
  const [mode, setMode] = useState("password");
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const [key, setKey] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  const submit = async (e) => {
    e.preventDefault();
    setBusy(true);
    setError("");
    try {
      if (mode === "password") {
        const r = await api.login(username.trim(), password);
        auth.setToken(r.access_token);
        onLogged(r.user);
      } else {
        auth.setKey(key.trim());
        const st = await api.authStatus();
        if (!st.user) throw new Error("Clé refusée : inconnue, révoquée, ou compte désactivé.");
        onLogged(st.user);
      }
    } catch (err) {
      auth.clear();
      setError(err.message);
    } finally {
      setBusy(false);
    }
  };

  const ready = mode === "password" ? username.trim() && password : key.trim();
  return (
    <div className="login">
      <form className="card" onSubmit={submit}>
        <h2>ML Hub</h2>
        {mode === "password" ? (
          <>
            <label>
              <span>Nom d'utilisateur</span>
              <input autoComplete="username" value={username} onChange={(e) => setUsername(e.target.value)} autoFocus />
            </label>
            <label>
              <span>Mot de passe</span>
              <input type="password" autoComplete="current-password" value={password}
                onChange={(e) => setPassword(e.target.value)} />
            </label>
          </>
        ) : (
          <label>
            <span>Clé d'API</span>
            <input type="password" autoComplete="off" value={key} onChange={(e) => setKey(e.target.value)}
              placeholder="mlh_…" autoFocus />
          </label>
        )}
        {error && <p className="error" role="alert">{error}</p>}
        <div className="inline-form">
          <button className="primary" disabled={busy || !ready}>{busy ? "Vérification…" : "Se connecter"}</button>
          <button type="button" className="link" onClick={() => { setMode(mode === "password" ? "key" : "password"); setError(""); }}>
            {mode === "password" ? "Utiliser une clé d'API" : "Utiliser un mot de passe"}
          </button>
        </div>
        <p className="muted">Pas de compte ? Demande à un administrateur de ML Hub.</p>
      </form>
    </div>
  );
}
