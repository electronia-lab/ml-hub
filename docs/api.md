# API

Toutes les routes sont sous le préfixe **`/api/v1`** (version 1 de l'API). Documentation interactive générée
par FastAPI (OpenAPI) : http://localhost:8000/api/v1/docs ; description brute : `/api/v1/openapi.json`.
Les anciennes adresses sans préfixe (`/train`, `/models/...`) et celles de l'ancienne API simple
(`/v1/predict/{name}`, `/v1/models/{name}`) répondent par une redirection permanente `308` vers `/api/v1/...`,
qui garde la méthode et le corps : un programme qui suit les redirections continue de marcher.
Ce fichier résume le comportement ; `tests/test_docs.py` vérifie que chaque route y figure.
Les erreurs ont la forme `{"detail": "message lisible"}` (`400` entrée invalide, `404` introuvable, `422` format de requête).

**Serveur exposé sur Internet** (`MLHUB_PUBLIC=1`, voir [deploiement-vps.md](deploiement-vps.md)) : la
documentation interactive (`/api/v1/docs`, `/api/v1/redoc`, `/api/v1/openapi.json`) répond `404` sauf avec
`MLHUB_DOCS=1`, les deux routes d'import de modèles répondent `403` sauf avec `MLHUB_ALLOW_IMPORT=1`, et les
webhooks vers une adresse privée ou locale sont refusés (`400`). Hors de ce mode, rien ne change.

## Authentification et rôles (facultatifs)
Éteinte par défaut : toutes les routes sont ouvertes, comme avant. Avec `MLHUB_AUTH=1` (ou `true`, `yes`,
`on`) au lancement du backend, chaque route (sauf `GET /api/v1/auth/status`, `POST /api/v1/auth/login` et la
documentation) exige l'une de ces deux preuves, sinon `401` :
- un **jeton de connexion** : `Authorization: Bearer <jeton>`, obtenu par `POST /api/v1/auth/login` (c'est
  ce qu'utilise l'interface) ;
- une **clé d'API** : `X-API-Key: <clé>` (pour les programmes). Une clé n'est affichée qu'une fois, à sa
  création ; la base n'en garde que l'empreinte SHA-256 et le début (`prefix`).

Chaque compte a un rôle ; une route refusée au rôle répond `403` :

| Droit | Rôles | Routes |
|---|---|---|
| consulter et prédire | `lecteur`, `data_analyst`, `admin` | `GET /api/v1/algorithms`, lecture des modèles (liste, fiche, historique, rapport), prédictions, explication, `POST /api/v1/datasets/excel-sheets`, API simple |
| données et entraînement | `data_analyst`, `admin` | datasets, entraînement, réentraînement, fuites, comparaison, jobs, suppression, renommage, promotion et export des modèles |
| administration | `admin` | comptes (`/api/v1/auth/users...`) et import de modèles (un modèle importé peut exécuter du code sur le serveur) |

Le rôle et l'état du compte sont relus à chaque appel : un changement s'applique tout de suite, même avec un
jeton déjà donné. Jeton : JWT signé HS256, valable `MLHUB_JWT_HOURS` heures (12 par défaut), secret
`MLHUB_JWT_SECRET` (sinon tiré au hasard au premier besoin et gardé dans la base) ; un changement de mot de
passe invalide les jetons donnés avant. Mots de passe : 8 caractères au moins, gardés en empreinte scrypt.

Premier administrateur : au premier démarrage avec `MLHUB_AUTH` et aucun compte, le serveur crée `admin`
avec le mot de passe de `MLHUB_ADMIN_PASSWORD`, ou à défaut un mot de passe aléatoire écrit une seule fois
dans son journal. Autre voie : `python manage.py create-user <nom> --role admin` (affiche sa clé et propose
de choisir un mot de passe). Les routes `/api/v1/auth/...` des comptes répondent aussi quand l'authentification est éteinte (sans
contrôle), mais les comptes ne servent alors à rien.

Exemple : `Invoke-RestMethod -Uri http://127.0.0.1:8000/api/v1/models -Headers @{"X-API-Key"="mlh_..."}`.

**Débit** : une clé d'API ne peut pas dépasser `MLHUB_RATE_LIMIT` requêtes par minute (1000 par défaut,
`0` : sans limite ; fenêtre glissante de 60 s, comptée en mémoire par processus du backend). Au-delà : `429`
avec `Retry-After` (secondes à attendre) et `X-RateLimit-Limit`. L'interface (jeton de connexion) n'est pas
limitée. Seul le premier refus de chaque minute est noté dans le journal d'activité.

**Échecs d'authentification** : au-delà de `MLHUB_LOGIN_RATE_LIMIT` (10 par défaut, `0` : sans limite) mots
de passe faux par minute pour une même adresse ou un même nom, `POST /api/v1/auth/login` répond `429` avec
`Retry-After`, même avec le bon mot de passe ; de même pour les clés d'API inconnues envoyées depuis une même
adresse. Seuls les échecs sont notés dans le journal, pas les refus `429` qui suivent.

**Tailles** : un fichier envoyé (dataset, fichier à prédire, modèle importé) ne dépasse pas
`MLHUB_MAX_UPLOAD_MB` Mo (1024 par défaut) : sinon `413`. Une prédiction JSON (`rows`) porte 10 000 lignes au
plus, un fichier à prédire `MLHUB_MAX_PREDICT_ROWS` lignes (100 000 par défaut) : sinon `400`. Au-delà de
`MLHUB_MAX_QUEUED` calculs en attente (20 par défaut), un nouvel entraînement ou une comparaison reçoit `429`.

### GET /api/v1/auth/status
Toujours accessible. `{enabled, user}` : `enabled` dit si `MLHUB_AUTH` est activé ; `user` est le compte du
jeton ou de la clé envoyés (`{id, username, role, active, has_password, created_at, via}`, `via` valant
`token` ou `api_key`), ou `null`.

### POST /api/v1/auth/login
Corps `{username, password}`. Réponse `{access_token, token_type: "bearer", expires_at, user}`. `401` si le
nom ou le mot de passe est faux, ou le compte désactivé (même message dans tous les cas) ; `400` si
l'authentification est éteinte.

### GET /api/v1/auth/me
Compte connecté. `400` si l'authentification est éteinte (il n'y a pas de compte).

### POST /api/v1/auth/password
Corps `{current_password, new_password}` : change le mot de passe du compte connecté (`403` si le mot de passe
actuel est faux, `400` si le nouveau est trop court). Les jetons donnés avant ne sont plus valables.

### GET /api/v1/auth/keys
Clés du compte connecté : `[{id, user_id, name, prefix, created_at, last_used_at, revoked, last_minute,
rate_limit}]`, sans la clé elle-même. `last_used_at` est mis à jour au plus une fois par minute ;
`last_minute` : requêtes faites avec la clé dans la dernière minute ; `rate_limit` : limite par minute (`0` :
sans limite).

