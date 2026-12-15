# Lancer ML Hub avec Podman (ou Docker)

Trois conteneurs, décrits dans `compose.yaml` à la racine du projet :

| Service | Contenu | Adresse sur ce PC |
|---|---|---|
| `db` | PostgreSQL 17 : fiches des modèles, numéros de version, version promue, jobs | aucune (le backend seul y accède) |
| `web` | interface (build de production) servie par nginx, qui relaie `/api` vers le backend | http://127.0.0.1:8080 |
| `backend` | API FastAPI (`backend/Dockerfile`, Python 3.12) | http://127.0.0.1:8000 (API sous `/api/v1/...`, documentation `/api/v1/docs`) |
| `optuna-dashboard` | facultatif (profil `optuna`) : tableau de bord des recherches Optuna, voir plus bas | http://127.0.0.1:8081 |

## Démarrer
Podman Desktop doit tourner (machine Podman démarrée). La première fois, crée le fichier `.env` à côté de
`compose.yaml` en copiant le modèle `.env.example`, puis choisis le mot de passe de la base (lettres et
chiffres seulement, il entre dans une adresse) :

```powershell
Copy-Item .env.example .env
```

`.env.example` a les mêmes clés et les mêmes valeurs que `.env.nas.example` (connexion obligatoire, caches
réduits, etc.) : les essais locaux se font dans les conditions du NAS. Seuls changent les emplacements (dossier
`storage\` du projet, volume `pgdata`), l'écoute sur `127.0.0.1` et le mot de passe de la base. Pour
reproduire aussi les plafonds de mémoire et de processeur du NAS, décommente `mem_limit` et `cpus` du service
`backend` dans `compose.yaml`. Une variable ajoutée à l'un des deux modèles doit l'être aussi à l'autre et
aux deux fichiers compose.

Ce fichier n'est pas versionné (`.gitignore`). Le mot de passe n'est appliqué qu'à la **création** de la
base : le changer ensuite dans `.env` empêche le backend de s'y connecter (message « Base de données
injoignable »). Pour le changer, modifie-le d'abord dans PostgreSQL (`ALTER USER mlhub PASSWORD '...'`), puis
dans `.env`.

Depuis le dossier du projet :

```powershell
podman compose up -d --build
```

Ouvre ensuite http://127.0.0.1:8080. Le premier build prend quelques minutes (téléchargement de Python, Node
et des bibliothèques) ; les suivants sont rapides. Après une modification du code, relance la même commande.

```powershell
podman compose logs -f backend    # journaux du backend
podman compose down               # arrêter (les modèles et datasets restent dans storage\)
```

## Données
- Le dossier `storage\` du projet est monté dans le backend (`/data`) : fichiers des modèles (`model.joblib`),
  datasets et copies des fiches et des jobs.
- Les fiches, numéros de version, version promue et jobs de référence sont dans PostgreSQL, dans le volume
  Podman `ml-hub_pgdata`. Au premier démarrage, ce qui existe déjà dans `storage\` y est recopié
  automatiquement, sans modifier les fichiers.
- Les deux survivent à `podman compose down` et à la reconstruction des images. `podman compose down -v`
  **efface la base** (les fichiers de `storage\` restent, et seraient réimportés au démarrage suivant).
- Sauvegarde de la base : `podman compose exec db pg_dump -U mlhub mlhub > sauvegarde.sql`.

En lancement classique (sans conteneur), ML Hub utilise sa propre base SQLite (`storage\mlhub.db`), distincte
de PostgreSQL. À chaque démarrage, chacune importe les nouvelles versions trouvées en fichiers, mais une
suppression, un renommage ou une promotion fait dans un mode n'est pas vu par l'autre (un modèle supprimé
d'un côté resterait listé de l'autre, sans pouvoir prédire). Choisis un mode et garde-le.

**N'utilise pas en même temps** le backend en conteneur et un backend lancé à la main (`uvicorn`) sur le même
`storage\` : chacun gère ses propres jobs, et au redémarrage l'un pourrait marquer « interrompus » les jobs de
l'autre. Le port 8000 est d'ailleurs le même : arrête l'un avant de démarrer l'autre, ou change le port.

## Réglages (facultatifs)
Dans le fichier `.env` à côté de `compose.yaml` (toutes les clés sont dans `.env.example` ; liste complète
dans le `README.md`). Les valeurs par défaut ci-dessous sont celles du backend, appliquées quand la ligne est
absente de `.env` :

| Variable | Par défaut | Rôle |
|---|---|---|
| `MLHUB_WEB_PORT` | `8080` | port de l'interface |
| `MLHUB_API_PORT` | `8000` | port de l'API (exemples de la fiche « Utiliser depuis un programme ») |
| `MLHUB_STORAGE_DIR` | `./storage` | dossier des données (ex. `D:/sauvegardes/ml-hub-storage` pour des essais) |
| `MLHUB_MODEL_CACHE` | `8` | modèles gardés en mémoire pour prédire (`0` : aucun) |
| `POSTGRES_PASSWORD` | aucun (obligatoire) | mot de passe de la base PostgreSQL |
| `MLHUB_AUTH` | `0` | `1` : connexion obligatoire, avec rôles (voir ci-dessous) |
| `MLHUB_ADMIN_PASSWORD` | vide | mot de passe du compte `admin` créé au premier démarrage (vide : tiré au hasard, voir ci-dessous) |
| `MLHUB_JWT_SECRET` | vide | secret des jetons de connexion (sinon tiré au hasard et gardé dans la base) |
| `MLHUB_AUDIT_DAYS` | `365` | jours gardés dans le journal d'activité (`0` : sans limite) |
| `MLHUB_SCHEDULER` | `1` | `0` coupe les réentraînements planifiés (une seule instance du backend devrait les lancer ; la réservation en base évite les doublons) |
| `MLHUB_DRIFT_ALERT` | `forte` | niveau qui déclenche une alerte de dérive sur les prédictions : `forte`, `moderee` ou `off` |
| `MLHUB_RATE_LIMIT` | `1000` | requêtes par minute et par clé d'API (`0` : sans limite) ; au-delà, réponse `429` |
| `MLHUB_JWT_HOURS` | `12` | durée de validité d'une connexion, en heures (à ajouter dans `compose.yaml` si besoin) |
| `MLHUB_MODEL_CACHE_MB` | `2048` | taille cumulée (Mo de `model.joblib`) des modèles gardés en mémoire (`0` : sans borne) (à ajouter dans `compose.yaml` si besoin) |
| `MLHUB_DATASET_CACHE_MB` | `512` | mémoire des datasets déjà lus gardés pour les relectures (`0` : aucun) (à ajouter dans `compose.yaml` si besoin) |
| `MLHUB_MAX_UPLOAD_MB` | `1024` | taille maximale d'un fichier envoyé (dataset, fichier à prédire, modèle) ; au-delà, `413` (à ajouter dans `compose.yaml` si besoin) |
| `MLHUB_MAX_PREDICT_ROWS` | `100000` | lignes au plus dans un fichier à prédire (`0` : sans limite) ; JSON : 10 000 lignes par appel (à ajouter dans `compose.yaml` si besoin) |
| `MLHUB_MAX_QUEUED` | `20` | calculs (entraînements, comparaisons) en attente au plus ; au-delà, `429` (à ajouter dans `compose.yaml` si besoin) |
| `MLHUB_LOGIN_RATE_LIMIT` | `10` | échecs de connexion par minute et par adresse, clés d'API inconnues par minute et par adresse ; au-delà, `429` (`0` : sans limite) (à ajouter dans `compose.yaml` si besoin) |
| `MLHUB_LOGIN_USER_RATE_LIMIT` | 5 × `MLHUB_LOGIN_RATE_LIMIT` | échecs de connexion par minute pour un même nom, toutes adresses confondues (une seule adresse ne peut pas bloquer le compte de quelqu'un d'autre) (à ajouter dans `compose.yaml` si besoin) |
| `MLHUB_ADMIN_USER` | `admin` | nom de l'administrateur créé au premier démarrage (à ajouter dans `compose.yaml` si besoin) |
| `MLHUB_ALLOW_IMPORT` | `1` | `0` ferme l'import de modèles (`.joblib`, `.pkl`, zip), qui exécute du code au chargement (à ajouter dans `compose.yaml` si besoin) |
| `MLHUB_PUBLIC` | `0` | `1` : serveur exposé sur Internet, réglages stricts ; voir [deploiement-vps.md](deploiement-vps.md) |
| `MLHUB_OPTUNA_STORE` | `0` | `1` : études Optuna gardées pour optuna-dashboard (PostgreSQL : la base de ML Hub ; SQLite : `optuna.db` dans le stockage) ; `0` : en mémoire |
| `MLHUB_OPTUNA_PORT` | `8081` | port du tableau de bord Optuna (service facultatif `optuna-dashboard`) |
| `MLHUB_DB_POOL` | `10` | connexions PostgreSQL gardées ouvertes (et autant en plus aux pointes) (à ajouter dans `compose.yaml` si besoin) |

Si tu changes `MLHUB_API_PORT`, les exemples affichés dans « Utiliser depuis un programme » (port 8000) ne
correspondent plus : adapte le port dans la commande.

## Tableau de bord Optuna (facultatif)
Les recherches Optuna (« Optimiser les paramètres » à l'entraînement) se font par défaut en mémoire. Pour les
suivre dans [optuna-dashboard](https://github.com/optuna/optuna-dashboard) (courbes de convergence, importance
des paramètres, essais un par un) :

1. Ajoute `MLHUB_OPTUNA_STORE=1` dans `.env`, puis relance le backend (`podman compose up -d backend`). Chaque
   recherche est alors gardée dans la base PostgreSQL de ML Hub, dans les tables propres à Optuna (`studies`,
   `trials`…), sous un nom du type `random_forest classification 2026-12-13 09:15:02 a1b2c3`.
2. Démarre le tableau de bord, qui ne démarre pas avec les autres services (profil `optuna`) :

```powershell
podman compose --profile optuna up -d
```

3. Ouvre http://127.0.0.1:8081 (port `MLHUB_OPTUNA_PORT`). Pour l'arrêter : `podman compose --profile optuna stop optuna-dashboard`.

Le backend crée les tables d'Optuna à son démarrage quand `MLHUB_OPTUNA_STORE=1` ; le tableau de bord, qui ne
les crée pas, attend donc que le backend soit prêt. Sans ce réglage, il s'arrête en boucle avec « relation
"version_info" does not exist ». Le tableau de bord reçoit l'adresse de la base en argument et lit le même mot de passe (`POSTGRES_PASSWORD`).
Il peut aussi supprimer des études : cela n'a aucun effet sur les modèles ni sur leurs fiches, qui gardent le
résumé de la recherche. Les recherches faites avant `MLHUB_OPTUNA_STORE=1` n'y figurent pas. Sans conteneur
(SQLite), les études vont dans `optuna.db` du dossier de stockage :
`optuna-dashboard sqlite:///C:/chemin/vers/storage/optuna.db`.

## Sécurité
Les ports ne sont ouverts que sur `127.0.0.1` : l'app n'est visible que depuis ce PC. Par défaut ML Hub n'a
pas de comptes, et un modèle importé peut exécuter du code (pickle) : ne l'ouvre pas au réseau sans activer
l'authentification. **Ce compose n'est pas fait pour Internet** (pas de HTTPS, authentification facultative) :
pour un VPS, utilise `docker-compose.vps.yml` ([deploiement-vps.md](deploiement-vps.md)).

nginx (image `web`) ajoute les en-têtes de sécurité (CSP, `X-Frame-Options`, `nosniff`, `Referrer-Policy`),
limite le débit par adresse (`NGINX_API_RATE`, `NGINX_LOGIN_RATE`) et la taille des envois (`NGINX_MAX_BODY`,
1 Go par défaut), et remplace l'en-tête `X-Forwarded-For` par l'adresse réelle du client. Ces valeurs se
règlent par variables d'environnement du service `web` (valeurs par défaut dans `frontend/Dockerfile`).

Avec `MLHUB_AUTH=1` dans `.env`, l'interface demande de se connecter et chaque appel à l'API exige un jeton
de connexion ou une clé d'API ; chaque compte a un rôle (administrateur, data analyst, lecteur). Au premier
démarrage sans aucun compte, le serveur crée l'administrateur `admin` avec un mot de passe **aléatoire**,
écrit une seule fois dans son journal :

```powershell
podman compose logs backend | Select-String "premier compte"
```

Connecte-toi avec, puis change-le dans « Mon compte ». Pour choisir ce mot de passe toi-même, mets
`MLHUB_ADMIN_PASSWORD=...` dans `.env` avant le premier démarrage (puis retire la ligne). Autre voie, à la main
(mot de passe demandé, clé d'API affichée une seule fois) :

```powershell
podman compose exec backend python manage.py create-user admin --role admin
```

Les autres comptes se créent ensuite dans la page « Utilisateurs » de l'interface. Les comptes sont dans la
base : ceux de PostgreSQL (conteneurs) et ceux de SQLite (lancement classique) sont distincts.

## Versions
Le backend installe `requirements.txt` avec les versions exactes de `backend/requirements.lock` (celles qui
passent les tests). Après une mise à jour des bibliothèques qui passe les tests, régénère ce fichier
(`pip freeze > requirements.lock` dans le venv du backend). Les modèles entraînés hors conteneur et dans le
conteneur sont compatibles tant que les versions de scikit-learn sont les mêmes.
