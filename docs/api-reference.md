# Référence de l'API

<!-- Fichier généré par backend/gen_api_reference.py : ne pas le modifier à la main. -->

Référence complète des routes de l'API v1 de ML Hub, générée depuis le code (description OpenAPI de
FastAPI, modèles Pydantic et droits déclarés sur chaque route) et depuis les explications de
[api.md](api.md). Pour régénérer après un changement de route : `python gen_api_reference.py` depuis
`backend/` ; `tests/test_docs.py` échoue si ce fichier n'est plus à jour.

## Généralités

- **Préfixe** : toutes les routes sont sous `/api/v1`. Les anciennes adresses sans préfixe et `/v1/...`
  répondent `308` vers `/api/v1/...` (méthode et corps conservés).
- **Documentation interactive** : `/api/v1/docs` (Swagger UI), `/api/v1/redoc`, description brute
  `/api/v1/openapi.json`.
- **Authentification** (seulement si `MLHUB_AUTH=1`) : en-tête `Authorization: Bearer <jeton>` (obtenu
  par `POST /api/v1/auth/login`) ou `X-API-Key: <clé>`. Sans `MLHUB_AUTH`, tout est ouvert et la colonne
  « Rôles » ne s'applique pas.
- **Rôles** : `lecteur` (consulter et prédire), `data_analyst` (en plus : données, entraînement, gestion des
  modèles), `admin` (tout, dont comptes, webhooks, journal et import de modèles).
- **Erreurs** : corps `{"detail": "message"}` ; pour `422`, `detail` est une liste
  `[{loc, msg, type}]`.

| Code | Signification |
|---|---|
| `400` | demande invalide (message en français dans `detail`) |
| `401` | non authentifié (avec `MLHUB_AUTH`) |
| `403` | rôle insuffisant (avec `MLHUB_AUTH`) |
| `404` | ressource introuvable |
| `409` | conflit avec l'état du job |
| `422` | format de requête invalide (validation FastAPI) |
| `429` | trop de requêtes avec cette clé d'API (`Retry-After`) |

## Index

