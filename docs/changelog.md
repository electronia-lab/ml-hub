# Journal des changements

## Reprise (décembre 2026)
- **Tableau de bord Optuna en conteneur** : service facultatif `optuna-dashboard` dans `compose.yaml` (profil
  `optuna` : `podman compose --profile optuna up -d`, puis http://127.0.0.1:8081, port `MLHUB_OPTUNA_PORT`),
  relié à la base PostgreSQL de ML Hub. Avec `MLHUB_OPTUNA_STORE=1`, chaque recherche Optuna est gardée en
  base (tables propres à Optuna ; sans conteneur, fichier `optuna.db` du stockage) au lieu de rester en
  mémoire ; si ce stockage est injoignable, la recherche se fait quand même, en mémoire. Désactivé par défaut.
- **Fusion de datasets par horodatage** : formulaire « Fusionner par timestamp » au-dessus de la liste des
  datasets (page Modèles) et route `POST /api/v1/datasets/merge`. Chaque ligne du dataset de référence reçoit la
  ligne de l'autre dataset la plus proche dans le temps (`pandas.merge_asof`, tolérance de 5 ms par défaut, sens
  `nearest`, `backward` ou `forward`) ; colonnes de temps devinées ou choisies (nombres en s ou ms, ou dates),
  colonnes communes suffixées `_x` / `_y`. Le résultat est un nouveau dataset, aussitôt disponible dans
  Entraîner ; refus explicite si les plages de temps ne se chevauchent pas. Module `dsmerge.py`. Pensé pour les
  flux séparés d'un robot (IMU et articulations).
- **Essais locaux dans les conditions du NAS** : nouveau modèle `.env.example` (à copier en `.env` pour
  `compose.yaml`) avec les mêmes clés et valeurs que `.env.nas.example` (connexion obligatoire, caches réduits,
  temps réel) ; seuls diffèrent les emplacements, l'écoute et le mot de passe de la base. `compose.yaml`
  transmet désormais au backend toutes les variables de `docker-compose.nas.yml` (`TZ`, `MLHUB_JWT_HOURS`,
  caches, limites, planificateur, dérive, journal, débit) et propose en commentaire les plafonds `mem_limit` et
  `cpus` du NAS. `MLHUB_MQTT_TLS`, `MLHUB_MQTT_CLIENT_ID` et `MLHUB_REALTIME_STORE` ajoutées aux modèles.
