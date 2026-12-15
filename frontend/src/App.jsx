import { useEffect, useState } from "react";
import Hub from "./Hub.jsx";
import Dashboard from "./Dashboard.jsx";
import Train from "./Train.jsx";
import Predict from "./Predict.jsx";
import Compare from "./Compare.jsx";
import Login from "./Login.jsx";
import Account from "./Account.jsx";
import Users from "./Users.jsx";
import Activity from "./Activity.jsx";
import Webhooks from "./Webhooks.jsx";
import Realtime from "./Realtime.jsx";
import { api, auth, can, UNAUTHORIZED } from "./api.js";
import { applyTheme, initialTheme } from "./theme.js";

// perm : droit nécessaire quand l'authentification est activée (voir can dans api.js)
const PAGES = [
  { id: "dashboard", label: "Tableau de bord", perm: "predict", group: "Pilotage" },
  { id: "hub", label: "Modèles", perm: "predict", group: "Modèles" },
  { id: "compare", label: "Comparer", perm: "train", group: "Modèles" },
  { id: "train", label: "Entraîner", perm: "train", group: "Modèles" },
  { id: "predict", label: "Prédire", perm: "predict", group: "Modèles" },
  { id: "realtime", label: "Temps réel", perm: "predict", group: "Robotique" },
  { id: "users", label: "Utilisateurs", perm: "admin", group: "Administration" },
  { id: "activity", label: "Activité", perm: "admin", group: "Administration" },
  { id: "webhooks", label: "Webhooks", perm: "admin", group: "Administration" },
];
const GROUPS = ["Pilotage", "Modèles", "Robotique", "Administration"];

export default function App() {
  const [page, setPage] = useState("hub");
  const [selected, setSelected] = useState(null); // "nom/version"
  const [refresh, setRefresh] = useState(0);
  // Authentification (MLHUB_AUTH) : null tant que l'état n'est pas connu.
  const [session, setSession] = useState(null);   // {enabled, user}
  const [bootError, setBootError] = useState("");
  const [theme, setTheme] = useState(initialTheme);
  // Partie robotique (MLHUB_ROBOTICS=1 sur le serveur) : page « Temps réel » affichée seulement si elle répond.
  const [robotics, setRobotics] = useState(false);
  const toggleTheme = () => {
    const next = theme === "dark" ? "light" : "dark";
    applyTheme(next, true);
    setTheme(next);
  };

  const check = () => api.authStatus().then(setSession).catch((e) => setBootError(e.message));
  useEffect(() => {
    check();
    const lost = () => setSession((s) => (s && s.enabled ? { ...s, user: null } : s));
    window.addEventListener(UNAUTHORIZED, lost);
    return () => window.removeEventListener(UNAUTHORIZED, lost);
  }, []);

  const go = (p, model) => {
    if (model) setSelected(model);
    setPage(p);
  };
  const logout = () => {
    auth.clear();
    setSession({ enabled: true, user: null });
    setPage("hub");
  };

  useEffect(() => {
    if (!session || (session.enabled && !session.user)) return;
    api.realtimeStatus().then(() => setRobotics(true)).catch(() => setRobotics(false));
  }, [session]);

  if (!session) {
    return bootError
      ? <div className="login"><div className="card"><p className="error" role="alert">{bootError}</p>
          <button className="ghost" onClick={() => { setBootError(""); check(); }}>Réessayer</button></div></div>
      : <p className="muted login">Chargement…</p>;
  }
  if (session.enabled && !session.user) {
    return <Login onLogged={(user) => setSession({ enabled: true, user })} />;
  }
  const user = session.user;
  const pages = PAGES.filter((p) => can(user, p.perm) && (p.id !== "users" || user)
    && (p.group !== "Robotique" || robotics));
  const current = page === "account" || pages.some((p) => p.id === page) ? page : "hub";

  return (
    <div className="shell">
      <header className="topbar">
        <span className="brand">ML Hub</span>
        <button className="top-btn theme-btn" onClick={toggleTheme}
          title={theme === "dark" ? "Passer en mode clair" : "Passer en mode sombre"}>
          {theme === "dark" ? "Mode clair" : "Mode sombre"}
        </button>
        {user && (
          <div className="who">
            <button className={current === "account" ? "top-btn on" : "top-btn"} onClick={() => go("account")}
              title="Mon compte : mot de passe et clés d'API">
              {user.username}
            </button>
            <button className="top-btn" onClick={logout}>Se déconnecter</button>
          </div>
        )}
      </header>
      <nav className="side" aria-label="Navigation principale">
        {GROUPS.map((g) => {
          const items = pages.filter((p) => p.group === g);
          if (!items.length) return null;
          return (
            <div key={g} className="nav-group">
              <span className="nav-title">{g}</span>
              {items.map((p) => (
                <button key={p.id} className={current === p.id ? "nav on" : "nav"} onClick={() => go(p.id)}
                  aria-current={current === p.id ? "page" : undefined}>
                  {p.label}
                </button>
              ))}
            </div>
          );
        })}
      </nav>
      <main className="main">
        {current === "dashboard" && <Dashboard refresh={refresh} onOpen={(m) => go("hub", m)} />}
        {current === "hub" && <Hub user={user} refresh={refresh} initial={selected} onPredict={(m) => go("predict", m)} onChanged={() => setRefresh((n) => n + 1)} />}
        {current === "train" && (
          <Train onTrained={(m) => { setRefresh((n) => n + 1); go("hub", m); }} />
        )}
        {current === "compare" && <Compare refresh={refresh} />}
        {current === "predict" && <Predict refresh={refresh} initial={selected} />}
        {current === "realtime" && <Realtime user={user} />}
        {current === "users" && user && <Users me={user} />}
        {current === "activity" && <Activity />}
        {current === "webhooks" && <Webhooks />}
        {current === "account" && user && <Account user={user} />}
      </main>
    </div>
  );
}