| Méthode | Route | Rôles | Succès |
|---|---|---|---|
| `GET` | [`/api/v1/auth/status`](#get-apiv1authstatus) | public | `200` |
| `POST` | [`/api/v1/auth/login`](#post-apiv1authlogin) | public | `200` |
| `GET` | [`/api/v1/auth/me`](#get-apiv1authme) | tout compte connecté | `200` |
| `GET` | [`/api/v1/auth/keys`](#get-apiv1authkeys) | tout compte connecté | `200` |
| `POST` | [`/api/v1/auth/keys`](#post-apiv1authkeys) | tout compte connecté | `201` |
| `DELETE` | [`/api/v1/auth/keys/{key_id}`](#delete-apiv1authkeyskey_id) | tout compte connecté | `200` |
| `POST` | [`/api/v1/auth/password`](#post-apiv1authpassword) | tout compte connecté | `200` |
| `GET` | [`/api/v1/auth/users`](#get-apiv1authusers) | `admin` | `200` |
| `POST` | [`/api/v1/auth/users`](#post-apiv1authusers) | `admin` | `201` |
| `PATCH` | [`/api/v1/auth/users/{user_id}`](#patch-apiv1authusersuser_id) | `admin` | `200` |
| `DELETE` | [`/api/v1/auth/users/{user_id}`](#delete-apiv1authusersuser_id) | `admin` | `204` |
| `GET` | [`/api/v1/auth/users/{user_id}/keys`](#get-apiv1authusersuser_idkeys) | `admin` | `200` |
| `POST` | [`/api/v1/auth/users/{user_id}/keys`](#post-apiv1authusersuser_idkeys) | `admin` | `201` |
| `DELETE` | [`/api/v1/auth/users/{user_id}/keys/{key_id}`](#delete-apiv1authusersuser_idkeyskey_id) | `admin` | `200` |
| `GET` | [`/api/v1/audit`](#get-apiv1audit) | `admin` | `200` |
| `GET` | [`/api/v1/algorithms`](#get-apiv1algorithms) | `lecteur`, `data_analyst`, `admin` | `200` |
| `GET` | [`/api/v1/datasets`](#get-apiv1datasets) | `data_analyst`, `admin` | `200` |
| `POST` | [`/api/v1/datasets/excel-sheets`](#post-apiv1datasetsexcel-sheets) | `lecteur`, `data_analyst`, `admin` | `200` |
| `POST` | [`/api/v1/datasets`](#post-apiv1datasets) | `data_analyst`, `admin` | `200` |
| `GET` | [`/api/v1/datasets/{ds_id}`](#get-apiv1datasetsds_id) | `data_analyst`, `admin` | `200` |
| `POST` | [`/api/v1/datasets/merge`](#post-apiv1datasetsmerge) | `data_analyst`, `admin` | `201` |
| `DELETE` | [`/api/v1/datasets/{ds_id}`](#delete-apiv1datasetsds_id) | `data_analyst`, `admin` | `204` |
| `POST` | [`/api/v1/datasets/{ds_id}/leak-check`](#post-apiv1datasetsds_idleak-check) | `data_analyst`, `admin` | `200` |
| `POST` | [`/api/v1/train`](#post-apiv1train) | `data_analyst`, `admin` | `202` |
| `GET` | [`/api/v1/jobs`](#get-apiv1jobs) | `data_analyst`, `admin` | `200` |
| `DELETE` | [`/api/v1/jobs`](#delete-apiv1jobs) | `data_analyst`, `admin` | `200` |
| `POST` | [`/api/v1/jobs/{job_id}/cancel`](#post-apiv1jobsjob_idcancel) | `data_analyst`, `admin` | `200` |
| `POST` | [`/api/v1/jobs/{job_id}/retry`](#post-apiv1jobsjob_idretry) | `data_analyst`, `admin` | `202` |
| `GET` | [`/api/v1/jobs/{job_id}`](#get-apiv1jobsjob_id) | `data_analyst`, `admin` | `200` |
| `POST` | [`/api/v1/compare/cv`](#post-apiv1comparecv) | `data_analyst`, `admin` | `202` |
| `POST` | [`/api/v1/models/{name}/{version}/retrain`](#post-apiv1modelsnameversionretrain) | `data_analyst`, `admin` | `202` |
| `GET` | [`/api/v1/models`](#get-apiv1models) | `lecteur`, `data_analyst`, `admin` | `200` |
| `GET` | [`/api/v1/models/{name}/history`](#get-apiv1modelsnamehistory) | `lecteur`, `data_analyst`, `admin` | `200` |
| `GET` | [`/api/v1/models/{name}/{version}`](#get-apiv1modelsnameversion) | `lecteur`, `data_analyst`, `admin` | `200` |
| `DELETE` | [`/api/v1/models/{name}`](#delete-apiv1modelsname) | `data_analyst`, `admin` | `200` |
| `DELETE` | [`/api/v1/models/{name}/{version}`](#delete-apiv1modelsnameversion) | `data_analyst`, `admin` | `204` |
| `GET` | [`/api/v1/models/{name}/{version}/export`](#get-apiv1modelsnameversionexport) | `data_analyst`, `admin` | `200` |
| `POST` | [`/api/v1/models/import`](#post-apiv1modelsimport) | `admin` | `201` |
| `POST` | [`/api/v1/models/import-external`](#post-apiv1modelsimport-external) | `admin` | `201` |
| `GET` | [`/api/v1/models/{name}/{version}/report`](#get-apiv1modelsnameversionreport) | `lecteur`, `data_analyst`, `admin` | `200` |
| `POST` | [`/api/v1/models/{name}/{version}/promote`](#post-apiv1modelsnameversionpromote) | `data_analyst`, `admin` | `200` |
| `POST` | [`/api/v1/models/{name}/unpromote`](#post-apiv1modelsnameunpromote) | `data_analyst`, `admin` | `200` |
| `PATCH` | [`/api/v1/models/{name}`](#patch-apiv1modelsname) | `data_analyst`, `admin` | `200` |
| `GET` | [`/api/v1/models/{name}/{version}/dataset`](#get-apiv1modelsnameversiondataset) | `data_analyst`, `admin` | `200` |
| `POST` | [`/api/v1/models/{name}/{version}/dataset/restore`](#post-apiv1modelsnameversiondatasetrestore) | `data_analyst`, `admin` | `201` |
| `GET` | [`/api/v1/models/{name}`](#get-apiv1modelsname) | `lecteur`, `data_analyst`, `admin` | `200` |
| `POST` | [`/api/v1/ensembles`](#post-apiv1ensembles) | `data_analyst`, `admin` | `202` |
| `GET` | [`/api/v1/models/{name}/ab-tests`](#get-apiv1modelsnameab-tests) | `lecteur`, `data_analyst`, `admin` | `200` |
| `POST` | [`/api/v1/models/{name}/ab-tests`](#post-apiv1modelsnameab-tests) | `data_analyst`, `admin` | `201` |
| `POST` | [`/api/v1/ab-tests/{test_id}/stop`](#post-apiv1ab-teststest_idstop) | `data_analyst`, `admin` | `200` |
| `POST` | [`/api/v1/ab-tests/{test_id}/feedback`](#post-apiv1ab-teststest_idfeedback) | `lecteur`, `data_analyst`, `admin` | `200` |
| `GET` | [`/api/v1/ab-tests/{test_id}`](#get-apiv1ab-teststest_id) | `lecteur`, `data_analyst`, `admin` | `200` |
| `GET` | [`/api/v1/models/{name}/comments`](#get-apiv1modelsnamecomments) | `lecteur`, `data_analyst`, `admin` | `200` |
| `POST` | [`/api/v1/models/{name}/{version}/comments`](#post-apiv1modelsnameversioncomments) | `lecteur`, `data_analyst`, `admin` | `201` |
| `DELETE` | [`/api/v1/comments/{comment_id}`](#delete-apiv1commentscomment_id) | `lecteur`, `data_analyst`, `admin` | `204` |
| `GET` | [`/api/v1/schedules`](#get-apiv1schedules) | `lecteur`, `data_analyst`, `admin` | `200` |
| `GET` | [`/api/v1/models/{name}/schedules`](#get-apiv1modelsnameschedules) | `lecteur`, `data_analyst`, `admin` | `200` |
| `POST` | [`/api/v1/models/{name}/schedules`](#post-apiv1modelsnameschedules) | `data_analyst`, `admin` | `201` |
| `PATCH` | [`/api/v1/schedules/{sched_id}`](#patch-apiv1schedulessched_id) | `data_analyst`, `admin` | `200` |
| `DELETE` | [`/api/v1/schedules/{sched_id}`](#delete-apiv1schedulessched_id) | `data_analyst`, `admin` | `204` |
| `POST` | [`/api/v1/schedules/{sched_id}/run`](#post-apiv1schedulessched_idrun) | `data_analyst`, `admin` | `200` |
| `POST` | [`/api/v1/predict/{name}/{version}`](#post-apiv1predictnameversion) | `lecteur`, `data_analyst`, `admin` | `200` |
| `POST` | [`/api/v1/predict/{name}`](#post-apiv1predictname) | `lecteur`, `data_analyst`, `admin` | `200` |
| `POST` | [`/api/v1/explain/{name}/{version}`](#post-apiv1explainnameversion) | `lecteur`, `data_analyst`, `admin` | `200` |
| `POST` | [`/api/v1/predict-csv/{name}/{version}`](#post-apiv1predict-csvnameversion) | `lecteur`, `data_analyst`, `admin` | `200` |
| `GET` | [`/api/v1/models/{name}/drift-alerts`](#get-apiv1modelsnamedrift-alerts) | `lecteur`, `data_analyst`, `admin` | `200` |
| `POST` | [`/api/v1/models/{name}/drift-alerts/ack`](#post-apiv1modelsnamedrift-alertsack) | `lecteur`, `data_analyst`, `admin` | `200` |
| `GET` | [`/api/v1/drift-alerts`](#get-apiv1drift-alerts) | `lecteur`, `data_analyst`, `admin` | `200` |
| `GET` | [`/api/v1/realtime/status`](#get-apiv1realtimestatus) | `lecteur`, `data_analyst`, `admin` | `200` |
| `GET` | [`/api/v1/realtime/samples`](#get-apiv1realtimesamples) | `data_analyst`, `admin` | `200` |
| `DELETE` | [`/api/v1/realtime/samples`](#delete-apiv1realtimesamples) | `data_analyst`, `admin` | `200` |
| `POST` | [`/api/v1/realtime/datasets`](#post-apiv1realtimedatasets) | `data_analyst`, `admin` | `201` |
| `POST` | [`/api/v1/realtime/devices/{device}/command`](#post-apiv1realtimedevicesdevicecommand) | `data_analyst`, `admin` | `200` |
| `GET` | [`/api/v1/webhooks`](#get-apiv1webhooks) | `admin` | `200` |
| `POST` | [`/api/v1/webhooks`](#post-apiv1webhooks) | `admin` | `201` |
| `PATCH` | [`/api/v1/webhooks/{hook_id}`](#patch-apiv1webhookshook_id) | `admin` | `200` |
| `DELETE` | [`/api/v1/webhooks/{hook_id}`](#delete-apiv1webhookshook_id) | `admin` | `204` |
| `POST` | [`/api/v1/webhooks/{hook_id}/test`](#post-apiv1webhookshook_idtest) | `admin` | `200` |

## Authentification et comptes

### GET /api/v1/auth/status

- **Rôles** : public (aucune authentification)
- **Succès** : `200` (JSON)
- **Erreurs** : aucune

**Description** (reprise de api.md) :

Toujours accessible. `{enabled, user}` : `enabled` dit si `MLHUB_AUTH` est activé ; `user` est le compte du
jeton ou de la clé envoyés (`{id, username, role, active, has_password, created_at, via}`, `via` valant
`token` ou `api_key`), ou `null`.

### POST /api/v1/auth/login

- **Rôles** : public (aucune authentification)
- **Succès** : `200` (JSON)
- **Erreurs** : `400`, `401`, `422`

**Corps** (JSON, obligatoire) :

| Champ | Type | Obligatoire | Défaut | Contraintes |
|---|---|---|---|---|
| `username` | texte | oui |  |  |
| `password` | texte | oui |  |  |

**Description** (reprise de api.md) :

Corps `{username, password}`. Réponse `{access_token, token_type: "bearer", expires_at, user}`. `401` si le
nom ou le mot de passe est faux, ou le compte désactivé (même message dans tous les cas) ; `400` si
l'authentification est éteinte.

### GET /api/v1/auth/me

- **Rôles** : tout compte connecté (agit sur son propre compte)
- **Succès** : `200` (JSON)
- **Erreurs** : `400`, `401`, `429`

**Description** (reprise de api.md) :

Compte connecté. `400` si l'authentification est éteinte (il n'y a pas de compte).

### GET /api/v1/auth/keys

- **Rôles** : tout compte connecté (agit sur son propre compte)
- **Succès** : `200` (JSON)
- **Erreurs** : `401`, `429`

**Description** (reprise de api.md) :

Clés du compte connecté : `[{id, user_id, name, prefix, created_at, last_used_at, revoked, last_minute,
rate_limit}]`, sans la clé elle-même. `last_used_at` est mis à jour au plus une fois par minute ;
`last_minute` : requêtes faites avec la clé dans la dernière minute ; `rate_limit` : limite par minute (`0` :
sans limite).

### POST /api/v1/auth/keys

- **Rôles** : tout compte connecté (agit sur son propre compte)
- **Succès** : `201` (JSON)
- **Erreurs** : `401`, `422`, `429`

**Corps** (JSON, obligatoire) :

| Champ | Type | Obligatoire | Défaut | Contraintes |
|---|---|---|---|---|
| `name` | texte | non | `""` |  |

**Description** (reprise de api.md) :

Corps `{name}` (facultatif ; sans nom, la clé est nommée « clé du <date> »). Génère une clé aléatoire pour le compte connecté et la renvoie une seule fois dans `key`
(`201`). La clé commence par `mlh_`.

### DELETE /api/v1/auth/keys/{key_id}

- **Rôles** : tout compte connecté (agit sur son propre compte)
- **Succès** : `200` (JSON)
- **Erreurs** : `401`, `404`, `422`, `429`

**Paramètres** :

| Nom | Où | Type | Obligatoire | Défaut |
|---|---|---|---|---|
| `key_id` | chemin | entier | oui |  |

**Description** (reprise de api.md) :

Révoque définitivement une clé du compte connecté (`404` si elle n'existe pas ou appartient à un autre).

### POST /api/v1/auth/password

- **Rôles** : tout compte connecté (agit sur son propre compte)
- **Succès** : `200` (JSON)
- **Erreurs** : `400`, `401`, `403`, `422`, `429`

**Corps** (JSON, obligatoire) :

| Champ | Type | Obligatoire | Défaut | Contraintes |
|---|---|---|---|---|
| `current_password` | texte | non | `""` |  |
| `new_password` | texte | oui |  |  |

**Description** (reprise de api.md) :

Corps `{current_password, new_password}` : change le mot de passe du compte connecté (`403` si le mot de passe
actuel est faux, `400` si le nouveau est trop court). Les jetons donnés avant ne sont plus valables.

### GET /api/v1/auth/users

- **Rôles** : `admin`
- **Succès** : `200` (JSON)
- **Erreurs** : `401`, `403`, `429`

**Description** (reprise de api.md) :

Administrateur. Comptes, avec `keys` (nombre de clés non révoquées).

### POST /api/v1/auth/users

- **Rôles** : `admin`
- **Succès** : `201` (JSON)
- **Erreurs** : `400`, `401`, `403`, `422`, `429`

**Corps** (JSON, obligatoire) :

| Champ | Type | Obligatoire | Défaut | Contraintes |
|---|---|---|---|---|
| `username` | texte | oui |  |  |
| `role` | texte | oui |  |  |
| `password` | texte | non |  |  |

**Description** (reprise de api.md) :

Administrateur. Corps `{username, role, password?}` (`201`). Sans mot de passe, le compte ne peut se servir que
de clés d'API. `400` si le nom existe déjà, si le rôle est inconnu ou le mot de passe trop court.

### PATCH /api/v1/auth/users/{user_id}

- **Rôles** : `admin`
- **Succès** : `200` (JSON)
- **Erreurs** : `400`, `401`, `403`, `422`, `429`

**Paramètres** :

| Nom | Où | Type | Obligatoire | Défaut |
|---|---|---|---|---|
| `user_id` | chemin | entier | oui |  |

**Corps** (JSON, obligatoire) :

| Champ | Type | Obligatoire | Défaut | Contraintes |
|---|---|---|---|---|
| `role` | texte | non |  |  |
| `active` | booléen | non |  |  |
| `password` | texte | non |  |  |

**Description** (reprise de api.md) :

Administrateur. Corps `{role?, active?, password?}` : change le rôle, active ou désactive le compte, remet son
mot de passe à zéro. `400` si cela retirerait le dernier administrateur actif.

### DELETE /api/v1/auth/users/{user_id}

- **Rôles** : `admin`
- **Succès** : `204` (sans corps)
- **Erreurs** : `400`, `401`, `403`, `422`, `429`

**Paramètres** :

| Nom | Où | Type | Obligatoire | Défaut |
|---|---|---|---|---|
| `user_id` | chemin | entier | oui |  |

**Description** (reprise de api.md) :

Administrateur. Supprime le compte et ses clés (`204`) ; les modèles ne sont pas touchés. `400` pour le
dernier administrateur actif.

### GET /api/v1/auth/users/{user_id}/keys

- **Rôles** : `admin`
- **Succès** : `200` (JSON)
- **Erreurs** : `401`, `403`, `422`, `429`

**Paramètres** :

| Nom | Où | Type | Obligatoire | Défaut |
|---|---|---|---|---|
| `user_id` | chemin | entier | oui |  |

**Description** (reprise de api.md) :

Administrateur. Clés du compte (même forme que `GET /api/v1/auth/keys`).

### POST /api/v1/auth/users/{user_id}/keys

- **Rôles** : `admin`
- **Succès** : `201` (JSON)
- **Erreurs** : `401`, `403`, `422`, `429`

**Paramètres** :

| Nom | Où | Type | Obligatoire | Défaut |
|---|---|---|---|---|
| `user_id` | chemin | entier | oui |  |

**Corps** (JSON, obligatoire) :

| Champ | Type | Obligatoire | Défaut | Contraintes |
|---|---|---|---|---|
| `name` | texte | non | `""` |  |

**Description** (reprise de api.md) :

Administrateur. Corps `{name}` (facultatif). Génère une clé aléatoire pour ce compte et la renvoie une seule fois dans `key` (`201`).

### DELETE /api/v1/auth/users/{user_id}/keys/{key_id}

- **Rôles** : `admin`
- **Succès** : `200` (JSON)
- **Erreurs** : `401`, `403`, `422`, `429`

**Paramètres** :

| Nom | Où | Type | Obligatoire | Défaut |
|---|---|---|---|---|
| `user_id` | chemin | entier | oui |  |
| `key_id` | chemin | entier | oui |  |

**Description** (reprise de api.md) :

Administrateur. Révoque une clé de ce compte.

## Journal d'activité

### GET /api/v1/audit

- **Rôles** : `admin`
- **Succès** : `200` (JSON)
- **Erreurs** : `401`, `403`, `422`, `429`

**Paramètres** :

| Nom | Où | Type | Obligatoire | Défaut |
|---|---|---|---|---|
| `user` | requête | texte | non |  |
| `action` | requête | texte | non |  |
| `before` | requête | entier | non |  |
| `limit` | requête | entier | non | `100` |
| `refused` | requête | booléen | non | `false` |

**Description** (reprise de api.md) :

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

- **Rôles** : `lecteur`, `data_analyst`, `admin`
- **Succès** : `200` (JSON)
- **Erreurs** : `401`, `403`, `422`, `429`

**Paramètres** :

| Nom | Où | Type | Obligatoire | Défaut |
|---|---|---|---|---|
| `task` | requête | texte | non | `classification` |

**Description** (reprise de api.md) :

Paramètre `task` (`classification` ou `regression`). Renvoie les algorithmes compatibles :
`id`, `label`, `params` (description des champs), `balance` (pondération des classes possible),
`search_space` (valeurs explorées par la recherche automatique).

## Datasets

### GET /api/v1/datasets

- **Rôles** : `data_analyst`, `admin`
- **Succès** : `200` (JSON)
- **Erreurs** : `401`, `403`, `429`

**Description** (reprise de api.md) :

Liste des identifiants de datasets.

### POST /api/v1/datasets/excel-sheets

- **Rôles** : `lecteur`, `data_analyst`, `admin`
- **Succès** : `200` (JSON)
- **Erreurs** : `400`, `401`, `403`, `422`, `429`

**Corps** (multipart (`multipart/form-data`), obligatoire) :

| Champ | Type | Obligatoire | Défaut | Contraintes |
|---|---|---|---|---|
| `file` | fichier | oui |  |  |

**Description** (reprise de api.md) :

Liste les feuilles non vides d'un classeur (`multipart`, champ `file`) pour choisir celle à importer :
`{"sheets": [{"name", "n_rows", "n_cols"}]}` (`n_rows` hors en-tête). `400` si ce n'est pas un `.xlsx`.

### POST /api/v1/datasets

- **Rôles** : `data_analyst`, `admin`
- **Succès** : `200` (JSON)
- **Erreurs** : `400`, `401`, `403`, `422`, `429`

**Paramètres** :

| Nom | Où | Type | Obligatoire | Défaut |
|---|---|---|---|---|
| `sheet` | requête | texte | non |  |

**Corps** (multipart (`multipart/form-data`), obligatoire) :

| Champ | Type | Obligatoire | Défaut | Contraintes |
|---|---|---|---|---|
| `file` | fichier | oui |  |  |

**Description** (reprise de api.md) :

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

### GET /api/v1/datasets/{ds_id}

- **Rôles** : `data_analyst`, `admin`
- **Succès** : `200` (JSON)
- **Erreurs** : `401`, `403`, `422`, `429`

**Paramètres** :

| Nom | Où | Type | Obligatoire | Défaut |
|---|---|---|---|---|
| `ds_id` | chemin | texte | oui |  |
| `target` | requête | texte | non |  |

**Description** (reprise de api.md) :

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

### POST /api/v1/datasets/merge

- **Rôles** : `data_analyst`, `admin`
- **Succès** : `201` (JSON)
- **Erreurs** : `400`, `401`, `403`, `404`, `422`, `429`

**Corps** (JSON, obligatoire) :

| Champ | Type | Obligatoire | Défaut | Contraintes |
|---|---|---|---|---|
| `left` | texte | oui |  |  |
| `right` | texte | oui |  |  |
| `tolerance_ms` | nombre | non | `5.0` |  |
| `left_on` | texte | non |  |  |
| `right_on` | texte | non |  |  |
| `direction` | texte | non | `nearest` |  |
| `unit` | texte | non | `auto` |  |
| `name` | texte | non |  | 100 caractères au plus |

**Description** (reprise de api.md) :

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

- **Rôles** : `data_analyst`, `admin`
- **Succès** : `204` (sans corps)
- **Erreurs** : `401`, `403`, `422`, `429`

**Paramètres** :

| Nom | Où | Type | Obligatoire | Défaut |
|---|---|---|---|---|
| `ds_id` | chemin | texte | oui |  |

**Description** (reprise de api.md) :

Supprime le CSV (`204`). Les modèles déjà entraînés sont conservés.

### POST /api/v1/datasets/{ds_id}/leak-check

- **Rôles** : `data_analyst`, `admin`
- **Succès** : `200` (JSON)
- **Erreurs** : `400`, `401`, `403`, `404`, `422`, `429`

**Paramètres** :

| Nom | Où | Type | Obligatoire | Défaut |
|---|---|---|---|---|
| `ds_id` | chemin | texte | oui |  |

**Corps** (JSON, obligatoire) :

| Champ | Type | Obligatoire | Défaut | Contraintes |
|---|---|---|---|---|
| `target` | texte | oui |  |  |
| `task` | texte | oui |  |  |
| `test_size` | nombre | non | `0.2` | > 0.05 ; < 0.6 |
| `split` | objet `SplitConfig` | non |  |  |

Objet `SplitConfig` :

| Champ | Type | Obligatoire | Défaut | Contraintes |
|---|---|---|---|---|
| `method` | texte | non | `random` |  |
| `time_column` | texte | non |  |  |

**Description** (reprise de api.md) :

Repère les **fuites de données** avant l'entraînement : les colonnes qui, à elles seules, donnent presque la
réponse. Corps : `{"target", "task", "test_size"?, "split"?}` (mêmes valeurs que `POST /api/v1/train`). Le contrôle
porte sur toutes les colonnes exploitables (y compris celles qu'on pense exclure) et sur la **partie
entraînement** du découpage demandé seulement. Réponse :
`{metric, threshold, n_rows, columns: [{name, score, suspect}], skipped?}`, colonnes triées du score le plus
haut au plus bas ; `suspect` vaut `true` quand `score ≥ threshold` (0,95). `metric` : `balanced_accuracy`
(classification) ou `r2` (régression). `skipped` explique un contrôle impossible (moins de 30 lignes, classe
trop rare). `400` pour une demande invalide (mêmes messages que l'entraînement), `404` si le dataset est inconnu.

## Entraînement

### POST /api/v1/train

- **Rôles** : `data_analyst`, `admin`
- **Succès** : `202` (JSON)
- **Erreurs** : `400`, `401`, `403`, `422`, `429`

**Corps** (JSON, obligatoire) :

| Champ | Type | Obligatoire | Défaut | Contraintes |
|---|---|---|---|---|
| `dataset_id` | texte | oui |  |  |
| `target` | texte | oui |  |  |
| `algorithm` | texte | oui |  |  |
| `task` | texte | oui |  |  |
| `model_name` | texte | oui |  | 1 caractère(s) au moins |
| `params` | objet | non | `{}` |  |
| `test_size` | nombre | non | `0.2` | > 0.05 ; < 0.6 |
| `exclude_columns` | liste de texte | non | `[]` |  |
| `text_columns` | liste de texte | non | `[]` |  |
| `balance_classes` | booléen | non | `false` |  |
| `search` | objet `SearchConfig` | non |  |  |
| `split` | objet `SplitConfig` | non |  |  |
| `threshold` | objet `ThresholdConfig` | non |  |  |
| `auto` | objet `AutoConfig` | non |  |  |
| `retrained_from` | objet | non |  |  |

Objet `SearchConfig` :

| Champ | Type | Obligatoire | Défaut | Contraintes |
|---|---|---|---|---|
| `method` | texte | non | `random` |  |
| `n_iter` | entier | non | `20` |  |
| `cv` | entier | non | `5` |  |
| `scoring` | texte | non |  |  |

Objet `SplitConfig` :

| Champ | Type | Obligatoire | Défaut | Contraintes |
|---|---|---|---|---|
| `method` | texte | non | `random` |  |
| `time_column` | texte | non |  |  |

Objet `ThresholdConfig` :

| Champ | Type | Obligatoire | Défaut | Contraintes |
|---|---|---|---|---|
| `method` | texte | oui |  |  |
| `positive_class` | texte | non |  |  |
| `value` | nombre | non |  |  |
| `min_recall` | nombre | non |  |  |
| `fn_cost` | nombre | non |  |  |

Objet `AutoConfig` :

| Champ | Type | Obligatoire | Défaut | Contraintes |
|---|---|---|---|---|
| `algorithms` | liste de texte | non | `[]` |  |
| `cv` | entier | non | `5` |  |
| `scoring` | texte | non |  |  |

**Description** (reprise de api.md) :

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

## Jobs

### GET /api/v1/jobs

- **Rôles** : `data_analyst`, `admin`
- **Succès** : `200` (JSON)
- **Erreurs** : `401`, `403`, `429`

**Description** (reprise de api.md) :

Les jobs récents (20 derniers), conservés après un redémarrage du serveur.

### DELETE /api/v1/jobs

- **Rôles** : `data_analyst`, `admin`
- **Succès** : `200` (JSON)
- **Erreurs** : `401`, `403`, `429`

**Description** (reprise de api.md) :

Efface l'historique des jobs terminés (réussis ou en échec), en mémoire et dans `storage/jobs/`. Les jobs en
cours et les modèles ne sont pas touchés. Réponse `{"deleted": <nombre>}`.

### POST /api/v1/jobs/{job_id}/cancel

- **Rôles** : `data_analyst`, `admin`
- **Succès** : `200` (JSON)
- **Erreurs** : `401`, `403`, `404`, `409`, `422`, `429`

**Paramètres** :

| Nom | Où | Type | Obligatoire | Défaut |
|---|---|---|---|---|
| `job_id` | chemin | texte | oui |  |

**Description** (reprise de api.md) :

Annule un job. En attente : il passe tout de suite en `cancelled` et ne tournera jamais. En cours : le processus de
calcul qui le fait tourner est tué (en moins d'une seconde, même en pleine recherche d'hyperparamètres), puis
le job passe en `cancelled`. **Rien n'est enregistré** : aucun modèle, aucune version consommée. Réponse : le job
(`cancel_requested: true`). `409` si le job est terminé ou si le modèle est déjà enregistré ; `404` s'il est inconnu.

### POST /api/v1/jobs/{job_id}/retry

- **Rôles** : `data_analyst`, `admin`
- **Succès** : `202` (JSON)
- **Erreurs** : `400`, `401`, `403`, `404`, `409`, `422`, `429`

**Paramètres** :

| Nom | Où | Type | Obligatoire | Défaut |
|---|---|---|---|---|
| `job_id` | chemin | texte | oui |  |

**Description** (reprise de api.md) :

Relance un job **interrompu** par un redémarrage ou **annulé**, avec la même demande. Elle est revalidée comme
une nouvelle demande (`400`/`404` si le dataset a été supprimé ou si la demande n'est plus valide). Réponse
`202` `{"job_id": ...}` (le nouveau job) ; l'ancien reçoit `retried_as`. `409` pour un job réussi, en vrai
échec, déjà relancé, ou trop ancien pour avoir gardé sa demande.

### GET /api/v1/jobs/{job_id}

- **Rôles** : `data_analyst`, `admin`
- **Succès** : `200` (JSON)
- **Erreurs** : `401`, `403`, `404`, `422`, `429`

**Paramètres** :

| Nom | Où | Type | Obligatoire | Défaut |
|---|---|---|---|---|
| `job_id` | chemin | texte | oui |  |

**Description** (reprise de api.md) :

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

## Comparaison

### POST /api/v1/compare/cv

- **Rôles** : `data_analyst`, `admin`
- **Succès** : `202` (JSON)
- **Erreurs** : `400`, `401`, `403`, `404`, `422`, `429`

**Corps** (JSON, obligatoire) :

| Champ | Type | Obligatoire | Défaut | Contraintes |
|---|---|---|---|---|
| `models` | liste de texte | oui |  |  |
| `cv` | entier | non | `5` |  |
| `dataset_id` | texte | non |  |  |

**Description** (reprise de api.md) :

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

## Modèles

### POST /api/v1/models/{name}/{version}/retrain

- **Rôles** : `data_analyst`, `admin`
- **Succès** : `202` (JSON)
- **Erreurs** : `400`, `401`, `403`, `404`, `422`, `429`

**Paramètres** :

| Nom | Où | Type | Obligatoire | Défaut |
|---|---|---|---|---|
| `name` | chemin | texte | oui |  |
| `version` | chemin | entier | oui |  |

**Corps** (JSON, obligatoire) :

| Champ | Type | Obligatoire | Défaut | Contraintes |
|---|---|---|---|---|
| `dataset_id` | texte | oui |  |  |

**Description** (reprise de api.md) :

Réentraîne le modèle sur un autre dataset avec les réglages de cette version, et crée la version suivante.
Corps : `{"dataset_id"}`. Réponse `202` : `{"job_id"}`, à suivre comme `POST /api/v1/train`. Repris de la fiche :
cible, tâche, algorithme (celui retenu si le choix était automatique), paramètres (ceux trouvés par la recherche,
qui n'est pas refaite), pondération, part de test, découpage (chronologique sur la même colonne) et objectif de
seuil (recalculé sur les nouvelles données, sauf seuil fixé à la main). Mêmes colonnes : celles en plus dans le
nouveau dataset sont exclues. `400` si la cible, une colonne du modèle ou la colonne de temps manque ; `404` si
la version ou le dataset n'existe pas. La fiche créée a `retrained_from`.

### GET /api/v1/models

- **Rôles** : `lecteur`, `data_analyst`, `admin`
- **Succès** : `200` (JSON)
- **Erreurs** : `401`, `403`, `429`

**Description** (reprise de api.md) :

Toutes les fiches, plus récentes d'abord.

### GET /api/v1/models/{name}/history

- **Rôles** : `lecteur`, `data_analyst`, `admin`
- **Succès** : `200` (JSON)
- **Erreurs** : `401`, `403`, `404`, `422`, `429`

**Paramètres** :

| Nom | Où | Type | Obligatoire | Défaut |
|---|---|---|---|---|
| `name` | chemin | texte | oui |  |

**Description** (reprise de api.md) :

Performances de toutes les versions d'un modèle, de la plus ancienne à la plus récente :
`{name, task, metric, versions: [{version, created_at, algorithm, dataset, n_train, n_test, metrics, score,
promoted, retrained_from, imported}], best_version, comparable, note}`. `metric` : `accuracy` (classification)
ou `r2` (régression) ; `score` est sa valeur ; `null` si les versions n'ont pas toutes le même type de problème.
`comparable` : `true` si toutes les versions sont notées sur le même jeu de test (même dataset, même part de
test, même découpage) ; `note` l'explique en français. Les versions supprimées n'y figurent pas. `404` si le
modèle n'existe pas.

### GET /api/v1/models/{name}/{version}

- **Rôles** : `lecteur`, `data_analyst`, `admin`
- **Succès** : `200` (JSON)
- **Erreurs** : `401`, `403`, `422`, `429`

**Paramètres** :

| Nom | Où | Type | Obligatoire | Défaut |
|---|---|---|---|---|
| `name` | chemin | texte | oui |  |
| `version` | chemin | entier | oui |  |

**Description** (reprise de api.md) :

Une fiche (voir [model-card.md](model-card.md)).

### DELETE /api/v1/models/{name}

- **Rôles** : `data_analyst`, `admin`
- **Succès** : `200` (JSON)
- **Erreurs** : `401`, `403`, `404`, `422`, `429`

**Paramètres** :

| Nom | Où | Type | Obligatoire | Défaut |
|---|---|---|---|---|
| `name` | chemin | texte | oui |  |

**Description** (reprise de api.md) :

Supprime **toutes** les versions d'un modèle. Réponse `{"deleted": <nombre de versions>}`. Le compteur reste :
un nouvel entraînement sous ce nom continue la numérotation. `404` si le modèle n'a aucune version.
Les datasets ne sont pas touchés.

### DELETE /api/v1/models/{name}/{version}

- **Rôles** : `data_analyst`, `admin`
- **Succès** : `204` (sans corps)
- **Erreurs** : `401`, `403`, `422`, `429`

**Paramètres** :

| Nom | Où | Type | Obligatoire | Défaut |
|---|---|---|---|---|
| `name` | chemin | texte | oui |  |
| `version` | chemin | entier | oui |  |

**Description** (reprise de api.md) :

Supprime une version (`204`). Le compteur du modèle (en base, copie `.next_version`) reste, même
quand il n'a plus de version : un nouvel entraînement ou import sous ce nom ne réutilise jamais un numéro.

### GET /api/v1/models/{name}/{version}/export

- **Rôles** : `data_analyst`, `admin`
- **Succès** : `200` (JSON)
- **Erreurs** : `401`, `403`, `404`, `422`, `429`

**Paramètres** :

| Nom | Où | Type | Obligatoire | Défaut |
|---|---|---|---|---|
| `name` | chemin | texte | oui |  |
| `version` | chemin | entier | oui |  |

**Description** (reprise de api.md) :

Télécharge la version en zip (`<nom>-v<N>.zip`) contenant `model.joblib` et `card.json`. `404` si elle n'existe pas.

### POST /api/v1/models/import

- **Rôles** : `admin`
- **Succès** : `201` (JSON)
- **Erreurs** : `400`, `401`, `403`, `422`, `429`

**Corps** (multipart (`multipart/form-data`), obligatoire) :

| Champ | Type | Obligatoire | Défaut | Contraintes |
|---|---|---|---|---|
| `file` | fichier | oui |  |  |
| `trusted` | booléen | non | `false` |  |
| `name` | texte | non |  |  |

**Description** (reprise de api.md) :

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

### POST /api/v1/models/import-external

- **Rôles** : `admin`
- **Succès** : `201` (JSON)
- **Erreurs** : `400`, `401`, `403`, `422`, `429`

**Corps** (multipart (`multipart/form-data`), obligatoire) :

| Champ | Type | Obligatoire | Défaut | Contraintes |
|---|---|---|---|---|
| `file` | fichier | oui |  |  |
| `trusted` | booléen | non | `false` |  |
| `name` | texte | oui |  |  |
| `dataset_id` | texte | oui |  |  |
| `target` | texte | oui |  |  |
| `task` | texte | non |  |  |
| `columns` | texte | non |  |  |

**Description** (reprise de api.md) :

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

### GET /api/v1/models/{name}/{version}/report

- **Rôles** : `lecteur`, `data_analyst`, `admin`
- **Succès** : `200` (HTML)
- **Erreurs** : `401`, `403`, `404`, `422`, `429`

**Paramètres** :

| Nom | Où | Type | Obligatoire | Défaut |
|---|---|---|---|---|
| `name` | chemin | texte | oui |  |
| `version` | chemin | entier | oui |  |

**Description** (reprise de api.md) :

Rapport imprimable de la version : page HTML autonome (`text/html`), en français, avec un bouton « Imprimer ou
enregistrer en PDF » qui disparaît à l'impression. Sections, selon ce que contient la fiche : identité, résultats
sur le jeu de test (matrice de confusion, par classe), seuil de décision, importance des variables, construction
(choix automatique, recherche, paramètres, découpage), colonnes utilisées et ignorées, limites et points
d'attention (petit jeu de test, score proche du repère, fuite suspectée, découpage aléatoire, modèle importé…).
Rien n'est recalculé ; les fiches anciennes donnent un rapport plus court. `404` si la version n'existe pas.

### POST /api/v1/models/{name}/{version}/promote

- **Rôles** : `data_analyst`, `admin`
- **Succès** : `200` (JSON)
- **Erreurs** : `401`, `403`, `404`, `422`, `429`

**Paramètres** :

| Nom | Où | Type | Obligatoire | Défaut |
|---|---|---|---|---|
| `name` | chemin | texte | oui |  |
| `version` | chemin | entier | oui |  |

**Description** (reprise de api.md) :

Promeut cette version : c'est celle que Prédire propose par défaut pour ce modèle (une seule par modèle, la
précédente perd sa promotion). Enregistrée en base (copie dans `storage/models/<nom>/.promoted`). Réponse :
`{"name", "promoted": version}`. `404` si la version n'existe pas. Supprimer la version promue retire la
promotion ; renommer le modèle la garde ; l'export zip ne l'emporte pas.

### POST /api/v1/models/{name}/unpromote

- **Rôles** : `data_analyst`, `admin`
- **Succès** : `200` (JSON)
- **Erreurs** : `401`, `403`, `404`, `422`, `429`

**Paramètres** :

| Nom | Où | Type | Obligatoire | Défaut |
|---|---|---|---|---|
| `name` | chemin | texte | oui |  |

**Description** (reprise de api.md) :

Retire la promotion : Prédire propose de nouveau la version la plus récente. Réponse : `{"name", "promoted": null}`.
`404` si le modèle n'existe pas.

### PATCH /api/v1/models/{name}

- **Rôles** : `data_analyst`, `admin`
- **Succès** : `200` (JSON)
- **Erreurs** : `400`, `401`, `403`, `404`, `422`, `429`

**Paramètres** :

| Nom | Où | Type | Obligatoire | Défaut |
|---|---|---|---|---|
| `name` | chemin | texte | oui |  |

**Corps** (JSON, obligatoire) :

| Champ | Type | Obligatoire | Défaut | Contraintes |
|---|---|---|---|---|
| `new_name` | texte | oui |  | 1 caractère(s) au moins |

**Description** (reprise de api.md) :

Corps `{"new_name": "..."}`. Renomme toutes les versions (le compteur suit). `400` si le nom existe déjà
ou a déjà servi à un modèle supprimé ; `404` si le modèle n'a aucune version.

### GET /api/v1/models/{name}/{version}/dataset

- **Rôles** : `data_analyst`, `admin`
- **Succès** : `200` (JSON)
- **Erreurs** : `401`, `403`, `404`, `422`, `429`

**Paramètres** :

| Nom | Où | Type | Obligatoire | Défaut |
|---|---|---|---|---|
| `name` | chemin | texte | oui |  |
| `version` | chemin | entier | oui |  |

**Description** (reprise de api.md) :

Le CSV exact qui a entraîné la version (droit « données et entraînement »), même si le dataset a été
supprimé depuis : chaque entraînement en garde une copie figée (`datasets/.versions/<sha256>.csv`, lien
physique quand c'est possible), effacée seulement quand plus aucune version ne la cite. `404` pour une
version entraînée avant cette fonction ou importée d'un autre serveur. Noté dans le journal d'activité.

### POST /api/v1/models/{name}/{version}/dataset/restore

- **Rôles** : `data_analyst`, `admin`
- **Succès** : `201` (JSON)
- **Erreurs** : `401`, `403`, `422`, `429`

**Paramètres** :

| Nom | Où | Type | Obligatoire | Défaut |
|---|---|---|---|---|
| `name` | chemin | texte | oui |  |
| `version` | chemin | entier | oui |  |

**Description** (reprise de api.md) :

Réimporte ce fichier comme nouveau dataset (nom libre suivant celui d'origine, ex. `ventes-3`) : `201`
`{"dataset_id"}`, pour réentraîner à l'identique.

### GET /api/v1/models/{name}

- **Rôles** : `lecteur`, `data_analyst`, `admin`
- **Succès** : `200` (JSON)
- **Erreurs** : `401`, `403`, `404`, `422`, `429`

**Paramètres** :

| Nom | Où | Type | Obligatoire | Défaut |
|---|---|---|---|---|
| `name` | chemin | texte | oui |  |
| `version` | requête | entier | non |  |

**Description** (reprise de api.md) :

Ce qu'il faut envoyer : `{name, version, promoted, task, target, algorithm, classes, columns, example}`.
`columns` reprend `features` de la fiche (type, plage, valeurs connues) ; `classes` vaut `null` en régression.
`example` est un corps de requête prêt à l'emploi pour `POST /api/v1/predict/{name}` (valeurs typiques de
l'entraînement). `404` si le modèle ou la version n'existe pas.

## Ensembles

### POST /api/v1/ensembles

- **Rôles** : `data_analyst`, `admin`
- **Succès** : `202` (JSON)
- **Erreurs** : `400`, `401`, `403`, `404`, `422`, `429`

**Corps** (JSON, obligatoire) :

| Champ | Type | Obligatoire | Défaut | Contraintes |
|---|---|---|---|---|
| `model_name` | texte | oui |  | 1 caractère(s) au moins |
| `reference` | objet `ModelRef` | oui |  |  |
| `members` | liste de objet `EnsembleMember` | oui |  |  |

Objet `ModelRef` :

| Champ | Type | Obligatoire | Défaut | Contraintes |
|---|---|---|---|---|
| `name` | texte | oui |  |  |
| `version` | entier | oui |  |  |

Objet `EnsembleMember` :

| Champ | Type | Obligatoire | Défaut | Contraintes |
|---|---|---|---|---|
| `name` | texte | non |  |  |
| `version` | entier | non |  |  |
| `algorithm` | texte | non |  |  |
| `params` | objet | non | `{}` |  |

**Description** (reprise de api.md) :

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

## Tests A/B

### GET /api/v1/models/{name}/ab-tests

- **Rôles** : `lecteur`, `data_analyst`, `admin`
- **Succès** : `200` (JSON)
- **Erreurs** : `401`, `403`, `422`, `429`

**Paramètres** :

| Nom | Où | Type | Obligatoire | Défaut |
|---|---|---|---|---|
| `name` | chemin | texte | oui |  |

**Description** (reprise de api.md) :

Tests du modèle, le plus récent d'abord.

### POST /api/v1/models/{name}/ab-tests

- **Rôles** : `data_analyst`, `admin`
- **Succès** : `201` (JSON)
- **Erreurs** : `400`, `401`, `403`, `422`, `429`

**Paramètres** :

| Nom | Où | Type | Obligatoire | Défaut |
|---|---|---|---|---|
| `name` | chemin | texte | oui |  |

**Corps** (JSON, obligatoire) :

| Champ | Type | Obligatoire | Défaut | Contraintes |
|---|---|---|---|---|
| `candidate_version` | entier | oui |  |  |
| `share` | nombre | non | `0.1` |  |
| `control_version` | entier | non |  |  |

**Description** (reprise de api.md) :

Corps `{candidate_version, share?, control_version?}` (`share` : 0,1 par défaut) : `201` avec le test. `400`
si un test est déjà en cours, si les deux versions sont identiques ou ne prédisent pas la même cible.

### POST /api/v1/ab-tests/{test_id}/stop

- **Rôles** : `data_analyst`, `admin`
- **Succès** : `200` (JSON)
- **Erreurs** : `401`, `403`, `422`, `429`

**Paramètres** :

| Nom | Où | Type | Obligatoire | Défaut |
|---|---|---|---|---|
| `test_id` | chemin | entier | oui |  |

**Corps** (JSON, obligatoire) :

| Champ | Type | Obligatoire | Défaut | Contraintes |
|---|---|---|---|---|
| `promote` | booléen | non | `false` |  |

**Description** (reprise de api.md) :

Corps `{"promote": true}` pour faire de la version candidate la version par défaut, sinon `{}`.

### POST /api/v1/ab-tests/{test_id}/feedback

- **Rôles** : `lecteur`, `data_analyst`, `admin`
- **Succès** : `200` (JSON)
- **Erreurs** : `401`, `403`, `422`, `429`

**Paramètres** :

| Nom | Où | Type | Obligatoire | Défaut |
|---|---|---|---|---|
| `test_id` | chemin | entier | oui |  |

**Corps** (JSON, obligatoire) :

| Champ | Type | Obligatoire | Défaut | Contraintes |
|---|---|---|---|---|
| `items` | liste de objet | oui |  |  |

**Description** (reprise de api.md) :

Vraies valeurs connues après coup : `{"items": [{"arm", "prediction", "actual"}]}` (10 000 au plus) ; renvoie
le test à jour. Classification : la prédiction est juste si elle est égale à `actual` ; régression : nombres.

### GET /api/v1/ab-tests/{test_id}

- **Rôles** : `lecteur`, `data_analyst`, `admin`
- **Succès** : `200` (JSON)
- **Erreurs** : `401`, `403`, `422`, `429`

**Paramètres** :

| Nom | Où | Type | Obligatoire | Défaut |
|---|---|---|---|---|
| `test_id` | chemin | entier | oui |  |

**Description** (reprise de api.md) :

Un test, compteurs à jour.

## Commentaires

### GET /api/v1/models/{name}/comments

- **Rôles** : `lecteur`, `data_analyst`, `admin`
- **Succès** : `200` (JSON)
- **Erreurs** : `401`, `403`, `422`, `429`

**Paramètres** :

| Nom | Où | Type | Obligatoire | Défaut |
|---|---|---|---|---|
| `name` | chemin | texte | oui |  |
| `version` | requête | entier | non |  |

**Description** (reprise de api.md) :

Commentaires de toutes les versions, du plus ancien au plus récent (`?version=N` pour une seule).

### POST /api/v1/models/{name}/{version}/comments

- **Rôles** : `lecteur`, `data_analyst`, `admin`
- **Succès** : `201` (JSON)
- **Erreurs** : `401`, `403`, `404`, `422`, `429`

**Paramètres** :

| Nom | Où | Type | Obligatoire | Défaut |
|---|---|---|---|---|
| `name` | chemin | texte | oui |  |
| `version` | chemin | entier | oui |  |

**Corps** (JSON, obligatoire) :

| Champ | Type | Obligatoire | Défaut | Contraintes |
|---|---|---|---|---|
| `text` | texte | oui |  |  |

**Description** (reprise de api.md) :

Corps `{"text": "..."}` (1 à 2000 caractères, espaces de bord retirés) : `201` avec le commentaire, auteur =
compte connecté. `404` si la version n'existe pas.

### DELETE /api/v1/comments/{comment_id}

- **Rôles** : `lecteur`, `data_analyst`, `admin`
- **Succès** : `204` (sans corps)
- **Erreurs** : `401`, `403`, `422`, `429`

**Paramètres** :

| Nom | Où | Type | Obligatoire | Défaut |
|---|---|---|---|---|
| `comment_id` | chemin | entier | oui |  |

**Description** (reprise de api.md) :

`204`. Réservé à l'auteur et aux administrateurs quand l'authentification est activée (`403` sinon).

## Planifications

### GET /api/v1/schedules

- **Rôles** : `lecteur`, `data_analyst`, `admin`
- **Succès** : `200` (JSON)
- **Erreurs** : `401`, `403`, `429`

**Description** (reprise de api.md) :

Toutes les planifications.

### GET /api/v1/models/{name}/schedules

- **Rôles** : `lecteur`, `data_analyst`, `admin`
- **Succès** : `200` (JSON)
- **Erreurs** : `401`, `403`, `422`, `429`

**Paramètres** :

| Nom | Où | Type | Obligatoire | Défaut |
|---|---|---|---|---|
| `name` | chemin | texte | oui |  |

**Description** (reprise de api.md) :

Planifications d'un modèle.

### POST /api/v1/models/{name}/schedules

- **Rôles** : `data_analyst`, `admin`
- **Succès** : `201` (JSON)
- **Erreurs** : `400`, `401`, `403`, `404`, `422`, `429`

**Paramètres** :

| Nom | Où | Type | Obligatoire | Défaut |
|---|---|---|---|---|
| `name` | chemin | texte | oui |  |

**Corps** (JSON, obligatoire) :

| Champ | Type | Obligatoire | Défaut | Contraintes |
|---|---|---|---|---|
| `dataset_id` | texte | non |  |  |
| `source` | texte | non |  |  |
| `every_days` | entier | non |  |  |
| `hour` | entier | non |  |  |
| `tz` | texte | non |  |  |
| `only_new` | booléen | non |  |  |
| `enabled` | booléen | non |  |  |

**Description** (reprise de api.md) :

Crée une planification. Corps : `{"dataset_id", "source"?, "every_days"?, "hour"?, "tz"?, "only_new"?,
"enabled"?}`. `source` : `dataset` (défaut, toujours ce dataset) ou `latest` (le plus récent import du même
fichier : « ventes », « ventes-2 »… ; avec `only_new`, vrai par défaut, le passage est sauté si rien de neuf
n'est arrivé). `every_days` entre 1 et 365 (défaut 7), `hour` entre 0 et 23 (défaut 3), `tz` : fuseau IANA
(défaut `UTC`). Réponse `201` : la planification. `400` si une valeur est invalide, `404` si le modèle ou le
dataset n'existe pas. Renommer le modèle met ses planifications à jour ; supprimer toutes ses versions les
supprime.

### PATCH /api/v1/schedules/{sched_id}

- **Rôles** : `data_analyst`, `admin`
- **Succès** : `200` (JSON)
- **Erreurs** : `401`, `403`, `404`, `422`, `429`

**Paramètres** :

| Nom | Où | Type | Obligatoire | Défaut |
|---|---|---|---|---|
| `sched_id` | chemin | entier | oui |  |

**Corps** (JSON, obligatoire) :

| Champ | Type | Obligatoire | Défaut | Contraintes |
|---|---|---|---|---|
| `dataset_id` | texte | non |  |  |
| `source` | texte | non |  |  |
| `every_days` | entier | non |  |  |
| `hour` | entier | non |  |  |
| `tz` | texte | non |  |  |
| `only_new` | booléen | non |  |  |
| `enabled` | booléen | non |  |  |

**Description** (reprise de api.md) :

Modifie une planification (mêmes champs, tous facultatifs ; `enabled: false` la suspend). La date du prochain
passage est recalculée si la fréquence, l'heure ou le fuseau changent, ou à la réactivation. `404` si inconnue.

### DELETE /api/v1/schedules/{sched_id}

- **Rôles** : `data_analyst`, `admin`
- **Succès** : `204` (sans corps)
- **Erreurs** : `401`, `403`, `422`, `429`

**Paramètres** :

| Nom | Où | Type | Obligatoire | Défaut |
|---|---|---|---|---|
| `sched_id` | chemin | entier | oui |  |

**Description** (reprise de api.md) :

Supprime la planification (`204`).

### POST /api/v1/schedules/{sched_id}/run

- **Rôles** : `data_analyst`, `admin`
- **Succès** : `200` (JSON)
- **Erreurs** : `401`, `403`, `422`, `429`

**Paramètres** :

| Nom | Où | Type | Obligatoire | Défaut |
|---|---|---|---|---|
| `sched_id` | chemin | entier | oui |  |

**Description** (reprise de api.md) :

Fait un passage tout de suite, sans changer la date du suivant. Réponse : la planification (`last_status`,
`last_job_id` à suivre avec `GET /api/v1/jobs/{job_id}`).

## Prédiction

### POST /api/v1/predict/{name}/{version}

- **Rôles** : `lecteur`, `data_analyst`, `admin`
- **Succès** : `200` (JSON)
- **Erreurs** : `400`, `401`, `403`, `422`, `429`

**Paramètres** :

| Nom | Où | Type | Obligatoire | Défaut |
|---|---|---|---|---|
| `name` | chemin | texte | oui |  |
| `version` | chemin | entier | oui |  |

**Corps** (JSON, obligatoire) :

| Champ | Type | Obligatoire | Défaut | Contraintes |
|---|---|---|---|---|
| `rows` | liste de objet | oui |  |  |

**Description** (reprise de api.md) :

Corps `{"rows": [{"colonne": valeur, ...}]}`. Renvoie `predictions`, `probabilities` (classification,
sinon `null`) et `warnings`. Erreurs bloquantes (`400`) : colonnes manquantes, valeur non numérique,
ligne entièrement vide, date illisible. Avertissements : valeur vide (remplacée par la médiane ou la valeur la plus
fréquente de l'entraînement), valeur ou date hors de la plage vue à l'entraînement, catégorie inconnue. La virgule
décimale est acceptée.

### POST /api/v1/predict/{name}

- **Rôles** : `lecteur`, `data_analyst`, `admin`
- **Succès** : `200` (JSON)
- **Erreurs** : `400`, `401`, `403`, `404`, `422`, `429`

**Paramètres** :

| Nom | Où | Type | Obligatoire | Défaut |
|---|---|---|---|---|
| `name` | chemin | texte | oui |  |
| `version` | requête | entier | non |  |

**Corps** (JSON, obligatoire) :

| Champ | Type | Obligatoire | Défaut | Contraintes |
|---|---|---|---|---|
| `row` | objet | non |  |  |
| `rows` | liste de objet | non |  |  |
| `ab_key` | texte | non |  |  |

**Description** (reprise de api.md) :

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

### POST /api/v1/explain/{name}/{version}

- **Rôles** : `lecteur`, `data_analyst`, `admin`
- **Succès** : `200` (JSON)
- **Erreurs** : `400`, `401`, `403`, `422`, `429`

**Paramètres** :

| Nom | Où | Type | Obligatoire | Défaut |
|---|---|---|---|---|
| `name` | chemin | texte | oui |  |
| `version` | chemin | entier | oui |  |

**Corps** (JSON, obligatoire) :

| Champ | Type | Obligatoire | Défaut | Contraintes |
|---|---|---|---|---|
| `row` | objet | oui |  |  |

**Description** (reprise de api.md) :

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

- **Rôles** : `lecteur`, `data_analyst`, `admin`
- **Succès** : `200` (JSON)
- **Erreurs** : `401`, `403`, `422`, `429`

**Paramètres** :

| Nom | Où | Type | Obligatoire | Défaut |
|---|---|---|---|---|
| `name` | chemin | texte | oui |  |
| `version` | chemin | entier | oui |  |
| `sheet` | requête | texte | non |  |

**Corps** (multipart (`multipart/form-data`), obligatoire) :

| Champ | Type | Obligatoire | Défaut | Contraintes |
|---|---|---|---|---|
| `file` | fichier | oui |  |  |

**Description** (reprise de api.md) :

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

### GET /api/v1/models/{name}/drift-alerts

- **Rôles** : `lecteur`, `data_analyst`, `admin`
- **Succès** : `200` (JSON)
- **Erreurs** : `401`, `403`, `422`, `429`

**Paramètres** :

| Nom | Où | Type | Obligatoire | Défaut |
|---|---|---|---|---|
| `name` | chemin | texte | oui |  |
| `all` | requête | booléen | non | `false` |
| `limit` | requête | entier | non | `50` |

**Description** (reprise de api.md) :

Alertes d'un modèle (mêmes paramètres).

### POST /api/v1/models/{name}/drift-alerts/ack

- **Rôles** : `lecteur`, `data_analyst`, `admin`
- **Succès** : `200` (JSON)
- **Erreurs** : `401`, `403`, `422`, `429`

**Paramètres** :

| Nom | Où | Type | Obligatoire | Défaut |
|---|---|---|---|---|
| `name` | chemin | texte | oui |  |

**Description** (reprise de api.md) :

Marque comme vues les alertes du modèle : `{"acknowledged": n}`. Elles restent visibles avec `?all=true`.

### GET /api/v1/drift-alerts

- **Rôles** : `lecteur`, `data_analyst`, `admin`
- **Succès** : `200` (JSON)
- **Erreurs** : `401`, `403`, `422`, `429`

**Paramètres** :

| Nom | Où | Type | Obligatoire | Défaut |
|---|---|---|---|---|
| `all` | requête | booléen | non | `false` |
| `limit` | requête | entier | non | `50` |

**Description** (reprise de api.md) :

Alertes de tous les modèles, les plus récentes d'abord : non vues seulement, sauf `?all=true` ; `?limit=` (50).

## Temps réel

### GET /api/v1/realtime/status

- **Rôles** : `lecteur`, `data_analyst`, `admin`
- **Succès** : `200` (JSON)
- **Erreurs** : `401`, `403`, `429`

**Description** (reprise de api.md) :

État du temps réel pour le tableau de bord : `devices` (pour chaque robot : `online`, `websocket_connections`,
`sources`, `last_seen`, `age_s`, `received`, `rate_hz`, `predictions`, `errors`, `last_error`,
`last_prediction`, `streams` avec dernières `values` et `history` des 60 dernières valeurs numériques),
`mqtt` (`enabled`, `state` : `disabled`, `connecting`, `connected`, `disconnected` ou `error`, `host`, `port`,
`prefix`, `error`), `storage` (`enabled`, `keep_days`, `queued`, `stored`, `dropped`, `lost`), `received`,
`predictions`, `errors`. Remis à zéro au redémarrage du serveur.

### GET /api/v1/realtime/samples

- **Rôles** : `data_analyst`, `admin`
- **Succès** : `200` (JSON)
- **Erreurs** : `401`, `403`, `422`, `429`

**Paramètres** :

| Nom | Où | Type | Obligatoire | Défaut |
|---|---|---|---|---|
| `device` | requête | texte | non |  |
| `stream` | requête | texte | non |  |
| `limit` | requête | entier | non | `100` |
| `before` | requête | entier | non |  |

**Description** (reprise de api.md) :

Mesures enregistrées, les plus récentes d'abord : `{items: [{id, at, device, stream, source, ts, data}], more,
streams: [{device, stream, count}]}`. Filtres facultatifs `device`, `stream` ; `limit` (100 par défaut,
1000 au plus) ; `before` (id de la dernière mesure lue, page suivante).

### DELETE /api/v1/realtime/samples

- **Rôles** : `data_analyst`, `admin`
- **Succès** : `200` (JSON)
- **Erreurs** : `401`, `403`, `422`, `429`

**Paramètres** :

| Nom | Où | Type | Obligatoire | Défaut |
|---|---|---|---|---|
| `device` | requête | texte | non |  |
| `stream` | requête | texte | non |  |

**Description** (reprise de api.md) :

Efface les mesures enregistrées (toutes, ou celles de `device` et/ou `stream`) : `{"deleted": n}`.

### POST /api/v1/realtime/datasets

- **Rôles** : `data_analyst`, `admin`
- **Succès** : `201` (JSON)
- **Erreurs** : `400`, `401`, `403`, `422`, `429`

**Corps** (JSON, obligatoire) :

| Champ | Type | Obligatoire | Défaut | Contraintes |
|---|---|---|---|---|
| `device` | texte | oui |  |  |
| `stream` | texte | non |  |  |
| `name` | texte | non |  | 100 caractères au plus |
| `since` | texte | non |  |  |
| `until` | texte | non |  |  |

**Description** (reprise de api.md) :

Crée un dataset CSV à partir des mesures d'un robot, pour entraîner un modèle. Corps :
`{"device", "stream", "name", "since", "until"}` (seul `device` est obligatoire ; `since` et `until` : dates ISO
de réception, `until` exclue). Une ligne par mesure : colonnes `at`, `ts` (si le robot en envoie), `stream` (si
tous les flux sont pris), puis une colonne par valeur. Réponse `201` : `{id, n_rows, columns}`. `400` si aucune
mesure ne correspond ou au-delà de 500 000 lignes.

### POST /api/v1/realtime/devices/{device}/command

- **Rôles** : `data_analyst`, `admin`
- **Succès** : `200` (JSON)
- **Erreurs** : `401`, `403`, `409`, `422`, `429`

**Paramètres** :

| Nom | Où | Type | Obligatoire | Défaut |
|---|---|---|---|---|
| `device` | chemin | texte | oui |  |

**Corps** (JSON, obligatoire) :

| Champ | Type | Obligatoire | Défaut | Contraintes |
|---|---|---|---|---|
| `name` | texte | oui |  | 1 caractère(s) au moins ; 100 caractères au plus |
| `data` | libre | non |  |  |

**Description** (reprise de api.md) :

Envoie `{"type": "command", "id", "name", "data", "at"}` au robot : sur chacune de ses connexions WebSocket
et, si le pont est connecté, sur le topic MQTT `<préfixe>/<robot>/cmd` (QoS 1). Corps : `{"name": "stop",
"data": {...}}` (`data` facultatif). Réponse : `{id, websocket: nombre de connexions servies, mqtt: true ou
false}`. `409` si le robot n'est joignable par aucune des deux voies.

## Webhooks

### GET /api/v1/webhooks

- **Rôles** : `admin`
- **Succès** : `200` (JSON)
- **Erreurs** : `401`, `403`, `429`

**Description** (reprise de api.md) :

`{"events": {identifiant: libellé}, "items": [webhook…]}`.

### POST /api/v1/webhooks

- **Rôles** : `admin`
- **Succès** : `201` (JSON)
- **Erreurs** : `400`, `401`, `403`, `422`, `429`

**Corps** (JSON, obligatoire) :

| Champ | Type | Obligatoire | Défaut | Contraintes |
|---|---|---|---|---|
| `name` | texte | non |  |  |
| `url` | texte | non |  |  |
| `events` | liste de texte | non |  |  |
| `enabled` | booléen | non |  |  |
| `new_secret` | booléen | non |  |  |

**Description** (reprise de api.md) :

Corps `{name, url, events, enabled?}` (`url` en `http://` ou `https://`, au moins un événement). `201` avec le
webhook, son secret tiré au hasard. Avec `MLHUB_PUBLIC=1` (ou `MLHUB_WEBHOOK_ALLOW_PRIVATE=0`), `400` si
l'adresse vise le serveur lui-même, un réseau privé ou une adresse réservée (le nom est résolu, et vérifié de
nouveau à chaque envoi ; les redirections ne sont pas suivies).

### PATCH /api/v1/webhooks/{hook_id}

- **Rôles** : `admin`
- **Succès** : `200` (JSON)
- **Erreurs** : `401`, `403`, `404`, `422`, `429`

**Paramètres** :

| Nom | Où | Type | Obligatoire | Défaut |
|---|---|---|---|---|
| `hook_id` | chemin | entier | oui |  |

**Corps** (JSON, obligatoire) :

| Champ | Type | Obligatoire | Défaut | Contraintes |
|---|---|---|---|---|
| `name` | texte | non |  |  |
| `url` | texte | non |  |  |
| `events` | liste de texte | non |  |  |
| `enabled` | booléen | non |  |  |
| `new_secret` | booléen | non |  |  |

**Description** (reprise de api.md) :

Mêmes champs, tous facultatifs ; `"new_secret": true` tire un nouveau secret. `404` si inconnu.

### DELETE /api/v1/webhooks/{hook_id}

- **Rôles** : `admin`
- **Succès** : `204` (sans corps)
- **Erreurs** : `401`, `403`, `422`, `429`

**Paramètres** :

| Nom | Où | Type | Obligatoire | Défaut |
|---|---|---|---|---|
| `hook_id` | chemin | entier | oui |  |

**Description** (reprise de api.md) :

`204`.

### POST /api/v1/webhooks/{hook_id}/test

- **Rôles** : `admin`
- **Succès** : `200` (JSON)
- **Erreurs** : `401`, `403`, `422`, `429`

**Paramètres** :

| Nom | Où | Type | Obligatoire | Défaut |
|---|---|---|---|---|
| `hook_id` | chemin | entier | oui |  |

**Description** (reprise de api.md) :

Envoie tout de suite un événement `ping` (sans second essai) : `{"status": code HTTP ou null, "error"}`.