- **Temps réel pour la robotique** : un robot envoie ses mesures (JSON ou trames binaires float32) par
  WebSocket (`/api/v1/realtime/ws?device=…`, clé d'API dans l'en-tête ou l'adresse) ou par MQTT (pont vers un
  broker du réseau local : `MLHUB_MQTT_HOST`, topics `<préfixe>/<robot>/sensors/<flux>`, `…/bin/<flux>`,
  `…/predict`), et demande des prédictions à la volée à la version promue d'un modèle (mêmes contrôles et
  surveillance de la dérive que l'API). Mesures écrites en base par lots (table `robot_samples`,
  `SCHEMA_VERSION` 11, `MLHUB_REALTIME_STORE`, `MLHUB_REALTIME_DAYS`) et transformables en dataset. Commandes
  vers le robot (WebSocket et topic `…/cmd`). Page **Robotique › Temps réel** (robots en ligne, état du pont
  MQTT, dernières valeurs et courbes, prédictions, création de dataset, envoi de commandes). Module
  `realtime.py`, routes `/api/v1/realtime/...`, guide `docs/realtime.md`. nginx et Vite relaient le WebSocket.
  Dépendance ajoutée : `paho-mqtt`. Partie éteinte par défaut (`MLHUB_ROBOTICS=1` pour l'activer) : sans
  elle, ML Hub reste inchangé.
- **Déploiement sur un VPS exposé sur Internet** : `docker-compose.vps.yml`, `.env.vps.example`,
  `deploy/vps/` et guide [deploiement-vps.md](deploiement-vps.md). HTTPS par Caddy (certificat Let's Encrypt
  automatique, HSTS, redirection HTTP) ; seul Caddy publie des ports ; backend, base et nginx sur un réseau
  interne sans accès à Internet ; backend sans privilèges (compte `10001`, système de fichiers en lecture
  seule, aucune capacité, mémoire et processeur plafonnés) ; journal d'accès JSON et filtre fail2ban.
  Nouveau mode `MLHUB_PUBLIC=1` (`backend/security.py`) : démarrage refusé sans `MLHUB_AUTH=1` ni
  `MLHUB_JWT_SECRET` de 32 caractères, import de modèles pickle fermé (`MLHUB_ALLOW_IMPORT`, `403`),
  documentation interactive masquée (`MLHUB_DOCS`), webhooks vers des adresses privées, locales ou de
  métadonnées refusés et redirections non suivies (`MLHUB_WEBHOOK_ALLOW_PRIVATE`), aucune origine CORS
  (`MLHUB_CORS_ORIGINS`). Hors de ce mode, le comportement est inchangé.
- **Sécurité (tous déploiements)** : l'adresse du client ne peut plus être falsifiée par `X-Forwarded-For`
  (nginx remplace l'en-tête, uvicorn ne le croit que venant des réseaux privés au lieu de `*`) ; la limite
  d'échecs de connexion par nom est 5 fois plus haute que celle par adresse (`MLHUB_LOGIN_USER_RATE_LIMIT`),
  si bien qu'une seule adresse ne peut plus bloquer le compte de quelqu'un d'autre ; nom du premier
  administrateur réglable (`MLHUB_ADMIN_USER`) ; nginx ajoute CSP, `X-Frame-Options`, `nosniff`,
  `Referrer-Policy`, masque sa version et limite le débit par adresse (réglages `NGINX_*`) ; lecture des
  classeurs Excel protégée contre les fichiers XML malveillants (dépendance ajoutée : `defusedxml`).
- **Optimisation des hyperparamètres avec Optuna** : bouton « Optimiser les paramètres » dans Entraîner
  (`search.method: "optuna"`, 10 à 200 essais, 50 par défaut) ; recherche bayésienne (TPE, graine fixe) par
  validation croisée sur l'entraînement, intervalles par algorithme dans `registry.OPTUNA_SPACES`. Les
  paramètres du formulaire servent de point de départ et sont gardés si aucun essai ne fait mieux. Progression
  en direct (champ `progress` de `GET /api/v1/jobs/{job_id}`, transmis par le processus de calcul) ; la fiche
  et le rapport donnent le nombre d'essais, le score de départ, le meilleur score et le gain (R² en
  régression). La recherche aléatoire reste disponible (défaut de l'API). Dépendance ajoutée : `optuna`.
- **Performances et robustesse du backend** : le journal d'activité n'écrit plus en base dans la boucle
  asyncio ; les routes d'envoi de fichiers (`/datasets`, `/datasets/excel-sheets`, `/predict-csv`,
  `/models/import`, `/models/import-external`) ne bloquent plus le serveur ; limites de taille
  (`MLHUB_MAX_UPLOAD_MB`, `413`), de lignes (10 000 en JSON, `MLHUB_MAX_PREDICT_ROWS` en fichier), de file
  d'attente (`MLHUB_MAX_QUEUED`, `429`) et d'échecs de connexion (`MLHUB_LOGIN_RATE_LIMIT`, `429`). Caches des
  fiches et de la version promue (plus de requête SQL par prédiction pour la fiche), des datasets lus
  (`MLHUB_DATASET_CACHE_MB`) ; cache des modèles borné aussi en taille (`MLHUB_MODEL_CACHE_MB`) et sans
  chargement en double. Validation des catégories en ensemble, prédiction de fichier sans allers-retours JSON,
  processus de calcul qui relit la copie figée du dataset. Index ajoutés (tests A/B, journal, alertes, commentaires),
  créés aussi sur les bases existantes (schéma 10). Historique et liste des comptes en une requête.
  Pool PostgreSQL réglable (`MLHUB_DB_POOL`). uvicorn lit `X-Forwarded-For` derrière nginx. Tests : les copies
  figées des datasets restent dans le dossier temporaire du test.
- **Interface « Console »** : nouveau thème clair et dense (accent bleu, orange pour la dérive, chiffres
  en police à chasse fixe, angles réduits) ; barre supérieure (compte, déconnexion) et navigation groupée
  en Pilotage, Modèles et Administration. Bouton « Mode sombre / Mode clair » dans la barre : choix
  mémorisé dans le navigateur (`localStorage`, clé `mlhub_theme`), sinon thème du système. Module
  `frontend/src/theme.js` ; aucune route ni dépendance ajoutée.
- **Modèles entraînés ailleurs** : import d'un Pipeline scikit-learn `.joblib`/`.pkl` (administrateurs,
  confirmation de confiance obligatoire) évalué sur un dataset choisi ; fiche construite à partir de ce
  dataset (`algorithm` : `external`) ; ni réentraînement ni planification. Module `external.py`, route
  `POST /api/v1/models/import-external`.
