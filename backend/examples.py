"""Exemples d'intégration prêts à copier, ajoutés à la documentation interactive (/api/v1/docs et /redoc).

Trois opérations : lister les modèles, lancer un entraînement (et attendre sa fin), prédire. Chaque exemple
existe en JavaScript (fetch) et en Python (requests), avec la clé d'API. Ils sont ajoutés au schéma OpenAPI :
en fin de description de la route (affichée par Swagger UI) et sous `x-codeSamples` (onglets de ReDoc).
"""
API_PREFIX = "/api/v1"   # le même que main.API_PREFIX (vérifié par les tests)

BASE = f"http://127.0.0.1:8080{API_PREFIX}"
KEY_NOTE = "clé créée dans « Mon compte » ; inutile si MLHUB_AUTH est éteint"

JS_HEAD = f"""const API = "{BASE}";
const KEY = "mlh_votre_cle";   // {KEY_NOTE}
"""
PY_HEAD = f"""import requests

API = "{BASE}"
HEADERS = {{"X-API-Key": "mlh_votre_cle"}}   # {KEY_NOTE}
"""

SAMPLES = {
    ("get", "/models"): {
        "title": "Lister les modèles",
        "javascript": JS_HEAD + """
const r = await fetch(`${API}/models`, { headers: { "X-API-Key": KEY } });
if (!r.ok) throw new Error(JSON.stringify((await r.json()).detail));
for (const m of await r.json()) {
  console.log(`${m.name} v${m.version} : ${m.algorithm} (${m.task})`);
}
""",
        "python": PY_HEAD + """
r = requests.get(f"{API}/models", headers=HEADERS, timeout=30)
r.raise_for_status()
for m in r.json():
    print(f"{m['name']} v{m['version']} : {m['algorithm']} ({m['task']})")
""",
    },
    ("post", "/train"): {
        "title": "Lancer un entraînement et attendre sa fin",
        "javascript": JS_HEAD + """const headers = { "X-API-Key": KEY, "Content-Type": "application/json" };

const r = await fetch(`${API}/train`, {
  method: "POST", headers,
  body: JSON.stringify({ dataset_id: "clients", target: "churn", algorithm: "auto",
                         task: "classification", model_name: "churn" }),
});
if (!r.ok) throw new Error(JSON.stringify((await r.json()).detail));
const { job_id } = await r.json();

let job;
do {   // l'entraînement tourne en arrière-plan : on suit le job
  await new Promise((ok) => setTimeout(ok, 2000));
  job = await (await fetch(`${API}/jobs/${job_id}`, { headers })).json();
} while (job.status === "queued" || job.status === "running");
if (job.status !== "done") throw new Error(job.error);
console.log(job.result);   // { name, version, algorithm }
""",
        "python": PY_HEAD + """import time

r = requests.post(f"{API}/train", headers=HEADERS, timeout=30, json={
    "dataset_id": "clients", "target": "churn", "algorithm": "auto",
    "task": "classification", "model_name": "churn"})
if not r.ok:
    raise RuntimeError(r.json()["detail"])
job_id = r.json()["job_id"]

while True:   # l'entraînement tourne en arrière-plan : on suit le job
    time.sleep(2)
    job = requests.get(f"{API}/jobs/{job_id}", headers=HEADERS, timeout=30).json()
    if job["status"] not in ("queued", "running"):
        break
if job["status"] != "done":
    raise RuntimeError(job["error"])
print(job["result"])   # {"name", "version", "algorithm"}
""",
    },
    ("post", "/predict/{name}"): {
        "title": "Prédire avec la version promue",
        "javascript": JS_HEAD + """
const r = await fetch(`${API}/predict/churn`, {
  method: "POST",
  headers: { "X-API-Key": KEY, "Content-Type": "application/json" },
  body: JSON.stringify({ row: { age: 42, ville: "Lyon", abonnement: "mensuel" } }),
});
const out = await r.json();
if (!r.ok) throw new Error(JSON.stringify(out.detail));
console.log(out.prediction, out.probabilities, out.warnings);
""",
        "python": PY_HEAD + """
r = requests.post(f"{API}/predict/churn", headers=HEADERS, timeout=30,
                  json={"row": {"age": 42, "ville": "Lyon", "abonnement": "mensuel"}})
out = r.json()
if not r.ok:
    raise RuntimeError(out["detail"])
print(out["prediction"], out["probabilities"], out["warnings"])
""",
    },
}

LANGS = (("javascript", "JavaScript (fetch)", "js"), ("python", "Python (requests)", "python"))


def add_code_samples(schema: dict) -> dict:
    """Ajoute les exemples au schéma OpenAPI (une seule fois : le schéma est gardé en cache par FastAPI)."""
    if schema.get("x-mlhub-examples"):
        return schema
    for (method, path), s in SAMPLES.items():
        op = schema.get("paths", {}).get(API_PREFIX + path, {}).get(method)
        if op is None:
            continue
        blocks = "\n\n".join(f"{label} :\n```{fence}\n{s[lang].strip()}\n```" for lang, label, fence in LANGS)
        op["description"] = (op.get("description") or "").rstrip() + (
            f"\n\n#### Exemple : {s['title'].lower()}\n\nRemplace `mlh_votre_cle` par ta clé d'API et l'adresse "
            f"par celle de ton serveur (`http://localhost:8000{API_PREFIX}` hors conteneurs). En Python, le paquet "
            f"`mlhub-client` (`clients/python`) fait la même chose en une ligne. Le JavaScript tourne tel quel dans "
            f"Node.js 18 ou plus (module ES) ; une page web servie depuis une autre adresse serait bloquée par le "
            f"navigateur (CORS).\n\n{blocks}")
        op["x-codeSamples"] = [{"lang": label.split(" ")[0], "label": label, "source": s[lang].strip()}
                               for lang, label, _ in LANGS]
    schema["x-mlhub-examples"] = True
    return schema
