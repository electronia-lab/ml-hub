# Architecture

ML Hub est un « Hugging Face » local : un catalogue de modèles scikit-learn versionnés, un espace
d'entraînement et un espace de prédiction.

## Vue d'ensemble

```
Navigateur (React, port 5173)
      │  /api/v1/*  (proxy Vite, relayé tel quel)
      ▼
FastAPI (port 8000)
  main.py        routes HTTP, validation des requêtes
  jobs.py        entraînements en arrière-plan, état enregistré dans storage/jobs/
  worker.py      processus de calcul séparés (2, réutilisés) : tués net à l'annulation, puis remplacés
  trainer.py     Pipeline sklearn, métriques, recherche d'hyperparamètres, prédiction
  registry.py    catalogue des algorithmes, paramètres, espaces de recherche
  validation.py  contrôle des lignes envoyées à la prédiction
  dsmerge.py     fusion de deux datasets par horodatage (pandas.merge_asof) en un nouveau dataset
  storage.py     lecture/écriture des datasets et des modèles sur disque ; CSV lus par morceaux ; classeurs
                 Excel convertis en CSV à l'import (openpyxl) ; cache des
                 modèles chargés (8 au plus, MLHUB_MODEL_CACHE=0 pour le couper) ; copies figées des
                 datasets d'entraînement (datasets/.versions, une par empreinte SHA-256)
  crossval.py    comparaison de modèles par validation croisée (mêmes découpes pour tous)
  dates.py       détection et lecture des dates, découpage en année / mois / jour de la semaine
  transfer.py    export / import d'un modèle en zip (contrôle de l'archive et de la fiche)
  leakage.py     repérage des fuites de données (chaque colonne seule)
  threshold.py   seuil de décision (choix sur l'entraînement, hors découpe)
  explain.py     explication d'une prédiction (contributions de Shapley)
  drift.py       répartition des colonnes à l'entraînement et alerte de dérive
  textcols.py    texte libre lu en mots-clés (TF-IDF)
  history.py     historique des performances des versions d'un modèle
  rare.py        catégories très rares, signalées avant l'entraînement
  autoselect.py  choix automatique de l'algorithme par validation croisée
  ensemble.py    modèles ensemblistes (vote ou moyenne de plusieurs Pipelines)
  schedules.py   réentraînements planifiés (fil du serveur, réservation en base avant chaque passage)
  driftwatch.py  alertes de dérive sur les lignes prédites (lots et fenêtre glissante en mémoire)
  external.py    import d'un modèle scikit-learn entraîné ailleurs (fiche construite sur un dataset)
  abtest.py      tests A/B : répartition des appels de l'API simple, compteurs par version, retours
  ratelimit.py   limite de requêtes par minute et par clé d'API (fenêtre glissante en mémoire)
  comments.py    commentaires d'équipe sur les versions
  notify.py      webhooks : envois signés en arrière-plan à la fin des entraînements et des alertes
  report.py      rapport imprimable d'une version (HTML, graphiques en SVG)
  plots.py       données des graphiques de performance (ROC, précision / rappel, prédit / réel, erreurs)
  auth.py        comptes, rôles, jetons de connexion (JWT) et clés d'API, si MLHUB_AUTH est activé
  manage.py      comptes en ligne de commande (premier administrateur, mot de passe oublié)
  audit.py       journal d'activité (middleware : qui a fait quoi, quand)
  examples.py    exemples JavaScript / Python ajoutés à la documentation interactive (OpenAPI)
  realtime.py    temps réel d'un robot : WebSocket (/api/v1/realtime/ws), pont MQTT (paho-mqtt, fil réseau
                 de paho), dernières valeurs en mémoire, écriture des mesures en base par lots (fil à part),
                 prédiction à la volée, commandes
  db.py          base de données (SQLAlchemy) : fiches, numérotation, version promue, jobs ;
                 PostgreSQL si DATABASE_URL, sinon SQLite (storage/mlhub.db) ; import des fichiers d'avant
      ▼
base de données (référence)        tables model_names (compteur, version promue), model_versions (fiches),
                                   jobs (200 derniers), users, api_keys, app_settings, audit_log, robot_samples (mesures des
                                   robots), schema_info
storage/
  datasets/<id>.csv
  models/<nom>/v<N>/model.joblib   Pipeline complet (préprocessing + modèle)
  models/<nom>/v<N>/card.json      copie de la fiche
  models/<nom>/.next_version       copie du compteur
  models/<nom>/.promoted           copie de la version promue (absent : aucune)
  jobs/<id>.json                   copie de l'état des jobs
  mlhub.db                         base SQLite (seulement sans DATABASE_URL)
```