- **Tests A/B** : une part des appels de l'API simple va à une version candidate (`ab_key` pour une
  affectation stable), compteurs par version (appels, temps, réponses), retours des vraies valeurs pour
  comparer la justesse, arrêt avec ou sans promotion depuis la fiche. Table `ab_tests` (`SCHEMA_VERSION` 9),
  module `abtest.py`, routes `/api/v1/models/{name}/ab-tests` et `/api/v1/ab-tests/{id}`.
- **Versions des datasets** : chaque entraînement garde le fichier exact qui l'a nourri
  (`datasets/.versions/<sha256>.csv`, lien physique si possible) et son empreinte dans la fiche
  (`dataset_sha256`) ; téléchargement et réimport depuis la fiche, même après suppression du dataset ;
  copies effacées quand plus aucune version ne les cite. Routes `/api/v1/models/{name}/{version}/dataset`.
- **Limitation du débit de l'API** : `MLHUB_RATE_LIMIT` requêtes par minute et par clé d'API (1000 par
  défaut), `429` avec `Retry-After` au-delà ; usage de la dernière minute affiché avec chaque clé (« Mon
  compte », « Utilisateurs ») ; refus notés dans le journal d'activité (un par minute). Module `ratelimit.py`.
- **Commentaires sur les versions** : notes d'équipe dans la fiche (auteur, date ; suppression par l'auteur
  ou un administrateur). Table `model_comments` (`SCHEMA_VERSION` 8), module `comments.py`, routes
  `/api/v1/models/{name}/comments`, `/api/v1/models/{name}/{version}/comments`, `/api/v1/comments/{id}`.
- **Tableau de bord** : nouvelle page pour tous les rôles, une ligne par modèle (score de la version par
  défaut et écart avec la précédente, courbe des versions, dernier entraînement, dérive non vue, prochain
  réentraînement planifié), modèles à surveiller en tête. Construit côté navigateur à partir des routes
  existantes (`/models`, `/drift-alerts`, `/schedules`).
- **Explication des lignes d'un fichier** : dans « Prédire », chaque ligne de l'aperçu d'un CSV prédit a un
  bouton « Pourquoi ? » qui affiche la part de chaque colonne (valeurs de Shapley, comme pour la saisie
  manuelle). Pas de nouvelle dépendance : le calcul existant (`explain.py`) est exact jusqu'à 12 colonnes.
- **Webhooks** : page « Webhooks » (administrateurs) pour faire appeler une adresse à la fin de chaque
  entraînement (réussi, en échec ou annulé) et à chaque alerte de dérive ; corps JSON signé (HMAC-SHA256,
  en-tête `X-MLHub-Signature`), bouton « Tester », dernier résultat affiché, échecs notés dans le journal
  d'activité. Table `webhooks` (`SCHEMA_VERSION` 7), module `notify.py`, routes `/api/v1/webhooks`.
