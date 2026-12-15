# CLAUDE.md — ML Hub

Les instructions de référence sont dans `AGENTS.md` (périmètre, invariants, validation, livraison) :

@AGENTS.md

Ce fichier complète `AGENTS.md` avec ce qu'il ne détaille pas. En cas de contradiction, le code et
`docs/architecture.md` font foi.

Authentification : jetons JWT en HMAC-SHA256 de la bibliothèque standard, mots de passe scrypt, clés d'API
envoyées dans `X-API-Key` (préfixe `mlh_`).

## Modules absents du tableau d'AGENTS.md

| Module | Rôle |
| --- | --- |
| `audit.py` | Journal d'activité (middleware), purge selon `MLHUB_AUDIT_DAYS` |
| `ratelimit.py` | Débit par clé d'API et échecs de connexion (fenêtre glissante en mémoire) |
| `notify.py` | Webhooks signés, envoyés en arrière-plan (fin de job, alertes) |
| `schedules.py`, `driftwatch.py` | Réentraînements planifiés (fil du serveur), alertes de dérive sur les prédictions |
| `abtest.py`, `ensemble.py`, `external.py` | Tests A/B entre versions, modèles ensemblistes, import d'un modèle sklearn entraîné ailleurs |
| `dsmerge.py` | Fusion de deux datasets par horodatage (`merge_asof`), route `POST /datasets/merge` |
| `comments.py`, `leakage.py`, `plots.py` | Commentaires d'équipe, repérage des fuites, données des graphiques |
| `examples.py`, `gen_api_reference.py` | Exemples ajoutés à l'OpenAPI ; génération de `docs/api-reference.md` |
| `clients/python/` | Client `mlhub-client` (bibliothèque standard seulement), non importé par le backend, testé par `tests/test_client_sdk.py` |
| `docker-compose.nas.yml`, `.env.nas.example` | Déploiement sur NAS (voir `docs/deploiement-nas.md`) |

Frontend : une page par composant dans `frontend/src/` (liste `PAGES` dans `App.jsx`, filtrée par permission
via `can(user, p.perm)`). `theme.js` gère le mode sombre / clair de l'interface « Console ».

## Règles supplémentaires

- **Permission de chaque route** : une route ajoutée au `router` de `main.py` déclare son droit avec
  `dependencies=PREDICT`, `TRAIN` ou `ADMIN`. `test_every_route_declares_a_permission` échoue sinon. Le routeur
  `public` est réservé à l'état de l'authentification et à la connexion.
- **Après un changement de route** : mettre à jour `docs/api.md` (titre exact `### METHODE /chemin`), puis
  régénérer la référence avec `.\.venv\Scripts\python.exe gen_api_reference.py` depuis `backend/` :
  `test_api_reference_is_up_to_date` compare le fichier généré.
- `tests/test_docs.py` vérifie aussi que chaque métrique et chaque champ de fiche figurent dans
  `docs/model-card.md`, et que les exemples d'intégration apparaissent dans l'OpenAPI.
- **Schéma de base** : `SCHEMA_VERSION` dans `db.py` (actuellement 10) ; un index ajouté passe par
  `ensure_indexes`, car `create_all` ne le crée que sur une table neuve.
- **Un seul processus uvicorn** : jobs, compteurs de débit, tests A/B, fenêtres de dérive et caches sont en
  mémoire. Ne pas introduire `--workers N` ni de second backend sur la même base ou le même `storage/`.
- **Boucle asyncio** : les routes qui reçoivent un fichier ou calculent restent des `def` (exécutées dans un
  fil), pas des `async def`.
- **Ordre des verrous des jobs** (`jobs.py`) : `_commit_lock`, puis `_disk_lock`, puis `_lock`.
- **Variables d'environnement** : liste complète dans le `README.md`. Une variable nouvelle utile en conteneur
  doit aussi figurer dans la section `environment` du service `backend` de `compose.yaml`.
- **Fichier `.env`** : il existe à la racine et contient des secrets. Ne pas en afficher le contenu, ne pas
  le copier ni le committer.
