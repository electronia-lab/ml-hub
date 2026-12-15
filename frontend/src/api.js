const BASE = "/api/v1";   // version 1 de l'API (documentation : /api/v1/docs)

// Connexion (MLHUB_AUTH activé côté serveur) : jeton obtenu avec nom et mot de passe, ou clé d'API.
// Gardés dans ce navigateur et joints à chaque appel ; « Se déconnecter » les efface.
const TOKEN_STORE = "mlhub.token";
const KEY_STORE = "mlhub.apiKey";
const store = (name, v) => (v ? localStorage.setItem(name, v) : localStorage.removeItem(name));
export const auth = {
  token: () => localStorage.getItem(TOKEN_STORE) || "",
  key: () => localStorage.getItem(KEY_STORE) || "",
  setToken: (t) => { store(TOKEN_STORE, t); if (t) store(KEY_STORE, ""); },
  setKey: (k) => { store(KEY_STORE, k); if (k) store(TOKEN_STORE, ""); },
  clear: () => { store(TOKEN_STORE, ""); store(KEY_STORE, ""); },
  secured() { return !!(this.token() || this.key()); },
  headers() {
    const t = this.token(), k = this.key();
    return t ? { Authorization: `Bearer ${t}` } : k ? { "X-API-Key": k } : {};
  },
};

// Droits de chaque rôle, comme côté serveur (auth.PERMISSIONS) : sert à masquer ce qui serait refusé.
const PERMISSIONS = { admin: ["predict", "train", "admin"], data_analyst: ["predict", "train"], lecteur: ["predict"] };
export const ROLE_LABELS = { admin: "administrateur", data_analyst: "data analyst", lecteur: "lecteur" };
// user null : authentification éteinte, tout est permis.
export const can = (user, perm) => !user || (PERMISSIONS[user.role] || []).includes(perm);

// Un 401 (clé absente, révoquée…) prévient l'application, qui affiche l'écran de connexion.
export const UNAUTHORIZED = "mlhub:unauthorized";

async function send(path, opts = {}) {
  return fetch(BASE + path, { ...opts, headers: { ...(opts.headers || {}), ...auth.headers() } });
}

async function req(path, opts) {
  let r;
  try {
    r = await send(path, opts);
  } catch {
    const e = new Error("Serveur injoignable : vérifie que le backend tourne (port 8000).");
    e.unreachable = true;
    throw e;
  }
  if (!r.ok) {
    let detail = r.statusText, isJson = false;
    try {
      const d = (await r.json()).detail;
      detail = typeof d === "string" ? d : JSON.stringify(d);
      isJson = true;
    } catch {}
    const e = new Error(detail);
    if (r.status === 401) {
      e.unauthorized = true;
      window.dispatchEvent(new Event(UNAUTHORIZED));
    }
    // Réponse 5xx sans message de l'API : en général le proxy Vite qui n'atteint pas le backend (redémarrage).
    if (r.status >= 500 && !isJson) {
      e.message = "Serveur injoignable : vérifie que le backend tourne (port 8000).";
      e.unreachable = true;
    }
    throw e;
  }
  return r.status === 204 ? null : r.json();
}

async function blobOf(path) {
  let r;
  try {
    r = await send(path);
  } catch {
    throw new Error("Serveur injoignable : vérifie que le backend tourne (port 8000).");
  }
  if (r.status === 401) window.dispatchEvent(new Event(UNAUTHORIZED));
  if (!r.ok) {
    let detail = r.statusText;
    try { detail = (await r.json()).detail; } catch {}
    throw new Error(detail);
  }
  return r.blob();
}

const json = (body) => ({
  method: "POST",
  headers: { "Content-Type": "application/json" },
  body: JSON.stringify(body),
});

const sheetQs = (sheet) => (sheet ? `?sheet=${encodeURIComponent(sheet)}` : "");

const upload = (file) => {
  const f = new FormData();
  f.append("file", file);
  return { method: "POST", body: f };
};