- **Alertes de dérive** : chaque prédiction est comparée aux données d'entraînement (lots de 30 lignes et plus,
  et cumul des petites prédictions par fenêtre de 500 lignes). Une dérive forte crée une alerte, affichée dans
  la fiche (badge « dérive » dans la liste, « Marquer comme vues ») et notée `drift_alert` dans le journal
  d'activité. Table `drift_alerts` (`SCHEMA_VERSION` 6), module `driftwatch.py`, `MLHUB_DRIFT_ALERT`, routes
  `/api/v1/drift-alerts` et `/api/v1/models/{name}/drift-alerts`.
- **Réentraînement planifié** : dans la fiche, « Planifier un réentraînement… » relance le modèle tous les N jours
  à une heure donnée (fuseau du navigateur), sur un dataset fixe ou sur le plus récent import du même fichier
  (passage sauté s'il n'y a rien de neuf). Réglages de la version promue, job ordinaire, noté dans le journal
  d'activité. Table `schedules` (`SCHEMA_VERSION` 5), module `schedules.py` (fil vérifiant les échéances toutes
  les 30 s, `MLHUB_SCHEDULER=0` pour le couper), routes `/api/v1/schedules` et `/api/v1/models/{name}/schedules`.
- **Comparer deux versions côte à côte** : bouton « Comparer avec… » dans la fiche (et lien « comparer » sur
  chaque ligne de l'historique des versions). Mesures des deux versions avec l'écart (▲ mieux, ▼ moins bien),
  F1 par classe, courbes ROC et précision / rappel superposées (une classe à la fois), matrices de confusion ou
  graphiques de régression des deux versions. Avertissement si les jeux de test diffèrent. Interface seulement
  (`SideBySide.jsx`), à partir des fiches.
- **Exemples d'intégration dans la documentation interactive** : `GET /api/v1/models`, `POST /api/v1/train`
  (avec le suivi du job) et `POST /api/v1/predict/{name}` affichent dans `/api/v1/docs` des exemples prêts à
  copier en JavaScript (fetch) et en Python (requests), avec la clé d'API (aussi en onglets dans
  `/api/v1/redoc`, `x-codeSamples`). Module `examples.py`.
- **Client Python** `mlhub-client` (`clients/python`, installable avec `pip`, sans dépendance) : lister les
  modèles, importer des données, entraîner (attente du job), prédire ; clé d'API ou connexion, erreurs de
  l'API en `MLHubError`. Testé contre un vrai serveur (`tests/test_client_sdk.py`).
- **Modèles ensemblistes** : « Créer un ensemble… » dans la fiche combine cette version avec d'autres versions
  entraînées sur les mêmes données et / ou d'autres algorithmes (préselection : les mieux classés de la
  sélection automatique). Vote souple (moyenne des probabilités) en classification, moyenne en régression.
  L'ensemble est une version comme les autres (prédiction, graphiques, export, rapport, réentraînement,
  validation croisée). Route `POST /api/v1/ensembles`, algorithme `ensemble` (module `ensemble.py`), champ
  `ensemble` de la fiche.
- **Export des graphiques** : bouton « Télécharger (PNG) » sous la matrice de confusion et sous chaque
  courbe de la fiche (ROC, précision / rappel, prédit contre réel, répartition des erreurs). L'image, produite
  dans le navigateur à double résolution (`frontend/src/exportPng.js`), porte le titre du graphique, le modèle
  et la version, et la légende des classes ; nom de fichier `<modèle>-v<version>-<graphique>.png`.
- **Journal d'activité** : chaque action (entraînement, modèle enregistré, prédiction, suppression, export,
  import, comptes, clés, connexions réussies ou refusées, accès refusés) est notée avec le compte, la date, la
  cible et le résultat (table `audit_log`, `SCHEMA_VERSION` 4, module `audit.py`). Page « Activité » pour les
  administrateurs, avec filtres ; route `GET /api/v1/audit`. Conservation `MLHUB_AUDIT_DAYS` (365 jours).
