# Guide d'administration

Ce guide s'adresse à la personne qui installe ML Hub et gère ses comptes : activer la connexion, créer les
comptes et leurs rôles, distribuer les clés d'API, régler la limitation du débit, configurer les webhooks,
importer des modèles venus d'ailleurs et surveiller l'activité. L'installation elle-même est décrite dans le
[README](../README.md) et dans [containers.md](containers.md) ; l'utilisation courante dans le
[guide utilisateur](guide-utilisateur.md).

## 1. Activer la connexion et les rôles

Par défaut, ML Hub n'a **pas de comptes** : tout le monde peut tout faire, ce qui convient à un usage sur un
seul poste (les ports ne sont ouverts que sur `127.0.0.1`). Avant d'ouvrir l'application à d'autres
personnes ou au réseau, active l'authentification : un modèle importé peut exécuter du code sur le serveur.

1. Dans le fichier `.env` à côté de `compose.yaml`, ajoute :

   ```
   MLHUB_AUTH=1
   MLHUB_ADMIN_PASSWORD=un-mot-de-passe-de-8-caracteres-ou-plus
   ```

   Hors conteneur, définis les mêmes variables avant de lancer `uvicorn` (PowerShell :
   `$env:MLHUB_AUTH = "1"`).
2. Redémarre : `podman compose up -d`. Au premier démarrage avec `MLHUB_AUTH` et aucun compte, le serveur crée
   l'administrateur **`admin`** avec le mot de passe de `MLHUB_ADMIN_PASSWORD`.
3. Sans `MLHUB_ADMIN_PASSWORD`, le mot de passe est **tiré au hasard** et écrit une seule fois dans le journal
   du backend :

   ```powershell
   podman compose logs backend | Select-String "premier compte"
   ```

4. Connecte-toi avec `admin`, puis change le mot de passe dans **Mon compte** (ton nom, en bas du menu).
   Retire ensuite `MLHUB_ADMIN_PASSWORD` du fichier `.env`.

Une fois l'authentification active, l'interface demande de se connecter et chaque appel à l'API exige un
jeton de connexion ou une clé d'API (réponse `401` sinon).

### Réglages de la connexion

| Variable | Par défaut | Rôle |
|---|---|---|
| `MLHUB_AUTH` | `0` | `1` (ou `true`, `yes`, `on`) : connexion obligatoire, rôles appliqués |
| `MLHUB_ADMIN_PASSWORD` | vide | mot de passe du compte `admin` créé au premier démarrage |
| `MLHUB_JWT_SECRET` | vide | secret de signature des jetons ; vide : tiré au hasard et gardé dans la base |
| `MLHUB_JWT_HOURS` | `12` | durée de validité d'une connexion, en heures (à ajouter dans `compose.yaml` si besoin) |

Les jetons sont des JWT signés HS256. Changer `MLHUB_JWT_SECRET` déconnecte tout le monde. Changer le mot de
passe d'un compte invalide les jetons donnés avant ce changement.

## 2. Rôles

| Rôle | Identifiant | Peut |
|---|---|---|
| lecteur | `lecteur` | consulter les modèles (liste, fiche, historique, rapport), le tableau de bord, prédire, expliquer une prédiction, commenter |
| data analyst | `data_analyst` | en plus : importer et supprimer des datasets, entraîner, réentraîner, planifier, comparer, créer des ensembles, lancer des tests A/B, promouvoir, renommer, exporter et supprimer des modèles |
| administrateur | `admin` | tout, dont les pages **Utilisateurs**, **Activité** et **Webhooks**, et l'import de modèles |

Le rôle est relu à chaque requête : un changement s'applique immédiatement, même pour une personne déjà
connectée. Une action refusée répond `403` avec un message qui cite le rôle. Le détail route par route est
dans [api-reference.md](api-reference.md) (colonne « Rôles »).

## 3. Gérer les comptes

### Depuis l'interface (page « Utilisateurs »)

- **Créer** : « Nouveau compte » → nom d'utilisateur, rôle, mot de passe facultatif (8 caractères au moins).
  Sans mot de passe, le compte ne peut se servir que de clés d'API : c'est le bon choix pour un programme.
- **Changer le rôle**, **désactiver** ou **réactiver** un compte : directement dans le tableau. Un compte
  désactivé ne peut plus se connecter et ses clés sont refusées.
- **Mot de passe…** : remet le mot de passe à zéro (la personne le change ensuite dans « Mon compte »).
- **Supprimer** : retire le compte et ses clés ; les modèles et datasets qu'il a créés restent.
- Le **dernier administrateur actif** ne peut être ni rétrogradé, ni désactivé, ni supprimé.

