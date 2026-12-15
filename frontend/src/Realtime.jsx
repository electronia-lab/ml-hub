import { useEffect, useRef, useState } from "react";
import { api, can, fmt } from "./api.js";

// Temps réel (realtime.py) : robots connectés par WebSocket ou MQTT, dernières valeurs de leurs capteurs,
// prédictions faites à la volée et commandes. L'état est relu chaque seconde tant que la page est visible.
const MQTT_STATES = {
  disabled: "MLHUB_MQTT_HOST vide", connecting: "connexion au broker…", connected: "abonné aux topics",
  disconnected: "déconnecté", error: "erreur",
};

function Spark({ values }) {
  const pts = (values || []).filter((v) => Number.isFinite(v));
  if (pts.length < 2) return null;
  const w = 120, h = 24;
  const min = Math.min(...pts), max = Math.max(...pts), span = max - min || 1;
  const d = pts.map((v, i) => `${(i / (pts.length - 1)) * w},${h - 2 - ((v - min) / span) * (h - 4)}`).join(" ");
  return (
    <svg width={w} height={h} viewBox={`0 0 ${w} ${h}`} aria-hidden="true" className="spark">
      <polyline points={d} fill="none" stroke="var(--accent)" strokeWidth="1.5" />
    </svg>
  );
}

const show = (v) => (v == null ? "—" : typeof v === "number" ? fmt(v) : String(v));

function Command({ device }) {
  const [name, setName] = useState("");
  const [data, setData] = useState("");
  const [msg, setMsg] = useState("");
  const [err, setErr] = useState("");
  const send = async (e) => {
    e.preventDefault();
    setMsg(""); setErr("");
    let body = null;
    if (data.trim()) {
      try { body = JSON.parse(data); } catch { setErr("Données : JSON invalide."); return; }
    }
    try {
      const r = await api.realtimeCommand(device, name.trim(), body);
      const via = [r.websocket ? "WebSocket" : null, r.mqtt ? "MQTT" : null].filter(Boolean).join(" et ");
      setMsg(`Commande « ${name.trim()} » envoyée par ${via}.`);
    } catch (e2) { setErr(e2.message); }
  };
  return (
    <form className="rt-command" onSubmit={send}>
      <input aria-label="Nom de la commande" placeholder="commande (ex. stop)" value={name}
        onChange={(e) => setName(e.target.value)} required maxLength={100} />
      <input aria-label="Données JSON de la commande" placeholder='données JSON (ex. {"vitesse": 0.3})' value={data}
        onChange={(e) => setData(e.target.value)} className="rt-json" />
      <button className="ghost small" disabled={!name.trim()}>Envoyer</button>
      {msg && <span className="ok">{msg}</span>}
      {err && <span className="error" role="alert">{err}</span>}
    </form>
  );
}

function Device({ d, user }) {
  const [info, setInfo] = useState("");
  const [err, setErr] = useState("");
  const train = can(user, "train");
  const toDataset = async (stream) => {
    setInfo(""); setErr("");
    try {
      const r = await api.realtimeDataset({ device: d.device, stream });
      setInfo(`Dataset « ${r.id} » créé (${r.n_rows} lignes) : disponible dans « Entraîner ».`);
    } catch (e) { setErr(e.message); }
  };
  const lp = d.last_prediction;
  return (
    <div className="card rt-device">
      <header>
        <h3>
          {d.device}{" "}
          <span className={d.online ? "badge" : "badge warn-inline"}>{d.online ? "en ligne" : "hors ligne"}</span>
        </h3>
        <span className="muted">
          {d.sources.join(" + ") || "—"}
          {d.websocket_connections ? ` · ${d.websocket_connections} connexion(s) WebSocket` : ""}
          {" · "}{fmt(d.rate_hz)} msg/s · dernier message {d.age_s == null ? "jamais" : `il y a ${fmt(d.age_s)} s`}
        </span>
      </header>
      <p className="muted">
        {d.received} mesure(s) reçue(s) · {d.predictions} prédiction(s) · {d.errors} erreur(s)
        {lp && <> · dernière prédiction : <strong>{show(lp.prediction)}</strong> ({lp.model} v{lp.version}, {fmt(lp.latency_ms)} ms)</>}
      </p>
      {d.last_error && <p className="warn">Dernière erreur ({d.last_error.at.replace("T", " ")}) : {d.last_error.detail}</p>}
      {d.streams.map((s) => (
        <div key={s.name} className="scroll">
          <table className="list">
            <caption>
              Flux <code>{s.name}</code> · {s.count} mesure(s) · {s.at.replace("T", " ")}
              {train && <button className="link small-link" onClick={() => toDataset(s.name)}>Créer un dataset</button>}
            </caption>
            <thead><tr><th>Valeur</th><th>Dernière</th><th>Évolution</th></tr></thead>
            <tbody>
              {Object.entries(s.values).map(([k, v]) => (
                <tr key={k}><td><code>{k}</code></td><td>{show(v)}</td><td><Spark values={s.history[k]} /></td></tr>
              ))}
            </tbody>
          </table>
        </div>
      ))}
      {info && <p className="ok">{info}</p>}
      {err && <p className="error" role="alert">{err}</p>}
      {train && <Command device={d.device} />}
    </div>
  );
}

