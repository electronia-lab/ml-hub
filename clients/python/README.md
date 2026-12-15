# mlhub-client

Client Python de l'API v1 de ML Hub : lister les modèles, importer des données, lancer un entraînement, suivre
un job et prédire. Aucune dépendance : seulement la bibliothèque standard (`urllib`), Python 3.9 ou plus récent.

## Installation

Depuis la racine du dépôt :

```powershell
pip install .\clients\python
```

Pour un autre poste, construire le paquet puis installer le fichier `.whl` obtenu :

```powershell
pip wheel .\clients\python --no-deps -w dist
pip install .\dist\mlhub_client-0.1.0-py3-none-any.whl
```

Vérification :

```powershell
python -c "import mlhub_client; print(mlhub_client.__version__)"
```

## Démarrage rapide

```python
from mlhub_client import Client, MLHubError

hub = Client("http://127.0.0.1:8080", api_key="mlh_...")   # ou variables MLHUB_URL et MLHUB_API_KEY

# 1. Importer des données (CSV ou classeur .xlsx)
ds = hub.upload_dataset("clients.csv")

# 2. Entraîner (attend la fin du job)
result = hub.train(ds, target="churn", algorithm="auto", task="classification", model_name="churn")
print(result)                     # {"name": "churn", "version": 3, "algorithm": "random_forest"}

# 3. Voir ce que le modèle attend
info = hub.model("churn")
print(info["columns"], info["example"]["row"])

# 4. Prédire
r = hub.predict("churn", row={"age": 42, "ville": "Lyon"})
print(r["prediction"], r["probabilities"], r["warnings"])
```

## Connexion au serveur

| Élément | Valeur |
|---|---|
| Adresse | celle de l'interface (`http://127.0.0.1:8080` en conteneurs) ou du backend (`http://localhost:8000`) ; `/api/v1` est ajouté s'il manque. Par défaut : `MLHUB_URL`, sinon `http://127.0.0.1:8080`. |
| Clé d'API | `api_key="mlh_..."` ou variable `MLHUB_API_KEY`. Envoyée dans l'en-tête `X-API-Key`. Se crée dans « Mon compte » de l'interface (ou par un administrateur). |
| Connexion par mot de passe | `hub.login("nom", "mot de passe")` : le jeton obtenu (valable 12 h par défaut) sert aux appels suivants. |
| Sans authentification | si le serveur tourne sans `MLHUB_AUTH`, rien n'est à fournir. |

Une clé d'API est limitée à `MLHUB_RATE_LIMIT` requêtes par minute (1000 par défaut). Au-delà, l'appel lève
`MLHubError` avec `status == 429` ; le message indique combien de secondes attendre.

## Référence

### `Client(url=None, api_key=None, token=None, timeout=60)`

Crée un client. `url` : adresse du serveur (avec ou sans `/api/v1`) ; `api_key` : clé d'API ; `token` : jeton
de connexion déjà obtenu (utilisé seulement sans `api_key`) ; `timeout` : délai d'une requête HTTP, en
secondes. Attribut `base` : adresse complète de l'API.

### Connexion

| Méthode | Route | Renvoie |
|---|---|---|
| `status()` | `GET /api/v1/auth/status` | `{enabled, user}` : authentification activée ou non, compte reconnu |
| `login(username, password)` | `POST /api/v1/auth/login` | `{access_token, token_type, expires_at, user}` ; le jeton remplace la clé d'API pour la suite |

### Modèles

| Méthode | Route | Renvoie |
|---|---|---|
| `models()` | `GET /api/v1/models` | liste des fiches de toutes les versions, plus récentes d'abord |
| `model(name, version=None)` | `GET /api/v1/models/{name}` | `{name, version, promoted, task, target, algorithm, classes, columns, example}` ; version promue, sinon la plus récente |
| `card(name, version)` | `GET /api/v1/models/{name}/{version}` | fiche complète (métriques, paramètres, colonnes…) ; voir `docs/model-card.md` |

### Données