export const api = {
  algorithms: (task) => req(`/algorithms?task=${task}`),
  datasets: () => req("/datasets"),
  dataset: (id, target) =>
    req(`/datasets/${id}` + (target ? `?target=${encodeURIComponent(target)}` : "")),
  deleteDataset: (id) => req(`/datasets/${id}`, { method: "DELETE" }),
  mergeDatasets: (body) => req("/datasets/merge", json(body)),
  leakCheck: (id, body) => req(`/datasets/${id}/leak-check`, json(body)),
  uploadDataset: (file, sheet) => req("/datasets" + sheetQs(sheet), upload(file)),
  excelSheets: (file) => req("/datasets/excel-sheets", upload(file)),
  train: (body) => req("/train", json(body)),
  job: (id) => req(`/jobs/${id}`),
  jobs: () => req("/jobs"),
  compareCv: (body) => req("/compare/cv", json(body)),
  models: () => req("/models"),
  deleteModel: (name, version) => req(`/models/${name}/${version}`, { method: "DELETE" }),
  deleteModelAll: (name) => req(`/models/${name}`, { method: "DELETE" }),
  retrain: (name, version, datasetId) =>
    req(`/models/${name}/${version}/retrain`, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ dataset_id: datasetId }) }),
  webhooks: () => req("/webhooks"),
  createWebhook: (body) => req("/webhooks", json(body)),
  updateWebhook: (id, body) => req(`/webhooks/${id}`, { ...json(body), method: "PATCH" }),
  deleteWebhook: (id) => req(`/webhooks/${id}`, { method: "DELETE" }),
  testWebhook: (id) => req(`/webhooks/${id}/test`, { method: "POST" }),
  driftAlerts: (name) => req(`/models/${name}/drift-alerts`),
  allDriftAlerts: () => req("/drift-alerts"),
  ackDriftAlerts: (name) => req(`/models/${name}/drift-alerts/ack`, { method: "POST" }),
  abTests: (name) => req(`/models/${name}/ab-tests`),
  startAbTest: (name, candidate_version, share) => req(`/models/${name}/ab-tests`, json({ candidate_version, share })),
  stopAbTest: (id, promote) => req(`/ab-tests/${id}/stop`, json({ promote })),
  comments: (name) => req(`/models/${name}/comments`),
  addComment: (name, version, text) => req(`/models/${name}/${version}/comments`, json({ text })),
  deleteComment: (id) => req(`/comments/${id}`, { method: "DELETE" }),
  allSchedules: () => req("/schedules"),
  schedules: (name) => req(`/models/${name}/schedules`),
  createSchedule: (name, body) => req(`/models/${name}/schedules`, json(body)),
  updateSchedule: (id, body) => req(`/schedules/${id}`, { ...json(body), method: "PATCH" }),
  deleteSchedule: (id) => req(`/schedules/${id}`, { method: "DELETE" }),
  runSchedule: (id) => req(`/schedules/${id}/run`, { method: "POST" }),
  createEnsemble: (body) => req("/ensembles", json(body)),
  history: (name) => req(`/models/${name}/history`),
  promote: (name, version) => req(`/models/${name}/${version}/promote`, { method: "POST" }),
  unpromote: (name) => req(`/models/${name}/unpromote`, { method: "POST" }),
  clearJobs: () => req("/jobs", { method: "DELETE" }),
  cancelJob: (id) => req(`/jobs/${id}/cancel`, { method: "POST" }),
  retryJob: (id) => req(`/jobs/${id}/retry`, { method: "POST" }),
  renameModel: (name, newName) =>
    req(`/models/${name}`, { method: "PATCH", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ new_name: newName }) }),
  v1Model: (name) => req(`/models/${name}`),
  authStatus: () => req("/auth/status"),
  login: (username, password) => req("/auth/login", json({ username, password })),
  changePassword: (current_password, new_password) => req("/auth/password", json({ current_password, new_password })),
  users: () => req("/auth/users"),
  audit: ({ user, action, refused, before, limit = 100 }) => {
    const q = new URLSearchParams({ limit });
    if (user) q.set("user", user);
    if (action) q.set("action", action);
    if (refused) q.set("refused", "true");
    if (before != null) q.set("before", before);
    return req(`/audit?${q}`);
  },
  createUser: (body) => req("/auth/users", json(body)),
  updateUser: (id, body) => req(`/auth/users/${id}`, { ...json(body), method: "PATCH" }),
  deleteUser: (id) => req(`/auth/users/${id}`, { method: "DELETE" }),
  userKeys: (id) => req(`/auth/users/${id}/keys`),
  newUserKey: (id, name) => req(`/auth/users/${id}/keys`, json({ name })),
  revokeUserKey: (id, keyId) => req(`/auth/users/${id}/keys/${keyId}`, { method: "DELETE" }),
  myKeys: () => req("/auth/keys"),
  newKey: (name) => req("/auth/keys", json({ name })),
  revokeKey: (id) => req(`/auth/keys/${id}`, { method: "DELETE" }),
  // Rapport et export : téléchargés avec la clé (un simple lien ne peut pas porter l'en-tête X-API-Key).
  openReport: (name, version) => blobOf(`/models/${name}/${version}/report`).then((b) => {
    window.open(URL.createObjectURL(b), "_blank", "noopener");
  }),
  exportModel: (name, version) => blobOf(`/models/${name}/${version}/export`).then((b) => {
    const a = document.createElement("a");
    a.href = URL.createObjectURL(b);
    a.download = `${name}-v${version}.zip`;
    a.click();
    setTimeout(() => URL.revokeObjectURL(a.href), 10000);
  }),
  modelDataset: (name, version, dataset) => blobOf(`/models/${name}/${version}/dataset`).then((b) => {
    const a = document.createElement("a");
    a.href = URL.createObjectURL(b);
    a.download = `${name}-v${version}-${dataset || "donnees"}.csv`;
    a.click();
    setTimeout(() => URL.revokeObjectURL(a.href), 10000);
  }),
  restoreModelDataset: (name, version) => req(`/models/${name}/${version}/dataset/restore`, { method: "POST" }),
  importExternalModel: (file, { name, dataset_id, target, task, columns }) => {
    const f = new FormData();
    f.append("file", file);
    f.append("trusted", "true");
    f.append("name", name);
    f.append("dataset_id", dataset_id);
    f.append("target", target);
    if (task) f.append("task", task);
    if (columns && columns.trim()) f.append("columns", columns);
    return req("/models/import-external", { method: "POST", body: f });
  },
  importModel: (file, name) => {
    const f = new FormData();
    f.append("file", file);
    f.append("trusted", "true");
    if (name) f.append("name", name);
    return req("/models/import", { method: "POST", body: f });
  },
  realtimeStatus: () => req("/realtime/status"),
  realtimeDataset: (body) => req("/realtime/datasets", json(body)),
  realtimeCommand: (device, name, data) =>
    req(`/realtime/devices/${encodeURIComponent(device)}/command`, json({ name, data })),
  predict: (name, version, rows) => req(`/predict/${name}/${version}`, json({ rows })),
  explain: (name, version, row) => req(`/explain/${name}/${version}`, json({ row })),
  predictCsv: (name, version, file, sheet) =>
    req(`/predict-csv/${name}/${version}` + sheetQs(sheet), upload(file)),
};

