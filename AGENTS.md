# Instructions pour les agents — ML Hub

## Périmètre et méthode

Ces instructions s'appliquent à tout le dépôt. Communiquer en français et conserver le français dans l'interface, les messages d'erreur et la documentation ; les identifiants de code restent en anglais.

Avant de modifier le projet, lire `README.md`, la documentation du domaine concerné et `git status --short`. Préserver les modifications existantes, y compris les fichiers non suivis. Faire des changements ciblés et respecter le style des fichiers voisins. Ne pas ajouter de framework ou de dépendance sans besoin concret. PostgreSQL (avec SQLite hors conteneur) a été ajouté volontairement pour préparer la gestion des comptes et des rôles ; ne pas ajouter d'autre moteur de base de données.

## Repères dans le code

ML Hub est une application locale de classification et de régression scikit-learn, avec catalogue de modèles versionnés, entraînements asynchrones et prédiction.

| Emplacement | Responsabilité |
| --- | --- |
| `backend/main.py` | Routes FastAPI, schémas de requête, validation HTTP et orchestration |
| `backend/registry.py` | Registre déclaratif des algorithmes, paramètres et espaces de recherche |
| `backend/trainer.py` | Pipeline de prétraitement, entraînement, métriques et prédiction |
| `backend/jobs.py`, `backend/worker.py` | Persistance des jobs, annulation et processus de calcul |
| `backend/db.py` | Base de données (SQLAlchemy) : fiches, compteurs de versions, version promue et jobs ; PostgreSQL si `DATABASE_URL`, sinon SQLite `mlhub.db` ; import initial des fichiers existants |
| `backend/storage.py` | Import CSV et Excel (`.xlsx` converti en CSV, choix de la feuille), stockage, versions, promotion et cache des modèles |
| `backend/validation.py`, `backend/transfer.py` | Validation des prédictions et import/export des modèles |
| `backend/history.py` | Historique des performances d'un modèle par version, avec indication de comparabilité des jeux de test |
| `backend/auth.py`, `backend/manage.py` | Comptes, rôles, jetons JWT et clés d'API (si `MLHUB_AUTH=1`) ; gestion des comptes en ligne de commande |
| `backend/rare.py` | Signalement des catégories et classes très rares avant l'entraînement (sans rien bloquer ni modifier) |
| Autres modules de `backend/` | Validation croisée, sélection automatique, dates, texte, dérive, explications, seuils et rapports |
| `frontend/src/App.jsx` | Navigation entre modèles, comparaison, entraînement et prédiction |
| `frontend/src/api.js` | Client HTTP partagé, formatage des nombres et libellés des métriques |
| `frontend/src/*.jsx`, `frontend/src/styles.css` | Composants React et styles communs |
| `backend/tests/` | Tests API, documentation et vrais processus de calcul |
| `docs/` | Architecture, API, algorithmes, fiches modèles, guide, conteneurs, historique et feuille de route |

Le backend utilise des modules Python directement importés depuis `backend/`. Le frontend est en JavaScript/JSX avec React 18 et Vite ; la navigation repose sur l'état React. Respecter ces conventions.

## Installation et lancement

Commandes PowerShell depuis la racine, dans des terminaux distincts pour le backend et le frontend.