La base est la référence ; les copies en fichiers sont réécrites à chaque changement (export zip, lecture à
la main, sauvegarde lisible). Au premier accès à une base, les fichiers déjà présents (installation d'avant la
base) y sont recopiés : fiches, compteurs, version promue, jobs. Cet import ne modifie aucun fichier et ne
recopie jamais deux fois la même version ou le même job. Une modification faite à la main dans un `card.json`
n'est plus prise en compte : la fiche vient de la base.

Le dossier `storage/` peut être remplacé par un autre avec la variable d'environnement `MLHUB_STORAGE`
(par exemple pour faire des essais sans toucher aux vrais modèles).
`MLHUB_MODEL_CACHE` fixe le nombre de modèles gardés en mémoire pour prédire (8 par défaut, 0 pour aucun).

### Performances

- **Un seul processus uvicorn.** Jobs en cours, compteurs de débit, tests A/B, fenêtres de dérive et caches
  vivent dans la mémoire du processus : ne pas lancer `--workers 2` (ni deux backends sur la même base).
- **La boucle asyncio ne calcule jamais.** Les routes qui reçoivent un fichier sont de simples `def` (exécutées
  dans un fil) et le journal d'activité écrit en base hors de la boucle : un gros import ne bloque pas les
  autres requêtes.
- **Caches** (`storage.py`) : fiches, liste des versions et version promue (oubliés à chaque écriture qui les
  touche : une prédiction ne fait plus de requête SQL pour sa fiche) ; modèles chargés (`MLHUB_MODEL_CACHE`,
  `MLHUB_MODEL_CACHE_MB`, un seul chargement à la fois par fichier) ; datasets déjà lus
  (`MLHUB_DATASET_CACHE_MB`, relus si le fichier change).
- **Entraînement** : le processus de calcul relit la copie figée du dataset (`datasets/.versions`) ; le
  serveur ne garde pas le tableau pendant l'attente. `MLHUB_MAX_QUEUED` borne la file.
- **Index** : déclarés dans `db.py` ; `ensure_indexes` ajoute à chaque démarrage ceux qui manquent à une base
  existante (`create_all` ne les crée que sur une table neuve).
- **Limites** : taille des fichiers (`MLHUB_MAX_UPLOAD_MB`), lignes à prédire, échecs de connexion
  (`MLHUB_LOGIN_RATE_LIMIT` par adresse, `MLHUB_LOGIN_USER_RATE_LIMIT` par nom). Derrière nginx, uvicorn lit
  l'adresse du client dans `X-Forwarded-For` (`--proxy-headers`), pour le journal et la limite par adresse :
  nginx remplace cet en-tête (le client ne peut pas le choisir) et uvicorn ne le croit que venant des
  réseaux privés (`FORWARDED_ALLOW_IPS`, `backend/Dockerfile`).
- **Mode public** (`MLHUB_PUBLIC=1`, `security.py`, déploiement `docker-compose.vps.yml`) : démarrage refusé
  sans authentification ni secret des jetons, import de modèles fermé, documentation interactive masquée,
  webhooks vers des adresses internes refusés, pas de CORS. Voir deploiement-vps.md.

En conteneurs (`compose.yaml`, voir containers.md) : le backend tourne dans `backend/Dockerfile` avec
`storage/` monté sur `/data` ; l'interface est construite puis servie par nginx (`frontend/Dockerfile`,
`frontend/nginx/default.conf.template`), qui relaie `/api/...` tel quel vers le backend comme le proxy de Vite en développement. Le backend sert toutes
ses routes sous `/api/v1` (documentation OpenAPI : `/api/v1/docs`) ; les anciennes adresses sont redirigées (`308`).

Le client Python `clients/python` (paquet `mlhub-client`, bibliothèque standard seulement) appelle ces routes
depuis d'autres programmes ; il n'est pas importé par le backend (testé par `backend/tests/test_client_sdk.py`).

## Flux d'un entraînement

1. Le front envoie `POST /api/v1/train`. Le backend charge le dataset et **valide tout de suite** (cible, type de
   problème, exclusions, paramètres, pondération, recherche). Une erreur renvoie un `400` immédiat.
2. Si tout est valide, un job est créé (`202` + `job_id`). Le front interroge `GET /api/v1/jobs/{id}` chaque seconde.
3. Dans le job : exclusion automatique des colonnes inutiles → découpage train/test (20 % par défaut,
   stratifié en classification ; ou chronologique : les lignes les plus récentes en test) → recherche d'hyperparamètres éventuelle (aléatoire ou Optuna,
   validation croisée sur le jeu d'entraînement uniquement ; Optuna envoie son avancement au job, champ `progress`) → entraînement final → métriques sur le jeu de test.