| Méthode | Route | Renvoie |
|---|---|---|
| `datasets()` | `GET /api/v1/datasets` | liste des identifiants de datasets |
| `upload_dataset(path, sheet=None)` | `POST /api/v1/datasets` | identifiant du dataset créé. `path` : CSV (encodages et séparateurs Windows acceptés) ou `.xlsx` ; `sheet` : feuille à lire, obligatoire si le classeur en a plusieurs |

### Entraînement et jobs

| Méthode | Route | Renvoie |
|---|---|---|
| `train(dataset_id, target, algorithm, task, model_name, params=None, wait=True, timeout=None, **options)` | `POST /api/v1/train` | avec `wait=True` : le résultat `{name, version, algorithm}` ; avec `wait=False` : l'identifiant du job |
| `job(job_id)` | `GET /api/v1/jobs/{job_id}` | état du job : `status` (`queued`, `running`, `done`, `error`, `cancelled`), `result`, `error`, `meta` |
| `wait(job_id, timeout=None, poll=1.0)` | `GET /api/v1/jobs/{job_id}` (répété) | le `result` du job une fois terminé |
| `cancel(job_id)` | `POST /api/v1/jobs/{job_id}/cancel` | le job, avec `cancel_requested: true` |

Paramètres de `train` :

- `algorithm` : un identifiant de `GET /api/v1/algorithms` (`random_forest`, `logistic_regression`…), ou
  `"auto"` pour comparer plusieurs algorithmes et garder le meilleur ;
- `task` : `"classification"` ou `"regression"` ;
- `params` : paramètres de l'algorithme (`{"n_estimators": 200}`) ;
- `options` : autres champs de `POST /api/v1/train`, passés tels quels : `test_size`, `exclude_columns`,
  `text_columns`, `balance_classes`, `search`, `split`, `threshold`, `auto`. Exemple :
  `hub.train(ds, "ventes", "hist_gradient_boosting", "regression", "ventes", split={"method": "chronological",
  "time_column": "date"})`.

`wait` interroge le serveur toutes les `poll` secondes. Il lève `JobFailed` si le job finit en erreur, est
annulé ou interrompu par un redémarrage du serveur, et `TimeoutError` au-delà de `timeout` secondes (le job
continue alors sur le serveur : reprendre avec `hub.wait(job_id)`).

### Prédiction

| Méthode | Route | Renvoie |
|---|---|---|
| `predict(name, row=None, rows=None, version=None)` | `POST /api/v1/predict/{name}` | `row` : `{model, version, task, target, prediction, probabilities, warnings}` ; `rows` : `predictions` et `probabilities` en listes |

Donner soit `row` (un dictionnaire colonne → valeur), soit `rows` (une liste, 10 000 lignes au plus) ;
sinon `ValueError`. Sans `version`, la version promue est utilisée (sinon la plus récente). `probabilities` vaut
`None` en régression. `warnings` signale les valeurs vides, hors plage ou les catégories inconnues. Pendant un
test A/B, la réponse peut porter `ab_test: {id, arm, version}`.

### Erreurs

| Exception | Quand | Attributs |
|---|---|---|
| `MLHubError` | l'API refuse la requête, ou le serveur est injoignable | `status` (code HTTP, `None` si injoignable), `message` (message du serveur, en français ; erreurs de validation `422` mises en une ligne) |
| `JobFailed` (sous-classe de `MLHubError`) | `wait` / `train` : job en erreur, annulé ou interrompu | `job` : état complet du job |

```python
from mlhub_client import Client, JobFailed, MLHubError

hub = Client()
try:
    hub.train("clients", target="churn", algorithm="auto", task="classification", model_name="churn")
except JobFailed as e:
    print("Entraînement en échec :", e.job["error"])
except MLHubError as e:
    if e.status == 429:
        print("Trop de requêtes :", e.message)
    else:
        print(e.status, e.message)
```

## Pour aller plus loin

Le SDK couvre les usages courants. Les autres routes (comparaison, planifications, tests A/B, webhooks…) sont
décrites dans [`docs/api-reference.md`](../../docs/api-reference.md) et se testent dans la documentation
interactive du serveur (`/api/v1/docs`). Le SDK est testé contre un vrai serveur par
`backend/tests/test_client_sdk.py`.