Backend (Python 3.12 est la version de l'image conteneur) :

```powershell
cd backend
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt -c requirements.lock
$env:MLHUB_STORAGE = Join-Path $env:TEMP "mlhub-dev-storage"
.\.venv\Scripts\python.exe -m uvicorn main:app --reload --port 8000
```

Utiliser un dossier de stockage dédié aux essais. `MLHUB_STORAGE` doit être défini avant l'import des modules backend. Toutes les routes sont servies sous `/api/v1` (anciennes adresses redirigées en `308`) ; l'API interactive est disponible sur `http://localhost:8000/api/v1/docs`.

Frontend :

```powershell
cd frontend
npm ci
npm run dev
```

L'interface est disponible sur `http://localhost:5173`. Le client appelle `/api/v1/...` ; Vite relaie ces chemins tels quels au backend, sans retirer de préfixe. `MLHUB_API` et `MLHUB_PORT` permettent de changer la destination et le port du serveur Vite. Conserver la cohérence avec le proxy de production dans `frontend/nginx/default.conf.template`.

Pour les conteneurs : `podman compose up -d --build` (ou `docker compose up -d --build`), puis `http://127.0.0.1:8080`. `POSTGRES_PASSWORD` doit être défini dans un fichier `.env` à côté de `compose.yaml` (ignoré par Git, ne jamais le committer). Consulter `docs/containers.md` avant de changer les images, ports ou volumes. Le montage par défaut utilise le vrai dossier `storage/` ; utiliser `MLHUB_STORAGE_DIR` pour des essais isolés. Le service `db` (PostgreSQL 17, volume `pgdata`) ne publie aucun port : seul le backend y accède.

Base de données : hors conteneur, sans `DATABASE_URL`, le backend utilise SQLite dans `<stockage>/mlhub.db` (rien à installer). Avec `DATABASE_URL` (cas des conteneurs), il utilise PostgreSQL. Ces deux bases sont distinctes ; au démarrage, chacune importe les versions trouvées en fichiers sans modifier ces fichiers.

## Invariants à préserver

- **Prétraitement commun** : sauvegarder le Pipeline scikit-learn complet. L'entraînement et la prédiction doivent appliquer les mêmes transformations, y compris dates, texte, valeurs manquantes et catégories inconnues.
- **Absence de fuite** : choisir algorithmes, hyperparamètres et seuils sans utiliser le jeu de test. Conserver les mêmes découpes entre modèles comparés et respecter le mode chronologique.
- **Registre déclaratif** : ajouter les algorithmes dans `registry.ALGORITHMS`. Le formulaire est généré à partir du registre ; éviter une seconde définition des paramètres dans le frontend.
- **Base de référence** : la base (PostgreSQL ou SQLite, via `db.py`) est la référence pour les fiches, les compteurs de versions, la version promue et les jobs. `card.json`, `.next_version`, `.promoted` et `jobs/*.json` restent écrits en copie (export, lecture manuelle, sauvegarde) et servent à l'import initial ; les garder synchronisés. `model.joblib` et les CSV restent dans le dossier de stockage. Toute évolution du schéma doit rester compatible avec SQLite et PostgreSQL et préserver les bases existantes (`SCHEMA_VERSION`).
- **Fiche de modèle** : la fiche (en base et dans `card.json`) décrit notamment les colonnes attendues, leurs types, paramètres et métriques. Préserver la lecture des modèles existants lors d'une évolution de format. Les valeurs non finies doivent être converties en JSON valide.
- **Versions** : un entraînement ou un import crée une nouvelle version. Ne jamais réutiliser un numéro supprimé ni perdre le compteur (`next_version` en base, copie `.next_version`). Respecter la version promue (`promoted` en base, copie `.promoted`), sinon la plus récente, pour les appels sans version explicite.
- **Publication** : la fiche (en base puis en copie `card.json`) est écrite après le modèle pour qu'une version incomplète n'apparaisse pas dans le catalogue. Maintenir les garanties de concurrence et l'invalidation du cache lors des suppressions et renommages.
- **Jobs** : valider les demandes avant d'accepter un job (`202` et `job_id`). Les calculs tournent normalement dans deux processus réutilisés ; le serveur enregistre les modèles. Préserver l'exclusion entre annulation et enregistrement final, ainsi que l'ordre des verrous documenté dans `jobs.py`.
- **Redémarrage** : restaurer l'historique ; marquer les jobs en cours comme interrompus sans les relancer automatiquement.
- **Imports** : conserver la prise en charge des CSV Windows (encodages, séparateurs et virgule décimale). Les `.xlsx` (reconnus à leur contenu, via `openpyxl`) sont convertis en CSV avec choix de feuille ; les anciens `.xls` sont refusés explicitement.
- **Confiance** : `joblib` utilise pickle. Ne jamais charger un modèle de provenance inconnue ; préserver la confirmation de confiance et les contrôles d'archive de l'import. L'authentification (`auth.py` : comptes, rôles `admin`, `data_analyst`, `lecteur`, JWT et clés d'API) est facultative et éteinte par défaut (`MLHUB_AUTH=0`) : conserver le mode sans compte et l'exposition locale par défaut. Chaque route du `router` de `main.py` déclare son droit (`PREDICT`, `TRAIN` ou `ADMIN`) ; un test le vérifie.