export default function Realtime({ user }) {
  const [st, setSt] = useState(null);
  const [error, setError] = useState("");
  const timer = useRef(null);

  useEffect(() => {
    let stop = false;
    const tick = async () => {
      if (!document.hidden) {
        try { const s = await api.realtimeStatus(); if (!stop) { setSt(s); setError(""); } }
        catch (e) { if (!stop) setError(e.message); }
      }
      if (!stop) timer.current = setTimeout(tick, 1000);
    };
    tick();
    return () => { stop = true; clearTimeout(timer.current); };
  }, []);

  if (!st) return <section><h2>Temps réel</h2>{error ? <p className="error" role="alert">{error}</p> : <p className="muted">Chargement…</p>}</section>;
  const online = st.devices.filter((d) => d.online).length;
  const mqtt = st.mqtt;
  return (
    <section>
      <h2>Temps réel</h2>
      <p className="muted">
        Robots qui envoient leurs capteurs par WebSocket (<code>/api/v1/realtime/ws?device=nom</code>) ou par MQTT
        (topics <code>{mqtt.prefix}/&lt;robot&gt;/sensors/&lt;flux&gt;</code>), et prédictions demandées à la volée.
        Protocole et exemples pour le robot : <code>docs/realtime.md</code>.
      </p>
      {error && <p className="error" role="alert">Mise à jour impossible : {error}</p>}
      <div className="tiles">
        <div className="tile"><span className="muted">Robots en ligne</span><strong>{online} / {st.devices.length}</strong></div>
        <div className={mqtt.state === "error" || mqtt.state === "disconnected" ? "tile warn-inline" : "tile"}>
          <span className="muted">Pont MQTT</span>
          <strong>{mqtt.state === "connected" ? "connecté" : mqtt.enabled ? mqtt.state : "éteint"}</strong>
          <span className="muted">
            {mqtt.host ? `${mqtt.host}:${mqtt.port} · ` : ""}{MQTT_STATES[mqtt.state] || mqtt.state}
            {mqtt.error ? ` · ${mqtt.error}` : ""}
          </span>
        </div>
        <div className="tile"><span className="muted">Mesures reçues</span><strong>{st.received}</strong>
          <span className="muted">{st.predictions} prédiction(s), {st.errors} erreur(s)</span></div>
        <div className={st.storage.dropped || st.storage.lost ? "tile warn-inline" : "tile"}>
          <span className="muted">Enregistrées en base</span>
          <strong>{st.storage.enabled ? st.storage.stored : "désactivé"}</strong>
          <span className="muted">
            {st.storage.enabled ? `${st.storage.queued} en attente · gardées ${st.storage.keep_days || "∞"} j` : "MLHUB_REALTIME_STORE=0"}
            {st.storage.dropped || st.storage.lost ? ` · ${st.storage.dropped + st.storage.lost} perdue(s)` : ""}
          </span>
        </div>
      </div>
      {st.devices.length === 0
        ? <p className="muted">Aucun robot n’a encore envoyé de données depuis le démarrage du serveur.</p>
        : st.devices.map((d) => <Device key={d.device} d={d} user={user} />)}
    </section>
  );
}
