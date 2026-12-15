# ML Hub

Une plateforme locale d'apprentissage automatique, à la manière d'un « Hugging Face » privé : on importe un
fichier CSV ou Excel, on entraîne un modèle scikit-learn (classification ou régression) depuis une interface
web, on garde chaque version avec sa fiche et ses mesures, puis on s'en sert pour prédire, depuis
l'interface ou depuis un autre programme par l'API.

Backend FastAPI (Python 3.12), base PostgreSQL (ou SQLite hors conteneur), interface React servie par nginx.

## Fonctionnalités

- **Données** : import CSV (encodages, séparateurs et virgule décimale Windows) et Excel `.xlsx` avec choix de
  la feuille ; versions des datasets (chaque modèle garde le fichier exact qui l'a entraîné).
- **Entraînement** : algorithmes scikit-learn déclarés dans un registre, choix automatique de l'algorithme,
  recherche d'hyperparamètres (aléatoire ou Optuna, avec progression en direct), pondération des classes,
  découpage chronologique, seuil de décision réglable,
  dates et texte libre, repérage des fuites de données et des catégories rares, modèles ensemblistes.
  Entraînements en arrière-plan, annulables, conservés après un redémarrage.
- **Modèles versionnés** : fiche complète (métriques, graphiques, importance des variables), historique des
  versions, version promue, comparaison de deux versions, comparaison de modèles par validation croisée,
  rapport imprimable, export et import (y compris de modèles scikit-learn entraînés ailleurs), commentaires
  d'équipe.
- **Prédiction** : saisie manuelle ou fichier, avertissements sur les valeurs inhabituelles, explication de
  chaque prédiction (valeurs de Shapley), contrôle de dérive des données.
- **Exploitation** : tableau de bord multi-modèles, réentraînement planifié, alertes de dérive, tests A/B
  entre deux versions, webhooks signés.
- **Temps réel (robotique)** : mesures des capteurs d'un robot reçues par WebSocket ou MQTT (broker du réseau
  local), tableau de bord en direct, enregistrement en base et création de datasets, prédiction à la volée et
  commandes vers le robot ([docs/realtime.md](docs/realtime.md)).
- **API v1** (`/api/v1`, documentée en OpenAPI) avec clés d'API et jetons JWT, comptes et rôles (`admin`,
  `data_analyst`, `lecteur`), limitation du débit par clé, journal d'activité, et un
  [client Python](clients/python/README.md) sans dépendance.

## Prérequis

| Pour | Il faut |
|---|---|
| Lancer l'application (recommandé) | [Podman](https://podman.io/) avec `podman compose` (Podman Desktop sous Windows), ou Docker avec `docker compose` |
| Développer le backend | Python 3.12 (version de l'image conteneur) |
| Développer l'interface | Node.js 22 et npm (version de l'image conteneur) |
| Utiliser le client Python | Python 3.9 ou plus récent |

## Installation avec Podman (ou Docker)

1. Récupère le dépôt et place-toi à sa racine.
2. Crée le fichier `.env` à côté de `compose.yaml` en copiant `.env.example` (mêmes réglages que le NAS),
   puis choisis le mot de passe de la base (`POSTGRES_PASSWORD`, lettres et chiffres seulement). Ce fichier
   est ignoré par Git : ne le committe jamais.

   ```powershell
   Copy-Item .env.example .env
   ```

3. Construis et démarre les trois conteneurs (`db`, `backend`, `web`) :

   ```powershell
   podman compose up -d --build
   ```

   Avec Docker : `docker compose up -d --build`. Le premier build prend quelques minutes.

4. Ouvre http://127.0.0.1:8080. L'API répond sur http://127.0.0.1:8000/api/v1 et sa documentation
   interactive sur http://127.0.0.1:8000/api/v1/docs.

Les ports ne sont ouverts que sur `127.0.0.1` (ce PC seulement). Arrêter : `podman compose down` (les données
restent). Détails, sauvegarde et précautions : [docs/containers.md](docs/containers.md).

Pour installer ML Hub sur un NAS (Ugreen ou autre hôte Docker), accessible depuis le réseau local :
[docs/deploiement-nas.md](docs/deploiement-nas.md) (`docker-compose.nas.yml`, `.env.nas.example`).
Pour un serveur exposé sur Internet (VPS), en HTTPS avec les réglages de sécurité adaptés :
[docs/deploiement-vps.md](docs/deploiement-vps.md) (`docker-compose.vps.yml`, `.env.vps.example`).