### En ligne de commande (`manage.py`)

Utile pour le premier administrateur ou en dépannage. La commande utilise la même base que le serveur
(`DATABASE_URL`, sinon SQLite dans le dossier de stockage).

| Commande | Effet |
|---|---|
| `python manage.py create-user <nom> [--role admin\|data_analyst\|lecteur]` | crée le compte (rôle `admin` par défaut), propose un mot de passe et affiche une première clé d'API |
| `python manage.py set-password <nom>` | demande un nouveau mot de passe (deux fois, sans écho) |
| `python manage.py create-key <nom> [--name "script de paie"]` | crée une clé d'API pour ce compte et l'affiche |
| `python manage.py list` | liste les comptes et leurs clés (sans les clés elles-mêmes) |

En conteneur, préfixe par `podman compose exec backend`, par exemple :

```powershell
podman compose exec backend python manage.py set-password admin
```

Mot de passe oublié par le seul administrateur : c'est la commande `set-password` qui le remet.

Les comptes vivent dans la base : ceux de PostgreSQL (conteneurs) et ceux de SQLite (lancement classique) sont
distincts.

## 4. Clés d'API

Une clé d'API permet à un programme (script, autre application, [client Python](../clients/python/README.md))
d'appeler l'API avec l'en-tête `X-API-Key`. Elle a les droits du compte auquel elle appartient.

- Chaque personne crée et révoque ses clés dans **Mon compte**. Un administrateur gère celles de tous les
  comptes dans **Utilisateurs** (« Générer une clé pour ce compte », « Révoquer »).
- La clé (qui commence par `mlh_`) n'est **affichée qu'une fois**, à sa création. La base n'en garde que
  l'empreinte SHA-256 et le début (colonne « Début »), pour la reconnaître.
- Bonne pratique : un compte sans mot de passe, au rôle le plus faible possible (souvent `lecteur` pour un
  programme qui ne fait que prédire), et une clé par programme, pour pouvoir en révoquer une sans gêner les
  autres.
- La colonne « Dernière utilisation » est mise à jour au plus une fois par minute ; « Dernière minute »
  montre l'usage courant face à la limite.

## 5. Limitation du débit

Chaque clé d'API est limitée à **`MLHUB_RATE_LIMIT` requêtes par minute** (1000 par défaut ; `0` : sans
limite), sur une fenêtre glissante de 60 secondes. Au-delà, l'API répond `429` avec les en-têtes
`Retry-After` (secondes à attendre) et `X-RateLimit-Limit`.

- L'interface (connexion par mot de passe) n'est pas limitée.
- Le compteur est en mémoire, par processus du backend : il repart de zéro au redémarrage.
- Le premier refus de chaque minute pour une clé est noté dans **Activité** (statut `429`) ; les suivants ne
  le sont pas, pour ne pas remplir le journal.
- Pour changer la limite : `MLHUB_RATE_LIMIT=300` dans `.env`, ajouté à la section `environment` du service
  `backend` de `compose.yaml` s'il n'y figure pas, puis `podman compose up -d`.

## 6. Journal d'activité (page « Activité »)

Chaque action qui change quelque chose est notée avec le compte, la date, la cible et le résultat :
entraînements, modèles enregistrés, prédictions (avec le nombre de lignes), suppressions, exports et imports,
comptes et clés, connexions réussies ou refusées, accès refusés (en rouge), passages planifiés, alertes de
dérive, échecs de webhooks. Les simples consultations ne sont pas notées, ni les mots de passe, clés ou
contenus de fichiers.

- Filtres : par utilisateur, par action, ou **refus seulement** (`401` / `403`) pour repérer une tentative
  d'accès.
- Conservation : `MLHUB_AUDIT_DAYS` jours (365 par défaut, `0` : sans limite).
- Par l'API : `GET /api/v1/audit` (voir [api-reference.md](api-reference.md#get-apiv1audit)).

Quand l'authentification est éteinte, la page est ouverte à tous et le champ utilisateur est vide.

## 7. Webhooks (page « Webhooks »)

Un webhook fait appeler une adresse HTTP(S) de ton choix quand un événement survient, par exemple pour
prévenir un canal de discussion ou déclencher un traitement.

| Événement | Quand |
|---|---|
| `train.succeeded` | un entraînement, réentraînement, ensemble ou passage planifié se termine avec une nouvelle version |
| `train.failed` | un entraînement se termine en erreur ou est annulé |
| `drift.alert` | une alerte de dérive est enregistrée sur les prédictions d'un modèle |