- **Graphiques de performance** dans la fiche et le rapport imprimable : matrice de confusion en couleurs (part
  de chaque vraie classe), mesures par classe en barres, courbes ROC et précision / rappel (une par classe), et
  en régression valeurs prédites contre réelles et répartition des erreurs. Survol pour lire les valeurs.
  Données calculées sur le jeu de test à l'entraînement (champ `plots`, module `plots.py`) ; les versions
  antérieures gardent la matrice et les barres, les courbes demandent un réentraînement.
- **Comptes et rôles** : connexion par nom et mot de passe (jeton JWT, `POST /api/v1/auth/login`), rôles
  `admin`, `data_analyst` (données, entraînement, gestion des modèles, prédiction) et `lecteur` (consulter et
  prédire) appliqués à chaque route quand `MLHUB_AUTH` est activé ; l'import de modèles est réservé aux
  administrateurs (pickle). Page « Utilisateurs » pour les administrateurs, changement de mot de passe dans
  « Mon compte », menus et boutons masqués selon le rôle. Table `app_settings` (`SCHEMA_VERSION` 3).
  Premier administrateur `admin` créé au démarrage, avec `MLHUB_ADMIN_PASSWORD` ou un mot de passe aléatoire
  écrit une seule fois dans le journal ; `manage.py set-password`.
  Auteur noté : `meta.user` des jobs et `created_by` de la fiche (affichés dans Modèles). Clé d'API générée
  sans rien saisir (nom facultatif, « clé du <date> » par défaut). Contrôle de santé du conteneur sur
  `/api/v1/auth/status` (ouverte même avec `MLHUB_AUTH`).
- **Clés d'API** : interrupteur `MLHUB_AUTH` (éteint par défaut). Activé, chaque appel doit porter la clé
  d'un compte dans l'en-tête `X-API-Key`. Tables `users` et `api_keys` dans la base (`SCHEMA_VERSION` 2,
  ajoutées sans toucher aux autres). Premier compte avec `python manage.py create-user`. Dans l'interface :
  écran de connexion par clé, page du compte (créer, révoquer ses clés).
- **API v1** : toutes les routes passent sous `/api/v1/...` ; documentation interactive OpenAPI sur
  `/api/v1/docs`. L'API simple devient `GET /api/v1/models/{name}` et `POST /api/v1/predict/{name}`. Les
  anciennes adresses (sans préfixe, ou `/v1/...`) sont redirigées en `308`. Vite et nginx relaient désormais
  `/api/...` tel quel, sans retirer le préfixe.
- **Base de données** : fiches, numéros de version, version promue et jobs passent en base (SQLite par
  défaut, PostgreSQL avec `DATABASE_URL`, service `db` dans `compose.yaml`). Les fichiers restent écrits en
  copie ; ceux d'une installation existante sont importés au premier démarrage, sans être modifiés. Nouvelles
  dépendances : `sqlalchemy`, `psycopg`.