## Variables d'environnement

À mettre dans `.env` (conteneurs) ou à définir avant de lancer le backend (hors conteneur). Modèles :
`.env.example` (essais locaux, `compose.yaml`) et `.env.nas.example` (NAS, `docker-compose.nas.yml`), avec
les mêmes clés et les mêmes valeurs hors emplacements. Toutes les variables `MLHUB_*` du tableau (sauf
`MLHUB_STORAGE`, `MLHUB_API` et `MLHUB_PORT`, hors conteneur) et `TZ` sont transmises au backend par les deux
fichiers compose ; une variable nouvelle doit être ajoutée aux deux, et aux deux modèles.

| Variable | Par défaut | Rôle |
|---|---|---|
| `POSTGRES_PASSWORD` | aucun (obligatoire en conteneurs) | mot de passe de la base PostgreSQL |
| `MLHUB_WEB_PORT` | `8080` | port de l'interface (compose) |
| `MLHUB_API_PORT` | `8000` | port de l'API (compose) |
| `MLHUB_STORAGE_DIR` | `./storage` | dossier des données monté dans le backend (compose) |
| `MLHUB_NAS_DIR`, `MLHUB_BIND` | `/volume1/docker/ml-hub`, `0.0.0.0` | dossier des données et adresse d'écoute sur le NAS (`docker-compose.nas.yml` seulement) |
| `TZ` | `Europe/Paris` | fuseau horaire des conteneurs (compose) |
| `MLHUB_AUTH` | `0` | `1` : connexion obligatoire, rôles appliqués (compose) |
| `MLHUB_ADMIN_PASSWORD` | vide | mot de passe du compte `admin` créé au premier démarrage (compose) |
| `MLHUB_JWT_SECRET` | vide | secret des jetons de connexion ; vide : tiré au hasard et gardé en base (compose) |
| `MLHUB_JWT_HOURS` | `12` | durée d'une connexion, en heures |
| `MLHUB_MODEL_CACHE` | `8` | modèles gardés en mémoire pour prédire (compose) |
| `MLHUB_RATE_LIMIT` | `1000` | requêtes par minute et par clé d'API (`0` : sans limite) |
| `MLHUB_MODEL_CACHE_MB` | `2048` | taille cumulée (Mo de `model.joblib`) des modèles gardés en mémoire (`0` : sans borne) |
| `MLHUB_DATASET_CACHE_MB` | `512` | mémoire des datasets déjà lus gardés pour les relectures (`0` : aucun) |
| `MLHUB_MAX_UPLOAD_MB` | `1024` | taille maximale d'un fichier envoyé (dataset, fichier à prédire, modèle) ; au-delà, `413` |
| `MLHUB_MAX_PREDICT_ROWS` | `100000` | lignes au plus dans un fichier à prédire (`0` : sans limite) ; JSON : 10 000 lignes par appel |
| `MLHUB_MAX_QUEUED` | `20` | calculs (entraînements, comparaisons) en attente au plus ; au-delà, `429` |
| `MLHUB_LOGIN_RATE_LIMIT` | `10` | échecs de connexion par minute et par adresse ou par nom, clés d'API inconnues par minute et par adresse ; au-delà, `429` (`0` : sans limite) |
| `MLHUB_OPTUNA_STORE` | `0` | `1` : études Optuna gardées pour optuna-dashboard (PostgreSQL : la base de ML Hub ; SQLite : `optuna.db` dans le stockage) ; `0` : en mémoire |
| `MLHUB_DB_POOL` | `10` | connexions PostgreSQL gardées ouvertes (et autant en plus aux pointes) |
| `MLHUB_SCHEDULER` | `1` | `0` coupe les réentraînements planifiés |
| `MLHUB_DRIFT_ALERT` | `forte` | niveau d'alerte de dérive : `forte`, `moderee` ou `off` |
| `MLHUB_AUDIT_DAYS` | `365` | jours gardés dans le journal d'activité (`0` : sans limite) |
| `MLHUB_ROBOTICS` | `0` | `1` : active la partie robotique (temps réel WebSocket et MQTT, page « Temps réel ») ; `0` : ML Hub seul, routes `/realtime/...` en `404` (compose) |
| `MLHUB_MQTT_HOST` | vide | broker MQTT du réseau local pour le temps réel ; vide : pont MQTT éteint (compose, voir [docs/realtime.md](docs/realtime.md)) |
| `MLHUB_MQTT_PORT` | `1883` | port du broker MQTT (compose) |
| `MLHUB_MQTT_USERNAME`, `MLHUB_MQTT_PASSWORD` | vide | compte MQTT de ML Hub, si le broker en demande un (compose) |
| `MLHUB_MQTT_TLS` | `0` | `1` : connexion TLS au broker (compose) |
| `MLHUB_MQTT_PREFIX` | `mlhub` | début des topics : `<préfixe>/<robot>/sensors/<flux>`, etc. (compose) |
| `MLHUB_MQTT_CLIENT_ID` | `mlhub-<machine>` | identifiant MQTT de ML Hub |
| `MLHUB_MQTT_MODELS` | vide | modèles utilisables par MQTT (noms séparés par des virgules, `*` : tous) ; vide : tous sans `MLHUB_AUTH`, aucun avec (compose) |
| `MLHUB_REALTIME_STORE` | `1` | `0` : mesures des robots affichées et utilisées pour prédire, mais pas écrites en base (compose) |
| `MLHUB_REALTIME_DAYS` | `30` | jours de mesures des robots gardés en base (`0` : sans limite) (compose) |
| `DATABASE_URL` | vide | PostgreSQL (`postgresql+psycopg://...`) ; vide : SQLite `<stockage>/mlhub.db` (fixée par compose) |
| `MLHUB_STORAGE` | `storage/` du projet | dossier de stockage du backend hors conteneur |
| `MLHUB_API`, `MLHUB_PORT` | `http://localhost:8000`, `5173` | destination et port du serveur de développement Vite |