1. Donne un nom, l'adresse (`http://` ou `https://`) et coche au moins un événement.
2. **Tester** envoie tout de suite un événement `ping` et affiche le code HTTP reçu.
3. Le tableau montre le dernier envoi (date, événement, résultat). Un webhook peut être suspendu sans être
   supprimé.

**Envoi** : `POST` JSON `{"event", "sent_at", "data"}`, en arrière-plan, délai de 10 s. Sans réponse ou avec
une réponse `5xx`, un second essai a lieu 5 s plus tard ; un échec définitif est noté `webhook_failed` dans
**Activité**.

**Signature** : chaque envoi porte l'en-tête `X-MLHub-Signature: sha256=<HMAC-SHA256 du corps avec le
secret>` (et `X-MLHub-Event`). **Voir le secret** l'affiche ; **Nouveau secret** en tire un autre. Côté
destinataire, vérifier la signature sur le corps brut, avant de le décoder : les deux récepteurs plus bas
le font. Garde le secret (`whsec_…`) hors du code, dans une variable d'environnement (`MLHUB_WEBHOOK_SECRET`
ici).

### Exemples de corps reçus

Contenu de `data` : pour un entraînement, `{job_id, status, model_name, algorithm, dataset, target, user,
schedule, started_at, finished_at, result | error}` ; pour une alerte, l'alerte elle-même. Détails :
[api.md](api.md#webhooks-administrateurs). `sent_at` est une date ISO ; `started_at` et `finished_at` sont des
horodatages Unix (secondes) ; `schedule` est l'identifiant du réentraînement planifié, ou `null`.

`train.succeeded` (`status` vaut `done`, `result` donne la version créée) :

```json
{
  "event": "train.succeeded",
  "sent_at": "2026-12-12T09:14:03",
  "data": {
    "job_id": "8f3a1c2b9d04",
    "status": "done",
    "model_name": "churn",
    "algorithm": "random_forest",
    "dataset": "clients-2026",
    "target": "churn",
    "user": "alice",
    "schedule": null,
    "started_at": 1797066830.41,
    "finished_at": 1797066843.07,
    "result": {"name": "churn", "version": 4, "algorithm": "random_forest"}
  }
}
```

`train.failed` (`status` vaut `error` ou `cancelled`, `error` remplace `result`) :

```json
{
  "event": "train.failed",
  "sent_at": "2026-12-12T09:20:41",
  "data": {
    "job_id": "c71e04aa5f92",
    "status": "error",
    "model_name": "churn",
    "algorithm": "gradient_boosting",
    "dataset": "clients-2026",
    "target": "churn",
    "user": "alice",
    "schedule": 3,
    "started_at": 1797067220.12,
    "finished_at": 1797067241.55,
    "error": "La colonne cible « churn » est absente du fichier."
  }
}
```

`drift.alert` (`level` vaut `forte` ou `modérée` ; `source` vaut `lot` pour un envoi d'au moins 30 lignes,
`flux` pour les petits envois cumulés ; `psi` est `null` quand la colonne est jugée sur `share`, la part
de valeurs hors plage ou inconnues) :

```json
{
  "event": "drift.alert",
  "sent_at": "2026-12-12T10:02:17",
  "data": {
    "id": 12,
    "at": "2026-12-12T10:02:17",
    "model_name": "churn",
    "version": 4,
    "level": "forte",
    "n_rows": 500,
    "source": "flux",
    "username": "api-crm",
    "columns": [
      {"name": "anciennete_mois", "level": "forte", "psi": 0.41, "share": null,
       "detail": "médiane 3 contre 18 à l'entraînement"},
      {"name": "region", "level": "modérée", "psi": 0.17, "share": null,
       "detail": "« Nord » : 46 % des lignes contre 22 %"}
    ]
  }
}
```

Le bouton **Tester** envoie `{"event": "ping", "sent_at": "…", "data": {"message": "Essai depuis ML Hub",
"user": "…"}}`, signé de la même façon : un récepteur doit y répondre `2xx`.

### Récepteur en Python (Flask)

```python
import hashlib
import hmac
import os

from flask import Flask, abort, request

WEBHOOK_SECRET = os.environ["MLHUB_WEBHOOK_SECRET"]   # whsec_…, affiché par « Voir le secret »

app = Flask(__name__)


def signature_valide(corps: bytes, entete: str) -> bool:
    attendu = "sha256=" + hmac.new(WEBHOOK_SECRET.encode("utf-8"), corps, hashlib.sha256).hexdigest()
    return hmac.compare_digest(attendu, entete or "")