- **Conteneurs (Podman / Docker)** : `compose.yaml`, `backend/Dockerfile`, `frontend/Dockerfile` (nginx) ;
  `storage\` monté en volume ; versions figées dans `backend/requirements.lock`. Voir `containers.md`.
- **Catégories très rares** : signalées dans Entraîner avant de lancer (moins de 5 lignes pour une colonne,
  moins de 10 pour une classe à prédire), avec des pistes. Champ `rare` de `GET /datasets/{ds_id}`. Rien n'est
  bloqué ni modifié.
- **Historique des versions** : courbe et tableau des performances de chaque version d'un modèle, avec la
  meilleure marquée et un avertissement quand les versions ne sont pas notées sur le même jeu de test
  (`GET /models/{name}/history`).
- **Import Excel** : un classeur `.xlsx` s'importe directement (Entraîner et Prédire), avec choix de la
  feuille s'il en a plusieurs. Nouvelle route `POST /datasets/excel-sheets`. Nouvelle dépendance : `openpyxl`.
- **Correction (jobs)** : l'état d'un job était affiché avant d'être écrit sur le disque. Un redémarrage à
  cet instant précis faisait passer un job terminé pour interrompu (cause de l'échec rare d'un test).
  Désormais chaque état est écrit puis affiché, et les écritures d'un même job ne se croisent plus.
- **Modèles gardés en mémoire** : les 8 derniers modèles utilisés pour prédire, expliquer ou via l'API ne sont
  plus relus du disque à chaque appel. Un fichier modifié est relu ; suppression et renommage vident le cache.
  `MLHUB_MODEL_CACHE` règle la taille (0 : pas de cache).
- **Gros CSV lus par morceaux** : envoi copié sur le disque par morceaux, lecture par blocs de 100 000 lignes
  avec le moteur C. Sur 1 million de lignes (33 Mo) : 3,7 s au lieu de 6,5 s, 190 Mo de mémoire au lieu
  de 535. Même résultat qu'avant sur tous les fichiers essayés.
- **Régression logistique prête pour scikit-learn 1.14** : `C` est passé au modèle sous la forme
  `alpha = 1/C` (plus d'avertissement de dépréciation) ; formulaire, recherche et fiches inchangés.
- **Texte libre en mots-clés** : une colonne de texte libre reste écartée par défaut ; cochée dans Entraîner
  (`text_columns`), elle est lue en mots-clés (TF-IDF). Type `text` dans la fiche.
- **API simple** : `GET /v1/models/{name}` (colonnes attendues, exemple prêt à l'emploi) et
  `POST /v1/predict/{name}` (version promue, sinon la plus récente) ; commande à copier dans Modèles.
- **Rapport imprimable** : bouton « Rapport » dans Modèles, page à imprimer ou enregistrer en PDF
  (`GET /models/{name}/{version}/report`), avec les limites du modèle en clair.
- **Réentraîner sur de nouvelles données** : bouton « Réentraîner… » dans Modèles, nouvelle version avec les
  mêmes réglages (`POST /models/{name}/{version}/retrain`, champ `retrained_from`).
- **Version promue** : bouton « Promouvoir » dans Modèles ; Prédire propose cette version par défaut
  (`POST /models/{name}/{version}/promote`, `POST /models/{name}/unpromote`, champ `promoted`).
- **Choix automatique de l'algorithme** (`algorithm: "auto"`) : plusieurs algorithmes comparés par validation
  croisée sur la partie entraînement, le meilleur est gardé ; classement dans la fiche (`auto_selection`).
- **Annulation immédiate** : entraînements et validations croisées tournent dans des processus de calcul
  séparés (`worker.py`), tués net à l'annulation. Un calcul qui plante (mémoire épuisée) n'arrête plus le
  serveur : le job passe en erreur avec un message clair.
- **Nouvel algorithme `hist_gradient_boosting`** (gradient boosting rapide par histogrammes) : environ 20 fois
  plus rapide sur 100 000 lignes, garde les vides comme une information, pondération et recherche disponibles.
- **Alerte de dérive** : la fiche garde la répartition de chaque colonne (`distribution`) ; `POST
  /predict-csv` renvoie `drift` (PSI par colonne) ; encadré des colonnes qui ont changé dans Prédire. Les avertissements ligne par ligne d'un CSV sont repliés
  au-delà de 10.
- **Expliquer une prédiction** : `POST /explain/{name}/{version}`, part de chaque colonne par rapport à un cas
  type (valeurs de Shapley), affichée sous le résultat de Prédire.
- Avertissement « hors de la plage » de la prédiction : nombres écrits à la française (9,41).
- **Seuil de décision réglable** (deux classes) : champ `threshold` de `POST /train` (F1, rappel minimum,
  coûts ou valeur fixée), choisi par validation croisée sur l'entraînement ; courbe précision / rappel dans la
  fiche ; `target_classes` dans `GET /datasets/{id}` ; seuil gardé à l'export et dans la validation croisée.
- **Repérage des fuites de données** : `POST /datasets/{id}/leak-check`, colonnes suspectes signalées dans
  Entraîner, champ `leakage` de la fiche rappelé dans Modèles. Calculé sur la partie entraînement seulement.
- **Relancer / annuler** : bouton « Relancer » pour un job interrompu ou annulé (`POST /jobs/{id}/retry`),
  bouton « Annuler » pendant un entraînement ou une validation croisée (`POST /jobs/{id}/cancel`, statut
  `cancelled`, rien n'est enregistré).
- **Ménage depuis l'interface** : supprimer toutes les versions d'un modèle (`DELETE /models/{name}`), liste
  des datasets avec suppression dans la page Modèles, effacement de l'historique des jobs (`DELETE /jobs`).
- **Jobs conservés au redémarrage** (`storage/jobs/`), jobs coupés marqués « interrompus » ; liste des derniers
  entraînements dans la page Entraîner ; le suivi d'un entraînement résiste à une coupure courte du serveur.
- **Découpage chronologique** optionnel (`split` dans `POST /train`), recherche et validation croisée qui
  respectent l'ordre du temps.
- AUC indéfinie (une seule classe en test) : `null` au lieu d'une valeur NaN qui rendait la fiche illisible.
- **Numéros de version jamais réutilisés**, même après suppression de la dernière version (compteur `.next_version`).
- **Dates** transformées en année / mois / jour de la semaine au lieu d'être écartées (type `date` dans la fiche,
  validation des dates à la prédiction). Les modèles déjà entraînés ne changent pas.
- **Comparaison par validation croisée** dans l'onglet Comparer (route `POST /compare/cv`, en arrière-plan).
- **Export / import d'un modèle en zip** (`model.joblib` + `card.json`), avec contrôle de l'archive, de la fiche
  et confirmation obligatoire du risque lié à pickle.
- **Importance des variables** sur la fiche du modèle (permutation sur le jeu de test, champ `feature_importance`).
- Front vérifié dans le navigateur : la page ne déborde plus en largeur, la fiche du modèle qui vient d'être
  entraîné s'ouvre, métriques en français (« Accuracy équilibrée », « AUC »…) et nombres au format français.
- Prédiction manuelle : la virgule décimale est acceptée dans les champs, un champ laissé vide est remplacé
  (avec un avertissement) au lieu de bloquer avec « Colonnes manquantes ».
- Un même fichier CSV peut être réimporté juste après l'avoir corrigé.
- Noms de modèles et de datasets : les accents sont translittérés (« Modèle été » → `modele-ete`) au lieu d'être supprimés.
- Cible texte avec trop de valeurs distinctes : message « ressemble à un identifiant » au lieu de proposer la régression.
- SVM en classification : `SVC(probability=True)`, déprécié, est remplacé par `CalibratedClassifierCV(SVC(), ensemble=False)`.
- `MLHUB_STORAGE` : variable d'environnement pour utiliser un autre dossier de stockage.

## Version précédente
- Pondération des classes pour les cibles déséquilibrées.
- Recherche automatique d'hyperparamètres par validation croisée.
- Fiche enrichie : accuracy équilibrée, résultats par classe, détail de la recherche.
- Onglet Comparer : accuracy équilibrée ajoutée.
- Documentation (`docs/`) et tests qui vérifient qu'elle reste à jour.

## Précédemment
- Suppression et renommage de modèles, suppression de datasets, choix manuel des colonnes à exclure.
- Onglet Comparer, AUC, temps d'entraînement, exclusion automatique des dates.
- Entraînement en arrière-plan, validation des prédictions, lecture robuste des CSV (encodage, `;`, virgule décimale).
- Version initiale : backend FastAPI + front React, modèles versionnés.

## Règle de maintenance
Toute fonction ajoutée met à jour `docs/` dans le même changement : `api.md` (routes), `algorithms.md`
(algorithmes), `model-card.md` (champs de la fiche), `user-guide.md` (usage), ce journal et `roadmap.md`.