## Démarrage rapide

1. **Se connecter** (seulement si `MLHUB_AUTH=1`) : compte `admin`, mot de passe de `MLHUB_ADMIN_PASSWORD`
   ou celui écrit dans le journal (`podman compose logs backend | Select-String "premier compte"`).
2. **Entraîner** : page « Entraîner », importe un CSV, choisis la colonne à prédire, garde l'algorithme
   « Automatique », donne un nom et lance.
3. **Lire** : page « Modèles », ouvre la fiche : mesures, graphiques, importance des variables.
4. **Prédire** : page « Prédire », saisis une ligne ou importe un fichier.
5. **Depuis un programme** :

   ```powershell
   Invoke-RestMethod -Method Post -Uri http://127.0.0.1:8000/api/v1/predict/mon-modele `
     -ContentType "application/json" -Headers @{"X-API-Key"="mlh_..."} `
     -Body '{"row": {"age": 42, "ville": "Lyon"}}'
   ```

   ou en Python avec [`mlhub-client`](clients/python/README.md) :
   `Client("http://127.0.0.1:8080", api_key="mlh_...").predict("mon-modele", row={...})`.

## Documentation

| Document | Pour qui | Contenu |
|---|---|---|
| [docs/guide-utilisateur.md](docs/guide-utilisateur.md) | utilisateurs | parcours pas à pas dans l'interface |
| [docs/guide-admin.md](docs/guide-admin.md) | administrateurs | comptes, rôles, clés d'API, débit, webhooks, import de modèles, réglages |
| [docs/api-reference.md](docs/api-reference.md) | développeurs | référence de chaque route (générée depuis le code) |
| [clients/python/README.md](clients/python/README.md) | développeurs | client Python : installation et méthodes |
| [docs/api.md](docs/api.md) | développeurs | comportement détaillé de l'API, route par route |
| [docs/user-guide.md](docs/user-guide.md) | utilisateurs | précisions et cas particuliers de l'interface |
| [docs/realtime.md](docs/realtime.md) | développeurs, roboticiens | temps réel : WebSocket, MQTT, format des mesures, exemples pour le robot |
| [docs/containers.md](docs/containers.md) | administrateurs | conteneurs, données, sécurité |
| [docs/deploiement-nas.md](docs/deploiement-nas.md) | administrateurs | déploiement sur un NAS Ugreen (Docker) |
| [docs/deploiement-vps.md](docs/deploiement-vps.md) | administrateurs | déploiement sur un VPS exposé sur Internet (HTTPS, durcissement) |
| [docs/architecture.md](docs/architecture.md) | développeurs | structure, flux d'un entraînement, choix de conception |
| [docs/algorithms.md](docs/algorithms.md) | tous | algorithmes, pondération, recherche d'hyperparamètres |
| [docs/model-card.md](docs/model-card.md) | tous | champs de la fiche et définition des métriques |
| [docs/changelog.md](docs/changelog.md), [docs/roadmap.md](docs/roadmap.md) | tous | journal des changements, feuille de route |