4. Le `Pipeline` et la fiche sont écrits dans `storage/models/<nom>/v<N>/`.

## Le Pipeline

Imputation (médiane / valeur la plus fréquente) → normalisation des nombres, one-hot des catégories
(catégories inconnues ignorées), et pour chaque colonne de dates : année, mois et jour de la semaine
(`dates.DateParts`), traités ensuite comme des nombres → modèle. La date reste une seule colonne pour
l'utilisateur ; c'est le Pipeline qui la découpe. Il est sauvegardé d'un bloc : l'entraînement et la
prédiction appliquent donc exactement le même préprocessing.

## Choix de conception

- **Registre déclaratif** (`registry.py`) : ajouter un algorithme = ajouter une entrée ; le formulaire du
  front se génère à partir de cette description.
- **La fiche est la référence** d'un modèle : colonnes attendues et leurs types, plages vues à l'entraînement,
  paramètres, métriques. Le formulaire de prédiction et la validation s'appuient dessus. Elle est stockée en
  base (table `model_versions`), avec une copie `card.json` à côté de `model.joblib`.
- **Base de données légère** : SQLite par défaut (un fichier, rien à installer), PostgreSQL dans les conteneurs
  (`DATABASE_URL`). Elle porte aussi les comptes et les clés d'API (tables `users`, `api_keys`). Les modèles
  et datasets restent des fichiers.
- **Authentification facultative** (`auth.py`) : éteinte par défaut (`MLHUB_AUTH`), pour garder l'usage local
  sans friction. Activée, chaque route déclare le droit qu'elle exige (`predict`, `train` ou `admin`, via une
  dépendance FastAPI) et un test vérifie qu'aucune n'est oubliée. Jetons JWT signés sans dépendance externe
  (HMAC-SHA256 de la bibliothèque standard), mots de passe en scrypt ; rôle et état relus en base à chaque
  appel. Les comptes se gèrent dans l'interface (page Utilisateurs) ou avec `manage.py`.
- **Versions immuables** : chaque entraînement crée une nouvelle version ; les numéros ne sont jamais réutilisés,
  grâce au compteur de chaque nom (table `model_names`, copie `.next_version`), conservé quand des versions (même toutes) sont
  supprimées. Pour un modèle antérieur au compteur, la numérotation repart du plus grand numéro présent.
- **Jeu de test jamais utilisé pour choisir** : la recherche d'hyperparamètres ne voit que le jeu d'entraînement.

## Limites connues

- Les jobs survivent à un redémarrage, mais un entraînement en cours est perdu (marqué « interrompu ») : il faut
  le relancer (bouton « Relancer »), il repart de zéro.
- Entraînements et validations croisées tournent dans 2 processus de calcul (`worker.py`), démarrés au
  premier job puis réutilisés. Le premier job après le démarrage du serveur prend donc quelques secondes de
  plus (chargement de Python et scikit-learn). Le jeu de données est copié vers le processus à chaque job :
  sur un très gros fichier, cela coûte un peu de mémoire et de temps. Le modèle est enregistré par le serveur,
  jamais par le processus de calcul. `MLHUB_INPROCESS=1` revient au calcul dans le serveur (annulation au
  prochain point de contrôle seulement) : c'est ce qu'utilisent les tests, sauf `test_worker.py`.
- Découpage aléatoire par défaut : pour des données qui évoluent dans le temps, il faut cocher le découpage
  chronologique, sinon le modèle « voit le futur » et son score est trop optimiste. Ce n'est pas un vrai
  modèle de séries temporelles (pas de valeurs décalées, de tendance ni de saisonnalité explicites).
- Le texte libre n'est lu qu'en mots isolés (TF-IDF, 500 mots au plus par colonne) : ni ordre des mots, ni
  synonymes, ni négation (« pas satisfait » contient « satisfait »). Les dates sont réduites à année / mois / jour de la semaine :
  ni jour du mois, ni heure, ni écart entre deux dates, ni jours fériés.
- Le repérage des fuites teste chaque colonne seule : une fuite répartie sur plusieurs colonnes, ou cachée
  dans du texte libre, lui échappe.
- CSV chargé entièrement en mémoire ; KNN et SVM deviennent lents au-delà de quelques dizaines de milliers de lignes.
- `joblib` repose sur `pickle` : ne jamais charger un `.joblib` de source inconnue. L'import de zip exige une
  confirmation explicite, contrôle l'archive et la fiche avant de charger le modèle, mais ne peut pas détecter
  un fichier piégé.
- Aucune authentification : l'application est conçue pour un usage local.