## Validation des changements

Adapter les contrôles au changement et indiquer les commandes réellement exécutées, leurs résultats et les limites éventuelles.

Depuis `backend/`, avec le Python de l'environnement du projet :

```powershell
$env:MLHUB_STORAGE = Join-Path $env:TEMP "mlhub-test-storage"
.\.venv\Scripts\python.exe -m pytest tests -q
```

Pour un contrôle ciblé : `python -m pytest tests/test_api.py -k <motif> -q`, en utilisant l'interpréteur de l'environnement. Les fixtures isolent datasets, modèles et jobs dans des dossiers temporaires, avec une base SQLite par test ; `DATABASE_URL` est ignoré. Pour un changement de `db.py` ou du stockage, passer aussi la suite sur PostgreSQL avec `MLHUB_TEST_DATABASE_URL=postgresql+psycopg://...` (base dédiée, vidée avant chaque test ; jamais la base réelle). `MLHUB_INPROCESS=1` est défini par défaut dans `conftest.py` ; `test_worker.py` active de vrais processus. Exécuter ces tests de processus si le changement touche les workers, l'annulation ou le cycle de vie des jobs. Ne pas remplacer leur couverture par le seul mode dans le serveur.

Depuis `frontend/`, exécuter `npm run build` pour un changement frontend. Pour une modification d'interaction, vérifier aussi le parcours concerné dans l'interface, ainsi que les états de chargement, erreur et succès. Aucun script de lint ni de test frontend n'est actuellement déclaré dans `package.json`.

Pour une correction de comportement backend, ajouter ou adapter un test de régression pertinent dans la suite existante. Ne pas installer de nouveaux outils uniquement pour une modification documentaire. Après toute modification, vérifier `git diff --check` et relire le diff.

## Documentation et dépendances

- Route ajoutée ou modifiée : mettre à jour `docs/api.md`. Les tests recherchent les titres exacts `### METHODE /chemin` pour chaque route.
- Algorithme ajouté : mettre à jour `docs/algorithms.md` avec son identifiant entre accents graves.
- Fiche ou métrique modifiée : mettre à jour `docs/model-card.md`.
- Comportement utilisateur ou architecture modifié : actualiser le guide ou l'architecture et consigner les changements significatifs dans `docs/changelog.md`. Ajuster la feuille de route si un point est réalisé.
- Garder cohérents `requirements.txt` et `requirements.lock` lors des changements de dépendances Python ; le Dockerfile utilise le second comme contraintes. Ne pas corriger le nom d'une dépendance par supposition.
- Conserver `frontend/package-lock.json` cohérent avec `package.json` ; privilégier `npm ci` pour installer l'existant.

## Données et livraison

`storage/` contient les données et modèles de l'utilisateur ; `_backup_avant_maj/` est une sauvegarde ignorée par Git. Ne pas les nettoyer, écraser ou utiliser comme fixtures. Le volume `pgdata` et `storage/mlhub.db` contiennent aussi des données de l'utilisateur : ne pas les supprimer ni les réinitialiser. Ne pas ajouter de données privées, modèles sérialisés, fichiers `.env`, environnements, `node_modules/` ou sorties de build au dépôt.

En fin de tâche, résumer les changements, les vérifications et les problèmes encore ouverts. Ne pas annoncer un test ou un lancement réussi sans l'avoir exécuté. Ne pas committer, pousser ni déployer sans demande de l'utilisateur.