Les tests vérifient que chaque route figure dans `docs/api.md`, que `docs/api-reference.md` est à jour et que
chaque algorithme est documenté.

## Développement (sans conteneur)

Backend, depuis `backend/` :

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt -c requirements.lock
$env:MLHUB_STORAGE = Join-Path $env:TEMP "mlhub-dev-storage"   # dossier d'essai, à définir avant le lancement
.\.venv\Scripts\python.exe -m uvicorn main:app --reload --port 8000
```

Sans `DATABASE_URL`, le backend utilise SQLite dans `<stockage>/mlhub.db` (distincte de la base des
conteneurs). Documentation interactive : http://localhost:8000/api/v1/docs.

Interface, depuis `frontend/`, dans un autre terminal :

```powershell
npm ci
npm run dev
```

Puis http://localhost:5173 (les appels `/api/v1/...` sont relayés vers le port 8000). Pour un second front
d'essai : `$env:MLHUB_PORT = "5180"; $env:MLHUB_API = "http://127.0.0.1:8001"` avant `npm run dev`.

N'utilise pas en même temps le backend en conteneur et un backend lancé à la main sur le même `storage/`.

### Tests

```powershell
cd backend
$env:MLHUB_STORAGE = Join-Path $env:TEMP "mlhub-test-storage"
.\.venv\Scripts\python.exe -m pytest tests -q
```

Les tests utilisent un dataset volontairement « sale » (valeurs manquantes, identifiants, texte libre, CSV
Windows, classes déséquilibrées), des dossiers temporaires et une base SQLite par test. Pour l'interface :
`npm run build` dans `frontend/`.

### Après un changement de route

Mettre à jour `docs/api.md`, puis régénérer la référence :

```powershell
cd backend
.\.venv\Scripts\python.exe gen_api_reference.py
```

### Ajouter un algorithme

Ajoute une entrée dans `ALGORITHMS` (`backend/registry.py`) avec ses classes scikit-learn et la description de
ses paramètres : le formulaire de l'interface se génère tout seul. Documente-le dans `docs/algorithms.md`.

## Stockage

```
storage/datasets/<id>.csv
storage/datasets/.versions/<sha256>.csv  # copie figée de chaque fichier d'entraînement
storage/models/<nom>/v<N>/model.joblib   # Pipeline complet (prétraitement + modèle)
storage/models/<nom>/v<N>/card.json      # copie de la fiche : paramètres, métriques, colonnes attendues
storage/models/<nom>/.next_version       # copie du compteur : un numéro de version n'est jamais réutilisé
storage/jobs/<id>.json                   # copie de l'état des entraînements
storage/mlhub.db                         # base SQLite (lancement classique, sans DATABASE_URL)
```

Les fiches, numéros de version, version promue, jobs, comptes et journaux sont dans la base de données
(PostgreSQL en conteneurs, SQLite sinon). Au premier démarrage, les fichiers existants y sont recopiés
automatiquement, sans être modifiés.

## Sécurité

- Par défaut, ML Hub n'a **pas de comptes** et n'écoute que sur `127.0.0.1`. Active `MLHUB_AUTH=1` avant
  toute ouverture à d'autres personnes : voir [docs/guide-admin.md](docs/guide-admin.md).
- Un modèle `.joblib` est un pickle : le charger exécute du code. N'importe jamais un modèle de provenance
  inconnue ; l'import est réservé aux administrateurs et exige une confirmation.
- Le fichier `.env` contient des secrets et n'est pas versionné.