@app.post("/webhook")
def webhook():
    corps = request.get_data()   # corps brut, tel qu'il a été signé
    if not signature_valide(corps, request.headers.get("X-MLHub-Signature", "")):
        abort(401)
    payload = request.get_json()
    event, data = payload["event"], payload["data"]

    if event == "train.succeeded":
        r = data["result"]
        print(f"Nouvelle version : {r['name']} v{r['version']} ({r['algorithm']})")
    elif event == "train.failed":
        print(f"Entraînement {data['job_id']} de {data['model_name']} : {data['status']} – {data['error']}")
    elif event == "drift.alert":
        colonnes = ", ".join(c["name"] for c in data["columns"])
        print(f"Dérive {data['level']} sur {data['model_name']} v{data['version']} : {colonnes}")
    elif event == "ping":
        print("Essai reçu depuis ML Hub")
    # Répondre vite (moins de 10 s) : un traitement long doit partir en arrière-plan.
    return "", 204


if __name__ == "__main__":
    app.run(port=5001)
```

### Récepteur en Node.js (Express)

Le corps doit être lu brut (`express.raw`) : un `express.json()` placé avant le décoderait et la signature ne
pourrait plus être recalculée à l'identique.

```javascript
const crypto = require("node:crypto");
const express = require("express");

const WEBHOOK_SECRET = process.env.MLHUB_WEBHOOK_SECRET; // whsec_…, affiché par « Voir le secret »

function signatureValide(corps, entete) {
  const attendu = Buffer.from(
    "sha256=" + crypto.createHmac("sha256", WEBHOOK_SECRET).update(corps).digest("hex")
  );
  const recu = Buffer.from(entete || "");
  // timingSafeEqual exige deux tampons de même longueur
  return recu.length === attendu.length && crypto.timingSafeEqual(recu, attendu);
}

const app = express();

app.post("/webhook", express.raw({ type: "application/json" }), (req, res) => {
  if (!signatureValide(req.body, req.get("X-MLHub-Signature"))) {
    return res.sendStatus(401);
  }
  const { event, data } = JSON.parse(req.body.toString("utf8"));

  switch (event) {
    case "train.succeeded":
      console.log(`Nouvelle version : ${data.result.name} v${data.result.version} (${data.result.algorithm})`);
      break;
    case "train.failed":
      console.log(`Entraînement ${data.job_id} de ${data.model_name} : ${data.status} – ${data.error}`);
      break;
    case "drift.alert":
      console.log(`Dérive ${data.level} sur ${data.model_name} v${data.version} : ` +
                  data.columns.map((c) => c.name).join(", "));
      break;
    case "ping":
      console.log("Essai reçu depuis ML Hub");
      break;
  }
  // Répondre vite (moins de 10 s) : un traitement long doit partir en arrière-plan.
  res.sendStatus(204);
});

app.listen(5001, () => console.log("Récepteur ML Hub sur http://localhost:5001/webhook"));
```

Pour essayer : lance l'un des deux récepteurs sur la machine du serveur ML Hub, crée un webhook vers
`http://localhost:5001/webhook` (l'adresse est appelée par le serveur, pas par ton navigateur) puis clique
**Tester** : le code `204` doit s'afficher. Sur une autre machine, fais écouter le récepteur sur toutes les
interfaces (`app.run(host="0.0.0.0", port=5001)` pour Flask) et mets son adresse dans le webhook. Avec un mauvais secret, le récepteur répond `401`.

## 8. Importer des modèles

L'import est réservé aux administrateurs, parce que **charger un modèle exécute du code** (format pickle de
`joblib`) : un fichier piégé pourrait agir sur le serveur. N'importe que des fichiers dont tu connais la
source ; l'interface exige de cocher « Je connais la source de ce fichier et je lui fais confiance ».

Page **Modèles** → **Importer un modèle…**, puis choisis le type de fichier.

### Archive `.zip` exportée par ML Hub