### POST /api/v1/auth/keys
Corps `{name}` (facultatif ; sans nom, la clé est nommée « clé du <date> »). Génère une clé aléatoire pour le compte connecté et la renvoie une seule fois dans `key`
(`201`). La clé commence par `mlh_`.

### DELETE /api/v1/auth/keys/{key_id}
Révoque définitivement une clé du compte connecté (`404` si elle n'existe pas ou appartient à un autre).

### GET /api/v1/auth/users
Administrateur. Comptes, avec `keys` (nombre de clés non révoquées).

### POST /api/v1/auth/users
Administrateur. Corps `{username, role, password?}` (`201`). Sans mot de passe, le compte ne peut se servir que
de clés d'API. `400` si le nom existe déjà, si le rôle est inconnu ou le mot de passe trop court.

### PATCH /api/v1/auth/users/{user_id}
Administrateur. Corps `{role?, active?, password?}` : change le rôle, active ou désactive le compte, remet son
mot de passe à zéro. `400` si cela retirerait le dernier administrateur actif.

### DELETE /api/v1/auth/users/{user_id}
Administrateur. Supprime le compte et ses clés (`204`) ; les modèles ne sont pas touchés. `400` pour le
dernier administrateur actif.

### GET /api/v1/auth/users/{user_id}/keys
Administrateur. Clés du compte (même forme que `GET /api/v1/auth/keys`).

### POST /api/v1/auth/users/{user_id}/keys
Administrateur. Corps `{name}` (facultatif). Génère une clé aléatoire pour ce compte et la renvoie une seule fois dans `key` (`201`).

### DELETE /api/v1/auth/users/{user_id}/keys/{key_id}
Administrateur. Révoque une clé de ce compte.

## Journal d'activité

### GET /api/v1/audit
Administrateur (ouvert à tous quand l'authentification est éteinte). Qui a fait quoi, le plus récent d'abord :
`{items: [{id, at, user, action, target, status, client, details}], more, users, actions}`. Paramètres :
`user`, `action`, `refused=true` (seulement les refus `401` / `403`), `limit` (100 par défaut, 500 au plus),
`before` (id de la dernière ligne lue, pour la page suivante ; `more` dit s'il en reste).

Sont notés : chaque requête qui change quelque chose (`POST`, `PATCH`, `DELETE`, prédictions comprises), chaque
export de modèle, chaque refus d'accès, les connexions (`login`, `login_failed` avec le nom saisi dans
`target`) et chaque modèle enregistré à la fin d'un entraînement (`model_saved`). `action` est le nom de la
route (par exemple `train`, `predict`, `delete_model`, `new_user_key`) ; `target` le modèle (« nom vN ») ou les
paramètres du chemin ; `details` le nombre de lignes prédites, l'algorithme d'un modèle enregistré, etc.
`user` vaut `null` sans authentification. Ne sont pas notés : les lectures, les contrôles (fuites, feuilles
Excel, explication), les mots de passe, les clés et le contenu des fichiers. Conservation : `MLHUB_AUDIT_DAYS`
jours (365 par défaut, `0` : sans limite).

## Algorithmes

### GET /api/v1/algorithms
Paramètre `task` (`classification` ou `regression`). Renvoie les algorithmes compatibles :
`id`, `label`, `params` (description des champs), `balance` (pondération des classes possible),
`search_space` (valeurs explorées par la recherche automatique).

## Datasets

### GET /api/v1/datasets
Liste des identifiants de datasets.

### POST /api/v1/datasets
Import d'un CSV (`multipart`, champ `file`). Encodage UTF-8 ou Windows, séparateur détecté, virgule
décimale convertie. Renvoie `{"id": "..."}`. `400` si le fichier est illisible ou vide. Le fichier est copié
sur le disque par morceaux de 1 Mo, puis lu par blocs de 100 000 lignes (moteur C de pandas) : il n'est jamais
décodé en entier en mémoire. Le séparateur est deviné sur la première ligne.

Un **classeur Excel** (`.xlsx`, `.xlsm`, reconnu à son contenu même renommé) est accepté aussi, avec le paramètre
`?sheet=<nom de la feuille>`, obligatoire seulement si le classeur a plusieurs feuilles non vides (`400` sinon,
avec la liste des feuilles). La feuille est convertie en CSV : la 1re ligne donne les noms de colonnes, les lignes
et colonnes entièrement vides sont retirées, une colonne sans nom devient `colonne_N`, les dates deviennent
`AAAA-MM-JJ` (avec l'heure si besoin), les formules donnent la valeur enregistrée par Excel. Identifiant :
nom du fichier, suivi du nom de la feuille si le classeur en a plusieurs. `400` pour un ancien `.xls`, un
classeur abîmé, vide ou sans ligne d'en-tête.

### POST /api/v1/datasets/excel-sheets
Liste les feuilles non vides d'un classeur (`multipart`, champ `file`) pour choisir celle à importer :
`{"sheets": [{"name", "n_rows", "n_cols"}]}` (`n_rows` hors en-tête). `400` si ce n'est pas un `.xlsx`.

### GET /api/v1/datasets/{ds_id}
Paramètre optionnel `target`. Renvoie nombre de lignes, colonnes (`kind` : `numeric`, `categorical` ou `date`, `n_unique`, `n_missing`,
`auto_ignore` = raison si la colonne sera écartée automatiquement, `text_candidate` = `true` pour une colonne de
texte libre écartée d'office mais utilisable en mots-clés via `text_columns`), `rare` (catégories très rares,
voir ci-dessous), aperçu de 5 lignes et, si `target`
est donnée, `suggested_task` et, si la cible a 20 valeurs ou moins, `target_classes` :
`[{value, count}]`, de la plus fréquente à la plus rare (sert au choix de la classe surveillée du seuil).

`rare` signale, sans rien bloquer ni modifier, les catégories vues sur très peu de lignes (comptées sur les
lignes où la cible est renseignée) : `{min_count: 5, columns: [{name, n_categories, n_rare, rows, share,
categories: [{value, count}]}], target}`. `columns` ne couvre que les colonnes catégorielles utilisables (ni
identifiant, ni constante, ni texte libre), triées par nombre de lignes concernées ; 8 catégories au plus sont
citées, de la plus rare à la moins rare. `target` (classification seulement, sinon `null`) :
`{min_count: 10, classes: [{value, count}], n_rare}` pour les classes à prédire de moins de 10 lignes.

### POST /api/v1/datasets/{ds_id}/leak-check
Repère les **fuites de données** avant l'entraînement : les colonnes qui, à elles seules, donnent presque la
réponse. Corps : `{"target", "task", "test_size"?, "split"?}` (mêmes valeurs que `POST /api/v1/train`). Le contrôle
porte sur toutes les colonnes exploitables (y compris celles qu'on pense exclure) et sur la **partie
entraînement** du découpage demandé seulement. Réponse :
`{metric, threshold, n_rows, columns: [{name, score, suspect}], skipped?}`, colonnes triées du score le plus
haut au plus bas ; `suspect` vaut `true` quand `score ≥ threshold` (0,95). `metric` : `balanced_accuracy`
(classification) ou `r2` (régression). `skipped` explique un contrôle impossible (moins de 30 lignes, classe
trop rare). `400` pour une demande invalide (mêmes messages que l'entraînement), `404` si le dataset est inconnu.

### POST /api/v1/datasets/merge
**Fusionne deux datasets par horodatage** (`pandas.merge_asof`), par exemple deux flux d'un robot enregistrés
séparément (IMU et articulations). Corps : `{"left", "right", "tolerance_ms"?, "left_on"?, "right_on"?,
"direction"?, "unit"?, "name"?}`. Chaque ligne de `left` reçoit la ligne de `right` la plus proche dans le temps
si l'écart ne dépasse pas `tolerance_ms` (5 par défaut, 3 600 000 au plus) ; sinon ses colonnes de droite
restent vides. `direction` : `nearest` (défaut), `backward` (ligne de droite antérieure ou simultanée) ou
`forward`. Les colonnes de temps sont devinées si `left_on` / `right_on` manquent (`timestamp`, `ts`, `time`,
`temps`, `t`, `at`, `date`, `datetime`, sans tenir compte de la casse). Elles doivent être toutes deux des
nombres ou toutes deux des dates : `unit` (`auto`, `s`, `ms`, `us`, `ns`) dit l'unité des nombres ; en `auto`,
des valeurs au-delà de 10¹¹ sont lues en millisecondes, les autres en secondes (préciser `ms` pour un compteur
en millisecondes depuis le démarrage). Les dates sont lues en UTC quand elles portent un fuseau.

Le résultat est trié par temps ; les lignes de gauche sans horodatage lisible sont écartées (comptées dans
`dropped_rows`). Une colonne présente des deux côtés prend le suffixe `_x` (gauche) et `_y` (droite), sauf la
colonne de temps de gauche qui garde son nom quand les deux colonnes de temps s'appellent pareil (celle de droite
devient `<nom>_y`). Nom par défaut : `<left>-<suffixe de right>` (`duck-imu` + `duck-joints` →
`duck-imu-joints`), complété de `-2`, `-3`… s'il existe déjà. Les deux datasets d'origine ne sont pas modifiés.

Réponse `201` : `{id, n_rows, n_matched, n_unmatched, dropped_rows: {left, right}, left_on, right_on,
tolerance_ms, direction, columns}`. `400` si les deux datasets sont identiques, si une colonne de temps est
introuvable, illisible ou de nature différente de l'autre, si un nom de colonne serait en double après les
suffixes, ou si **aucune** ligne ne trouve de correspondance (plages de temps sans chevauchement ou tolérance
trop faible : le message cite les deux plages) ; `404` si un dataset est inconnu.

### DELETE /api/v1/datasets/{ds_id}
Supprime le CSV (`204`). Les modèles déjà entraînés sont conservés.

## Entraînement

### POST /api/v1/train
Corps JSON :

| Champ | Description |
|---|---|
| `dataset_id`, `target`, `task` | données, colonne à prédire, `classification` ou `regression` |
| `algorithm`, `params` | identifiant d'algorithme et ses paramètres ; `"auto"` choisit l'algorithme (voir `auto`) |
| `model_name` | nom du modèle ; chaque entraînement crée une nouvelle version |
| `test_size` | part de test, entre 0,05 et 0,6 (défaut 0,2) |
| `exclude_columns` | colonnes à ne pas utiliser (la cible ne peut pas être exclue) |
| `text_columns` | colonnes de texte libre à lire en mots-clés (TF-IDF) au lieu de les écarter ; ni nombres, ni cible, ni colonne exclue, au moins un mot (`400` sinon) |
| `balance_classes` | pondère les classes (classification, algorithmes compatibles seulement) |
| `search` | optionnel : `{method?, n_iter, cv, scoring}` active la recherche d'hyperparamètres |
| `split` | optionnel : `{"method": "chronological", "time_column": "..."}` ; par défaut découpage aléatoire |
| `threshold` | optionnel, classification à deux classes : `{method, positive_class?, value?, min_recall?, fn_cost?}` règle le seuil de décision |
| `auto` | optionnel, avec `algorithm: "auto"` : `{algorithms?, cv?, scoring?}` |
| `retrained_from` | optionnel, rempli par `POST /api/v1/models/{name}/{version}/retrain` : recopié dans la fiche |

`search` : `method` vaut `random` (défaut, `RandomizedSearchCV` sur une grille de valeurs) ou `optuna`
(recherche bayésienne, voir `algorithms.md`). `n_iter` : en `random`, entre 5 et 50 combinaisons (plafonné au
nombre de combinaisons possibles) ; en `optuna`, entre 10 et 200 essais. `cv` entre 3 et 10
(réduit si une classe a trop peu d'exemples), `scoring` optionnel. Critères valides en classification :
`f1_weighted` (défaut, `balanced_accuracy` si les classes sont pondérées), `accuracy`, `balanced_accuracy` ;
en régression : `r2` (défaut), `neg_root_mean_squared_error`, `neg_mean_absolute_error`.
Quand `search` est fourni, `params` est remplacé par les paramètres retenus. Avec `optuna`, les valeurs de
`params` sont d'abord évaluées (score de départ) et gardées si aucun essai ne fait mieux ; pendant le calcul,
`GET /api/v1/jobs/{job_id}` montre l'avancement dans `progress`.

`auto` (avec `algorithm: "auto"`) : chaque algorithme de `algorithms` (vide ou absent : tous ceux de la tâche),
avec ses réglages par défaut, est évalué par validation croisée sur la partie entraînement ; le meilleur est
gardé. `params` est ignoré. `cv` entre 3 et 10 (défaut 5), `scoring` : mêmes critères que `search`. Au moins
2 algorithmes s'ils sont listés. Avec `balance_classes`, une liste qui contient un algorithme sans pondération est
refusée (400) ; la liste par défaut l'écarte. `search` peut s'ajouter : il affine ensuite l'algorithme retenu.
Le résultat du job contient `algorithm` (l'algorithme retenu) ; la fiche, `auto_selection`.

`split` chronologique : les lignes sont triées selon `time_column` (dates ou nombres, ex. une année) et les
plus récentes forment le jeu de test (`test_size`) ; les lignes sans valeur de temps sont écartées, et une
même valeur de temps n'est jamais partagée entre entraînement et test. La recherche d'hyperparamètres utilise
alors `TimeSeriesSplit` (apprendre sur le passé, valider sur la suite). `400` immédiat si la colonne est
absente, n'est ni une date ni un nombre, est la cible, si moins de 10 lignes sont datées ou si la période
d'entraînement ne contient qu'une classe.

`threshold` : par défaut (absent ou `method: "default"`), le modèle répond la classe surveillée au-delà de
50 % de probabilité. `method` : `manual` (seuil `value`, entre 0,01 et 0,99), `f1` (meilleur équilibre
précision / rappel), `recall` (seuil le plus haut qui garde un rappel ≥ `min_recall`, entre 0 et 1) ou
`cost` (minimise fausses alertes + `fn_cost` × cas ratés, `fn_cost` entre 0 et 1000). `positive_class` :
la classe surveillée (défaut : la plus rare ; une cible 0/1 se désigne par `"1"`). Le seuil est choisi sur la
validation croisée du **jeu d'entraînement**, jamais sur le test. `400` immédiat pour une régression, une
cible qui n'a pas exactement deux classes, une classe inconnue, une valeur hors bornes, ou une classe de moins
de 4 exemples.

Réponse `202` : `{"job_id": "..."}`. Toute erreur détectable à l'avance renvoie `400` sans créer de job.

## Comparaison

### POST /api/v1/compare/cv
Un modèle enregistré avec un seuil de décision est comparé avec ce même seuil (il n'est pas réglé de nouveau
à chaque découpe).

Corps JSON : `models` (liste de `"nom/version"`, 1 à 10), `cv` (3 à 10, défaut 5), `dataset_id` (optionnel ;
obligatoire si les modèles viennent de datasets différents ou si le leur a été supprimé). Chaque modèle est
réentraîné `cv` fois avec sa configuration (algorithme, paramètres retenus, pondération, colonnes de sa fiche)
sur les **mêmes découpes** du dataset, sur toutes ses lignes ayant une cible. Les modèles enregistrés ne changent pas.

Réponse `202` : `{"job_id": "..."}`. Le `result` du job vaut `{kind: "cv_compare", task, target, dataset, cv,
n_rows, stratified, results[]}`, chaque résultat ayant `name`, `version`, `algorithm`, `searched`,
`fit_seconds` et `metrics` : pour chaque indicateur `{mean, std, folds[]}` (classification : `accuracy`,
`balanced_accuracy`, `f1`, `roc_auc` ; régression : `r2`, `rmse`, `mae`, erreurs en positif).

Si les modèles ont un découpage chronologique (tous sur la même colonne de temps), les découpes respectent
l'ordre du temps (`TimeSeriesSplit`, `mode: "chronological"`) ; mélanger les deux types de découpage est refusé.

`400` immédiat : cibles différentes, modèle choisi deux fois, `cv` hors plage, dataset absent ou sans les
colonnes d'un modèle, classe avec un seul exemple. En classification, `cv` est réduit au nombre d'exemples
de la plus petite classe. `404` si un modèle n'existe pas.

### GET /api/v1/jobs
Les jobs récents (20 derniers), conservés après un redémarrage du serveur.

### DELETE /api/v1/jobs
Efface l'historique des jobs terminés (réussis ou en échec), en mémoire et dans `storage/jobs/`. Les jobs en
cours et les modèles ne sont pas touchés. Réponse `{"deleted": <nombre>}`.

### GET /api/v1/jobs/{job_id}
`status` (`queued`, `running`, `done`, `error`, `cancelled`), `result` (`{name, version, algorithm}` pour un entraînement, le
résultat de la comparaison pour `POST /api/v1/compare/cv`), `error`. `meta.kind` vaut `train` ou `cv_compare` ; `meta.user` est le compte qui a lancé le job (`null` sans authentification).
Les jobs sont enregistrés en base de données, avec une copie dans `storage/jobs/<id>.json` (les 200 derniers),
et retrouvés après un redémarrage.
Un job en attente ou en cours au moment de l'arrêt passe en `error` avec `interrupted: true` et un message
demandant de le relancer ; il n'est pas relancé automatiquement (voir `POST /api/v1/jobs/{job_id}/retry`).
`meta.request` garde la demande (entraînement ou validation croisée). Autres champs : `cancel_requested`
(annulation demandée), `retried_as` (id du job qui l'a relancé).
`progress` : avancement envoyé par le calcul, absent sinon. Pour une recherche Optuna :
`{phase, method: "optuna", trial, n_trials, scoring, baseline, best, gain, best_params, seconds}` ; `phase` vaut
`search` pendant les essais (`trial` essais terminés sur `n_trials`), puis `final` pendant l'entraînement avec
les paramètres retenus. `baseline` et `best` : scores en validation croisée (erreurs en positif), `gain` :
amélioration du meilleur score sur le score de départ (0 tant qu'aucun essai ne fait mieux). Mis à jour au plus
toutes les 0,5 s ; la dernière valeur reste dans le job terminé.
`404` si le job est inconnu ou trop ancien.

Un job dont le processus de calcul meurt sans répondre (mémoire épuisée…) passe en `error` avec un message
qui le dit ; le serveur, lui, continue.

### POST /api/v1/jobs/{job_id}/cancel
Annule un job. En attente : il passe tout de suite en `cancelled` et ne tournera jamais. En cours : le processus de
calcul qui le fait tourner est tué (en moins d'une seconde, même en pleine recherche d'hyperparamètres), puis
le job passe en `cancelled`. **Rien n'est enregistré** : aucun modèle, aucune version consommée. Réponse : le job
(`cancel_requested: true`). `409` si le job est terminé ou si le modèle est déjà enregistré ; `404` s'il est inconnu.

### POST /api/v1/jobs/{job_id}/retry
Relance un job **interrompu** par un redémarrage ou **annulé**, avec la même demande. Elle est revalidée comme
une nouvelle demande (`400`/`404` si le dataset a été supprimé ou si la demande n'est plus valide). Réponse
`202` `{"job_id": ...}` (le nouveau job) ; l'ancien reçoit `retried_as`. `409` pour un job réussi, en vrai
échec, déjà relancé, ou trop ancien pour avoir gardé sa demande.

## Modèles

### GET /api/v1/models
Toutes les fiches, plus récentes d'abord.

### GET /api/v1/models/{name}/{version}
Une fiche (voir [model-card.md](model-card.md)).

### DELETE /api/v1/models/{name}/{version}
Supprime une version (`204`). Le compteur du modèle (en base, copie `.next_version`) reste, même
quand il n'a plus de version : un nouvel entraînement ou import sous ce nom ne réutilise jamais un numéro.

### DELETE /api/v1/models/{name}
Supprime **toutes** les versions d'un modèle. Réponse `{"deleted": <nombre de versions>}`. Le compteur reste :
un nouvel entraînement sous ce nom continue la numérotation. `404` si le modèle n'a aucune version.
Les datasets ne sont pas touchés.

### GET /api/v1/models/{name}/{version}/dataset
Le CSV exact qui a entraîné la version (droit « données et entraînement »), même si le dataset a été
supprimé depuis : chaque entraînement en garde une copie figée (`datasets/.versions/<sha256>.csv`, lien
physique quand c'est possible), effacée seulement quand plus aucune version ne la cite. `404` pour une
version entraînée avant cette fonction ou importée d'un autre serveur. Noté dans le journal d'activité.

### POST /api/v1/models/{name}/{version}/dataset/restore
Réimporte ce fichier comme nouveau dataset (nom libre suivant celui d'origine, ex. `ventes-3`) : `201`
`{"dataset_id"}`, pour réentraîner à l'identique.

### GET /api/v1/models/{name}/{version}/export
Télécharge la version en zip (`<nom>-v<N>.zip`) contenant `model.joblib` et `card.json`. `404` si elle n'existe pas.

### POST /api/v1/models/import-external
Enregistre un modèle scikit-learn **entraîné ailleurs** (administrateurs). `multipart` : `file` (`.joblib`,
`.pkl` ou `.pickle`, 500 Mo au plus), `trusted` (doit valoir `true` : le fichier exécute du code à son
chargement), `name`, `dataset_id` (dataset d'évaluation contenant la cible), `target`, `task` facultatif
(détecté sinon), `columns` facultatif (noms séparés par des virgules ; par défaut `feature_names_in_` du
modèle, sinon toutes les colonnes sauf la cible). L'objet doit prédire à partir des colonnes brutes (un
Pipeline complet). La fiche est construite à partir du dataset (colonnes, types, répartition, métriques,
importance et graphiques calculés sur ses lignes, 50 000 au plus) ; `algorithm` vaut `external` et
`external` décrit le fichier. Réponse `201` `{name, version, algorithm}`. Refus `400` : confirmation absente,
mauvaise extension, fichier illisible ou sans `predict`, colonnes absentes du dataset, ou modèle incapable de
prédire sur les lignes préparées. Un tel modèle ne peut ni être réentraîné ni planifié. `403` si l'import
de modèles est fermé sur ce serveur (`MLHUB_ALLOW_IMPORT=0`, défaut avec `MLHUB_PUBLIC=1`).

### POST /api/v1/models/import
Import d'un zip exporté par ML Hub (`multipart` : champ `file`, `trusted`, `name` optionnel). Le modèle
devient une **nouvelle version** de `name` (par défaut le nom d'origine) ; la fiche reçoit `imported_from`.
Réponse `201` : la fiche enregistrée. Refus (`400`, rien n'est écrit) :

- `trusted` absent ou faux : charger `model.joblib` exécute du code (pickle), l'import doit être confirmé ;
- fichier qui n'est pas un zip, protégé par mot de passe, trop volumineux une fois décompressé (500 Mo) ;
- chemin dangereux dans l'archive (`..`, chemin absolu, lecteur `C:`), lien symbolique ;
- autre chose que `model.joblib` et `card.json` (à la racine ou dans un même dossier) ;
- fiche invalide (`task`, `target`, `algorithm`, `metrics`, `features` et leurs plages) ;
- `model.joblib` illisible (autre version de scikit-learn) ou dont les colonnes ne correspondent pas à la fiche.

L'archive n'est jamais décompressée sur le disque : seuls les deux fichiers attendus sont lus puis écrits.
`403` si l'import de modèles est fermé sur ce serveur (`MLHUB_ALLOW_IMPORT=0`, défaut avec `MLHUB_PUBLIC=1`).

### GET /api/v1/models/{name}/{version}/report
Rapport imprimable de la version : page HTML autonome (`text/html`), en français, avec un bouton « Imprimer ou
enregistrer en PDF » qui disparaît à l'impression. Sections, selon ce que contient la fiche : identité, résultats
sur le jeu de test (matrice de confusion, par classe), seuil de décision, importance des variables, construction
(choix automatique, recherche, paramètres, découpage), colonnes utilisées et ignorées, limites et points
d'attention (petit jeu de test, score proche du repère, fuite suspectée, découpage aléatoire, modèle importé…).
Rien n'est recalculé ; les fiches anciennes donnent un rapport plus court. `404` si la version n'existe pas.

### POST /api/v1/models/{name}/{version}/retrain
Réentraîne le modèle sur un autre dataset avec les réglages de cette version, et crée la version suivante.
Corps : `{"dataset_id"}`. Réponse `202` : `{"job_id"}`, à suivre comme `POST /api/v1/train`. Repris de la fiche :
cible, tâche, algorithme (celui retenu si le choix était automatique), paramètres (ceux trouvés par la recherche,
qui n'est pas refaite), pondération, part de test, découpage (chronologique sur la même colonne) et objectif de
seuil (recalculé sur les nouvelles données, sauf seuil fixé à la main). Mêmes colonnes : celles en plus dans le
nouveau dataset sont exclues. `400` si la cible, une colonne du modèle ou la colonne de temps manque ; `404` si
la version ou le dataset n'existe pas. La fiche créée a `retrained_from`.

### POST /api/v1/ensembles
Entraîne un modèle qui combine plusieurs modèles (vote souple en classification, moyenne en régression) et crée
la version suivante de `model_name`. Corps :
`{"model_name", "reference": {"name", "version"}, "members": [{"name", "version"} ou {"algorithm", "params"?}]}`.
La référence fournit dataset, cible, colonnes, pondération, part de test et découpage (comme
`POST /api/v1/models/{name}/{version}/retrain`). Un membre est une version existante (son algorithme et ses
paramètres retenus ; même dataset, cible et découpage que la référence) ou un algorithme du registre (paramètres
par défaut si `params` est absent). Réponse `202` : `{"job_id"}`, à suivre comme `POST /api/v1/train` ; la fiche
a `algorithm: "ensemble"`, `params.members` et `ensemble`. `400` : moins de 2 ou plus de 8 membres, deux fois le
même algorithme avec les mêmes réglages, algorithme ou paramètres invalides, version d'un autre dataset ou d'un
autre découpage, version déjà ensembliste, pondération avec `gradient_boosting`, référence importée (sans
dataset) ; `404` : version ou dataset introuvable. On peut aussi passer par `POST /api/v1/train` avec
`algorithm: "ensemble"` et `params: {"members": [{"algorithm", "params"}]}` (`search` refusé).

### GET /api/v1/models/{name}/history
Performances de toutes les versions d'un modèle, de la plus ancienne à la plus récente :
`{name, task, metric, versions: [{version, created_at, algorithm, dataset, n_train, n_test, metrics, score,
promoted, retrained_from, imported}], best_version, comparable, note}`. `metric` : `accuracy` (classification)
ou `r2` (régression) ; `score` est sa valeur ; `null` si les versions n'ont pas toutes le même type de problème.
`comparable` : `true` si toutes les versions sont notées sur le même jeu de test (même dataset, même part de
test, même découpage) ; `note` l'explique en français. Les versions supprimées n'y figurent pas. `404` si le
modèle n'existe pas.

### POST /api/v1/models/{name}/{version}/promote
Promeut cette version : c'est celle que Prédire propose par défaut pour ce modèle (une seule par modèle, la
précédente perd sa promotion). Enregistrée en base (copie dans `storage/models/<nom>/.promoted`). Réponse :
`{"name", "promoted": version}`. `404` si la version n'existe pas. Supprimer la version promue retire la
promotion ; renommer le modèle la garde ; l'export zip ne l'emporte pas.

### POST /api/v1/models/{name}/unpromote
Retire la promotion : Prédire propose de nouveau la version la plus récente. Réponse : `{"name", "promoted": null}`.
`404` si le modèle n'existe pas.

### PATCH /api/v1/models/{name}
Corps `{"new_name": "..."}`. Renomme toutes les versions (le compteur suit). `400` si le nom existe déjà
ou a déjà servi à un modèle supprimé ; `404` si le modèle n'a aucune version.

## Tests A/B
Un test par modèle à la fois : une part (`share`, de 0,01 à 0,99) des appels de `POST /api/v1/predict/{name}`
sans `?version=` va à la version candidate, le reste à la version de contrôle (la version par défaut au
lancement). Par bras : `{version, requests, rows, errors, ms_per_request, feedback}`, plus `classes` (part de
chaque classe prédite) et `accuracy` en classification, `mean`, `std`, `mae` et `rmse` en régression
(`accuracy`, `mae`, `rmse` : sur les retours). Un test : `{id, model_name, control_version, candidate_version,
share, status (running ou stopped), outcome (promoted, stopped, version_deleted), started_at, stopped_at,
created_by, arms: {control, candidate}}`. Les compteurs sont en mémoire et écrits en base toutes les 20
prédictions, à chaque lecture et à l'arrêt. Supprimer une des deux versions arrête le test.

### GET /api/v1/models/{name}/ab-tests
Tests du modèle, le plus récent d'abord.

### POST /api/v1/models/{name}/ab-tests
Corps `{candidate_version, share?, control_version?}` (`share` : 0,1 par défaut) : `201` avec le test. `400`
si un test est déjà en cours, si les deux versions sont identiques ou ne prédisent pas la même cible.

### GET /api/v1/ab-tests/{test_id}
Un test, compteurs à jour.

### POST /api/v1/ab-tests/{test_id}/stop
Corps `{"promote": true}` pour faire de la version candidate la version par défaut, sinon `{}`.

### POST /api/v1/ab-tests/{test_id}/feedback
Vraies valeurs connues après coup : `{"items": [{"arm", "prediction", "actual"}]}` (10 000 au plus) ; renvoie
le test à jour. Classification : la prédiction est juste si elle est égale à `actual` ; régression : nombres.

## Commentaires sur les versions
Notes d'équipe sur une version : `{id, model_name, version, username, text, created_at}`. Ils suivent le
renommage du modèle et disparaissent avec la version.

### GET /api/v1/models/{name}/comments
Commentaires de toutes les versions, du plus ancien au plus récent (`?version=N` pour une seule).

### POST /api/v1/models/{name}/{version}/comments
Corps `{"text": "..."}` (1 à 2000 caractères, espaces de bord retirés) : `201` avec le commentaire, auteur =
compte connecté. `404` si la version n'existe pas.

### DELETE /api/v1/comments/{comment_id}
`204`. Réservé à l'auteur et aux administrateurs quand l'authentification est activée (`403` sinon).

## Réentraînements planifiés
Une planification réentraîne un modèle tous les `every_days` jours à l'heure `hour` (heure locale du fuseau `tz`),
avec les réglages de sa version **promue** (sinon la plus récente), comme
`POST /api/v1/models/{name}/{version}/retrain`. Le serveur vérifie les échéances toutes les 30 secondes
(`MLHUB_SCHEDULER=0` pour couper) ; un passage manqué pendant un arrêt n'est pas rattrapé. Chaque passage est un
job ordinaire (`meta.schedule`), noté `scheduled_retrain` dans le journal d'activité ; la version créée a
`retrained_from.schedule`. Champs d'une planification : `{id, model_name, source, dataset_id, every_days, hour,
tz, only_new, enabled, next_run_at, last_run_at, last_dataset, last_job_id, last_status, last_message,
last_job, created_by, created_at}` (dates en secondes depuis 1970). `last_status` : `launched`, `skipped` (pas
de nouvelles données) ou `error` (raison dans `last_message`) ; `last_job` : `{status, error, result}` du
dernier job lancé.

### GET /api/v1/schedules
Toutes les planifications.

### GET /api/v1/models/{name}/schedules
Planifications d'un modèle.

### POST /api/v1/models/{name}/schedules
Crée une planification. Corps : `{"dataset_id", "source"?, "every_days"?, "hour"?, "tz"?, "only_new"?,
"enabled"?}`. `source` : `dataset` (défaut, toujours ce dataset) ou `latest` (le plus récent import du même
fichier : « ventes », « ventes-2 »… ; avec `only_new`, vrai par défaut, le passage est sauté si rien de neuf
n'est arrivé). `every_days` entre 1 et 365 (défaut 7), `hour` entre 0 et 23 (défaut 3), `tz` : fuseau IANA
(défaut `UTC`). Réponse `201` : la planification. `400` si une valeur est invalide, `404` si le modèle ou le
dataset n'existe pas. Renommer le modèle met ses planifications à jour ; supprimer toutes ses versions les
supprime.

### PATCH /api/v1/schedules/{sched_id}
Modifie une planification (mêmes champs, tous facultatifs ; `enabled: false` la suspend). La date du prochain
passage est recalculée si la fréquence, l'heure ou le fuseau changent, ou à la réactivation. `404` si inconnue.

### DELETE /api/v1/schedules/{sched_id}
Supprime la planification (`204`).

### POST /api/v1/schedules/{sched_id}/run
Fait un passage tout de suite, sans changer la date du suivant. Réponse : la planification (`last_status`,
`last_job_id` à suivre avec `GET /api/v1/jobs/{job_id}`).

## Prédiction

### POST /api/v1/predict/{name}/{version}
Corps `{"rows": [{"colonne": valeur, ...}]}`. Renvoie `predictions`, `probabilities` (classification,
sinon `null`) et `warnings`. Erreurs bloquantes (`400`) : colonnes manquantes, valeur non numérique,
ligne entièrement vide, date illisible. Avertissements : valeur vide (remplacée par la médiane ou la valeur la plus
fréquente de l'entraînement), valeur ou date hors de la plage vue à l'entraînement, catégorie inconnue. La virgule
décimale est acceptée.

### POST /api/v1/explain/{name}/{version}
Explique la prédiction d'**une** ligne : corps `{"row": {colonne: valeur}}`, validé comme pour
`POST /api/v1/predict` (mêmes `400` et avertissements). Réponse :
`{prediction, output, value, baseline: {value}, contributions: [{name, value, baseline, contribution}], method, n_evaluations, warnings}`.
`output` : `{kind: "value"}` en régression, `{kind: "probability", class}` en classification (classe
surveillée si un seuil est réglé, sinon la classe prédite). `value` : la valeur expliquée pour la ligne ;
`baseline.value` : la même pour le cas type. `contributions` (triées de la plus forte à la plus faible, en
valeur absolue) s'additionnent exactement : `baseline.value + Σ contribution = value`. `method` : `exact`
(12 colonnes ou moins) ou `sampled`. Marche pour tout modèle, importé compris (aucune donnée d'entraînement
n'est nécessaire).

### POST /api/v1/predict-csv/{name}/{version}
Import d'un CSV ou d'un classeur Excel (`multipart`, champ `file`, `?sheet=` comme pour `POST /api/v1/datasets`)
validé comme ci-dessus. Renvoie `rows` (avec la colonne
`prediction_<cible>`), `columns`, `warnings` et `drift`, la comparaison du fichier avec les données
d'entraînement : `{n_rows, method, columns: [{name, level, psi, share?, detail}], skipped?}`. `level` :
`stable`, `modérée` ou `forte` ; colonnes triées de la plus forte dérive à la plus faible. `method` : `psi`
(fiche avec `distribution`) ou `plage` (modèle antérieur : parts hors plage ou de valeurs inconnues, dans
`share`). Pour une date, `share` est la part de lignes hors de la période apprise. `skipped` : moins de 30
lignes, pas de comparaison (les prédictions sont quand même faites). `drift_alert` : numéro de l'alerte de
dérive enregistrée pour ce fichier, ou `null`.

## Alertes de dérive
Chaque prédiction est surveillée (`driftwatch.py`) : un lot d'au moins 30 lignes (fichier, ou `rows` de l'API)
est comparé seul aux données d'entraînement ; les petits envois sont cumulés par version (500 dernières lignes,
jugées toutes les 200 lignes, en mémoire seulement). Si une colonne atteint le niveau d'alerte
(`MLHUB_DRIFT_ALERT` : `forte` par défaut, `moderee`, ou `off`), une alerte est enregistrée et notée
`drift_alert` dans le journal d'activité ; une seule alerte non vue du même niveau par version et par 24 heures.
Une alerte : `{id, at, model_name, version, level, n_rows, source, username, columns: [{name, level, psi, share,
detail}], acknowledged_at, acknowledged_by}`, `source` : `csv`, `lot` ou `flux`.

### GET /api/v1/drift-alerts
Alertes de tous les modèles, les plus récentes d'abord : non vues seulement, sauf `?all=true` ; `?limit=` (50).

### GET /api/v1/models/{name}/drift-alerts
Alertes d'un modèle (mêmes paramètres).

### POST /api/v1/models/{name}/drift-alerts/ack
Marque comme vues les alertes du modèle : `{"acknowledged": n}`. Elles restent visibles avec `?all=true`.

## Webhooks (administrateurs)
Un webhook est une adresse appelée en `POST` (JSON) quand un événement survient : `train.succeeded`
(entraînement, réentraînement, ensemble ou passage planifié terminé avec une nouvelle version),
`train.failed` (en erreur ou annulé), `drift.alert` (alerte de dérive enregistrée). Corps :
`{"event", "sent_at", "data"}` ; `data` d'un entraînement : `{job_id, status, model_name, algorithm, dataset,
target, user, schedule, started_at, finished_at, result | error}` ; d'une alerte : l'alerte (voir ci-dessus).
En-têtes `X-MLHub-Event` et `X-MLHub-Signature: sha256=<HMAC-SHA256 du corps avec le secret>`. Envoi en
arrière-plan (délai de 10 s), second essai 5 s plus tard si pas de réponse ou réponse 5xx ; un échec est noté
`webhook_failed` dans le journal d'activité. Un webhook : `{id, name, url, events, secret, enabled,
created_by, created_at, last_at, last_event, last_status, last_error}`.

### GET /api/v1/webhooks
`{"events": {identifiant: libellé}, "items": [webhook…]}`.

### POST /api/v1/webhooks
Corps `{name, url, events, enabled?}` (`url` en `http://` ou `https://`, au moins un événement). `201` avec le
webhook, son secret tiré au hasard. Avec `MLHUB_PUBLIC=1` (ou `MLHUB_WEBHOOK_ALLOW_PRIVATE=0`), `400` si
l'adresse vise le serveur lui-même, un réseau privé ou une adresse réservée (le nom est résolu, et vérifié de
nouveau à chaque envoi ; les redirections ne sont pas suivies).

### PATCH /api/v1/webhooks/{hook_id}
Mêmes champs, tous facultatifs ; `"new_secret": true` tire un nouveau secret. `404` si inconnu.

### DELETE /api/v1/webhooks/{hook_id}
`204`.

### POST /api/v1/webhooks/{hook_id}/test
Envoie tout de suite un événement `ping` (sans second essai) : `{"status": code HTTP ou null, "error"}`.

## Temps réel (robotique)
Mesures des capteurs d'un robot reçues en continu, prédiction à la volée et commandes, par **WebSocket** ou par
**MQTT** (pont vers un broker du réseau local, `MLHUB_MQTT_HOST`). Protocole complet, topics MQTT et exemples
pour le robot : [realtime.md](realtime.md). L'état (robots, dernières valeurs) est en mémoire ; les mesures sont
écrites en base par lots (table `robot_samples`, `MLHUB_REALTIME_STORE`, `MLHUB_REALTIME_DAYS`). Partie
éteinte par défaut : sans `MLHUB_ROBOTICS=1`, toutes ces routes répondent `404`.

### WEBSOCKET /api/v1/realtime/ws
`ws://hôte:8000/api/v1/realtime/ws?device=<robot>` (hors description OpenAPI). Droit `predict`. Avec
`MLHUB_AUTH`, la clé d'API va dans l'en-tête `X-API-Key` (ou `Authorization: Bearer <jeton>`), ou, faute de
pouvoir ajouter un en-tête, dans l'adresse : `?api_key=mlh_...` ou `?token=...`. Refus : un message
`{"type": "error", "detail"}` puis fermeture avec le code `1008`. Messages JSON : `sample`, `samples`, `schema`,
`predict`, `ping` ; trames binaires : nom du flux puis valeurs float32. Réponses : `hello`, `ack`, `prediction`,
`error`, `pong`, et `command` (envoyée par `POST /api/v1/realtime/devices/{device}/command`).

### GET /api/v1/realtime/status
État du temps réel pour le tableau de bord : `devices` (pour chaque robot : `online`, `websocket_connections`,
`sources`, `last_seen`, `age_s`, `received`, `rate_hz`, `predictions`, `errors`, `last_error`,
`last_prediction`, `streams` avec dernières `values` et `history` des 60 dernières valeurs numériques),
`mqtt` (`enabled`, `state` : `disabled`, `connecting`, `connected`, `disconnected` ou `error`, `host`, `port`,
`prefix`, `error`), `storage` (`enabled`, `keep_days`, `queued`, `stored`, `dropped`, `lost`), `received`,
`predictions`, `errors`. Remis à zéro au redémarrage du serveur.

### GET /api/v1/realtime/samples
Mesures enregistrées, les plus récentes d'abord : `{items: [{id, at, device, stream, source, ts, data}], more,
streams: [{device, stream, count}]}`. Filtres facultatifs `device`, `stream` ; `limit` (100 par défaut,
1000 au plus) ; `before` (id de la dernière mesure lue, page suivante).

### DELETE /api/v1/realtime/samples
Efface les mesures enregistrées (toutes, ou celles de `device` et/ou `stream`) : `{"deleted": n}`.

### POST /api/v1/realtime/datasets
Crée un dataset CSV à partir des mesures d'un robot, pour entraîner un modèle. Corps :
`{"device", "stream", "name", "since", "until"}` (seul `device` est obligatoire ; `since` et `until` : dates ISO
de réception, `until` exclue). Une ligne par mesure : colonnes `at`, `ts` (si le robot en envoie), `stream` (si
tous les flux sont pris), puis une colonne par valeur. Réponse `201` : `{id, n_rows, columns}`. `400` si aucune
mesure ne correspond ou au-delà de 500 000 lignes.

### POST /api/v1/realtime/devices/{device}/command
Envoie `{"type": "command", "id", "name", "data", "at"}` au robot : sur chacune de ses connexions WebSocket
et, si le pont est connecté, sur le topic MQTT `<préfixe>/<robot>/cmd` (QoS 1). Corps : `{"name": "stop",
"data": {...}}` (`data` facultatif). Réponse : `{id, websocket: nombre de connexions servies, mqtt: true ou
false}`. `409` si le robot n'est joignable par aucune des deux voies.

## API simple (depuis un autre programme)
Pour appeler un modèle depuis un script ou une autre application, sans connaître son numéro de version : ces
routes utilisent la version **promue**, sinon la plus récente (`?version=N` pour en forcer une). Le serveur
écoute en local (`127.0.0.1:8000`) ; avec `MLHUB_AUTH` activé, ajoute l'en-tête `X-API-Key` (voir
« Authentification »). Les contrôles et avertissements sont ceux de `POST /api/v1/predict/{name}/{version}`.

### GET /api/v1/models/{name}
Ce qu'il faut envoyer : `{name, version, promoted, task, target, algorithm, classes, columns, example}`.
`columns` reprend `features` de la fiche (type, plage, valeurs connues) ; `classes` vaut `null` en régression.
`example` est un corps de requête prêt à l'emploi pour `POST /api/v1/predict/{name}` (valeurs typiques de
l'entraînement). `404` si le modèle ou la version n'existe pas.

### POST /api/v1/predict/{name}
Corps : `{"row": {...}}` pour une ligne, ou `{"rows": [{...}, ...]}` pour plusieurs (10 000 au plus). Réponse :
`{model, version, task, target, warnings, prediction, probabilities}` pour `row` ; `predictions` et
`probabilities` (listes) pour `rows`. `probabilities` vaut `null` en régression. `400` si les deux ou aucun
sont fournis, si une valeur est invalide (message par ligne) ou s'il y a trop de lignes ; `404` si le modèle ou
la version n'existe pas. Pendant un test A/B (voir plus bas), un appel sans `?version=` peut aller à la version
candidate : la réponse porte alors `ab_test: {id, arm, version}` (`arm` : `control` ou `candidate`) ; champ
facultatif `ab_key` (identifiant d'un client…) pour qu'une même clé aille toujours au même bras.

Exemple en PowerShell (Windows) :
```
Invoke-RestMethod -Method Post -Uri http://127.0.0.1:8000/api/v1/predict/prix-maisons -ContentType "application/json" `
  -Body '{"row": {"surface_m2": 85, "nb_pieces": 4, "ville": "Lyon"}}'
```
Exemple avec curl (Linux, macOS, Git Bash) :
```
curl -X POST http://127.0.0.1:8000/api/v1/predict/prix-maisons -H "Content-Type: application/json" \
     -d '{"row": {"surface_m2": 85, "nb_pieces": 4, "ville": "Lyon"}}'
```
Exemple en Python (bibliothèque standard seulement) :
```python
import json, urllib.request
req = urllib.request.Request("http://127.0.0.1:8000/api/v1/predict/prix-maisons",
                             data=json.dumps({"row": {"surface_m2": 85, "nb_pieces": 4, "ville": "Lyon"}}).encode(),
                             headers={"Content-Type": "application/json"})
print(json.load(urllib.request.urlopen(req))["prediction"])
```

## Exemples prêts à copier
La documentation interactive (`/api/v1/docs`, et `/api/v1/redoc` en onglets) montre sous `GET /api/v1/models`,
`POST /api/v1/train` et `POST /api/v1/predict/{name}` un exemple complet en JavaScript (`fetch`, Node.js 18 ou
plus) et en Python (`requests`), avec l'en-tête `X-API-Key`. Ils viennent de `backend/examples.py` (champ
`x-codeSamples` et fin de la description de chaque route dans `/api/v1/openapi.json`).

## Client Python (`clients/python`)
Le paquet `mlhub-client` (`pip install .\clients\python`, sans dépendance) enveloppe ces routes :
`Client(url, api_key=…)` puis `models()`, `model(nom)`, `card(nom, version)`, `datasets()`,
`upload_dataset(chemin)`, `train(dataset, target, algorithm, task, model_name, …)` (attend la fin du job),
`wait(job_id)`, `cancel(job_id)`, `predict(nom, row=… ou rows=…, version=…)`, `login(nom, mot_de_passe)`.
Les refus de l'API lèvent `MLHubError` (`status`, `message`). Détails et exemples : `clients/python/README.md`.