// Nombres au format français : virgule décimale, espace des milliers à partir de 10 000
// (une année reste « 1925 »), et une précision qui dépend de l'ordre de grandeur.
export const fmt = (v) => {
  if (v == null) return "—";
  if (typeof v !== "number") return String(v);
  const a = Math.abs(v);
  const digits = Number.isInteger(v) || a >= 1000 ? 0 : a >= 100 ? 1 : a >= 1 ? 2 : 3;
  return v.toLocaleString("fr-FR", { maximumFractionDigits: digits, useGrouping: "min2" });
};

export const METRIC_LABELS = {
  accuracy: "Accuracy",
  balanced_accuracy: "Accuracy équilibrée",
  precision: "Précision",
  recall: "Rappel",
  f1: "F1",
  roc_auc: "AUC",
  r2: "R²",
  rmse: "RMSE",
  mae: "MAE",
};

// Critères de la validation croisée (recherche de paramètres, choix automatique).
export const SCORING_LABELS = {
  r2: "R²",
  f1_weighted: "F1 pondéré",
  accuracy: "Accuracy",
  balanced_accuracy: "Accuracy équilibrée",
  neg_root_mean_squared_error: "RMSE",
  neg_mean_absolute_error: "MAE",
};
export const scoringLabel = (s) => SCORING_LABELS[s] || s;

// Paramètres lisibles : « n_estimators = 100, max_depth = illimité ».
export const fmtParams = (p) =>
  Object.entries(p || {}).map(([k, v]) => `${k} = ${v == null ? "illimité" : fmt(v)}`).join(", ");