Produite par « Exporter (.zip) » dans la fiche d'un modèle, sur ce serveur ou un autre. Elle devient une
**nouvelle version** du nom choisi (vide : nom d'origine). L'archive est refusée si elle contient autre chose
que `model.joblib` et `card.json`, un chemin dangereux, un lien symbolique, si elle dépasse 500 Mo une fois
décompressée, ou si la fiche ne correspond pas au modèle. La version promue n'est pas emportée par l'export.

### Modèle scikit-learn entraîné ailleurs (`.joblib`, `.pkl`)

Pour un modèle entraîné dans un notebook ou un autre outil :

1. Le fichier doit contenir un objet qui prédit **à partir des colonnes brutes** : en pratique un `Pipeline`
   scikit-learn complet (prétraitement compris), 500 Mo au plus.
2. Importe d'abord, dans « Entraîner », un **dataset d'évaluation** qui contient les colonnes du modèle et la
   colonne à prédire.
3. Dans la fenêtre d'import : nom du modèle (obligatoire ; un nom existant reçoit une nouvelle version),
   fichier, dataset d'évaluation, colonne à prédire, type (détecté par défaut) et, au besoin, les colonnes
   utilisées (par défaut celles que le modèle connaît, `feature_names_in_`, sinon toutes sauf la cible).
4. ML Hub construit la fiche à partir du dataset : colonnes attendues, métriques, importance des variables et
   graphiques (calculés sur 50 000 lignes au plus). La fiche indique `algorithm: external`.

Limites : les scores sont trop optimistes si ces lignes ont servi à l'entraînement ; le modèle se prédit,
s'explique, se compare et s'exporte comme les autres, mais **ne peut être ni réentraîné ni planifié**. La
version de scikit-learn qui l'a produit doit être compatible avec celle du serveur (`backend/requirements.lock`).

## 9. Réglages du serveur

Variables lues par le backend (dans `.env` pour les conteneurs ; certaines sont à ajouter à la section
`environment` du service `backend` de `compose.yaml`, voir [containers.md](containers.md#réglages-facultatifs)).

| Variable | Par défaut | Rôle |
|---|---|---|
| `DATABASE_URL` | vide | base PostgreSQL (`postgresql+psycopg://...`) ; vide : SQLite `<stockage>/mlhub.db` |
| `MLHUB_STORAGE` | `storage/` du projet | dossier des datasets, modèles et copies des fiches et jobs |
| `MLHUB_MODEL_CACHE` | `8` | modèles gardés en mémoire pour prédire (`0` : aucun) |
| `MLHUB_SCHEDULER` | `1` | `0` coupe les réentraînements planifiés sur cette instance |
| `MLHUB_DRIFT_ALERT` | `forte` | niveau qui déclenche une alerte de dérive : `forte`, `moderee` ou `off` |
| `MLHUB_RATE_LIMIT` | `1000` | requêtes par minute et par clé d'API (`0` : sans limite) |
| `MLHUB_MODEL_CACHE_MB` | `2048` | taille cumulée (Mo de `model.joblib`) des modèles gardés en mémoire (`0` : sans borne) |
| `MLHUB_DATASET_CACHE_MB` | `512` | mémoire des datasets déjà lus gardés pour les relectures (`0` : aucun) |
| `MLHUB_MAX_UPLOAD_MB` | `1024` | taille maximale d'un fichier envoyé (dataset, fichier à prédire, modèle) ; au-delà, `413` |
| `MLHUB_MAX_PREDICT_ROWS` | `100000` | lignes au plus dans un fichier à prédire (`0` : sans limite) ; JSON : 10 000 lignes par appel |
| `MLHUB_MAX_QUEUED` | `20` | calculs (entraînements, comparaisons) en attente au plus ; au-delà, `429` |
| `MLHUB_LOGIN_RATE_LIMIT` | `10` | échecs de connexion par minute et par adresse ou par nom, clés d'API inconnues par minute et par adresse ; au-delà, `429` (`0` : sans limite) |
| `MLHUB_DB_POOL` | `10` | connexions PostgreSQL gardées ouvertes (et autant en plus aux pointes) |
| `MLHUB_AUDIT_DAYS` | `365` | jours gardés dans le journal d'activité (`0` : sans limite) |
| `MLHUB_AUTH`, `MLHUB_ADMIN_PASSWORD`, `MLHUB_JWT_SECRET`, `MLHUB_JWT_HOURS` | | voir [section 1](#réglages-de-la-connexion) |

## 10. Sauvegarde et précautions

- **Base PostgreSQL** (fiches, versions, version promue, jobs, comptes, journal, webhooks…) :
  `podman compose exec db pg_dump -U mlhub mlhub > sauvegarde.sql`.
- **Dossier `storage/`** : modèles (`model.joblib`), datasets et copies des fiches ; à sauvegarder avec la base.
- `podman compose down -v` **efface la base** : à éviter sauf intention claire.
- N'utilise pas en même temps le backend en conteneur et un backend lancé à la main sur le même `storage/`.
- Le fichier `.env` contient des secrets : ne le versionne pas et ne le partage pas.
