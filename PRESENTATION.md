# ML Hub : présentation

> **Votre « Hugging Face » privé pour le machine learning tabulaire.**
> Importez un fichier CSV ou Excel, entraînez un modèle en quelques clics, gardez chaque version avec sa fiche,
> puis utilisez-la pour prédire, depuis l'interface ou depuis n'importe quel programme.

---

## Sommaire

1. [Qu'est-ce que ML Hub ?](#1-quest-ce-que-ml-hub-)
2. [Un parcours en cinq étapes](#2-un-parcours-en-cinq-étapes)
3. [Fonctionnalités principales](#3-fonctionnalités-principales)
4. [Fonctionnalités avancées](#4-fonctionnalités-avancées)
5. [Intégration : API, SDK Python et webhooks](#5-intégration--api-sdk-python-et-webhooks)
6. [Sécurité et administration](#6-sécurité-et-administration)
7. [Architecture technique](#7-architecture-technique)
8. [Options de déploiement](#8-options-de-déploiement)
9. [Tableau récapitulatif des fonctionnalités](#9-tableau-récapitulatif-des-fonctionnalités)
10. [Pour aller plus loin](#10-pour-aller-plus-loin)

---

## 1. Qu'est-ce que ML Hub ?

ML Hub est une **plateforme de machine learning no-code / low-code**, auto-hébergée, pensée pour les données
tabulaires (fichiers CSV ou Excel). Elle s'adresse à deux publics :

- **les métiers et analystes**, qui veulent obtenir un modèle prédictif fiable sans écrire de code : tout se fait
  depuis une interface web en français ;
- **les développeurs**, qui veulent intégrer ces modèles dans leurs applications : chaque modèle est
  immédiatement disponible par une API REST documentée et un client Python.

Elle couvre tout le cycle de vie d'un modèle :

```
   Données            Entraînement          Catalogue              Utilisation           Surveillance
 ┌──────────┐       ┌──────────────┐     ┌──────────────┐      ┌───────────────┐     ┌───────────────┐
 │ CSV/Excel│ ────▶ │ scikit-learn │ ──▶ │  versions +  │ ───▶ │  prédiction   │ ──▶ │ dérive, A/B,  │
 │ versionné│       │ auto/Optuna  │     │    fiches    │      │ UI / API / SDK│     │  webhooks     │
 └──────────┘       └──────────────┘     └──────────────┘      └───────────────┘     └───────────────┘
        ▲                                                                                    │
        └──────────────────────── réentraînement (manuel ou planifié) ◀─────────────────────┘
```

**Ce qui distingue ML Hub :**

- **Local et privé** : vos données ne quittent jamais votre machine ou votre serveur.
- **Rigueur méthodologique intégrée** : le jeu de test n'est jamais utilisé pour choisir l'algorithme, les
  hyperparamètres ou le seuil ; les fuites de données et les catégories rares sont signalées avant
  l'entraînement.
- **Traçabilité complète** : chaque version garde la copie exacte du fichier qui l'a entraînée, sa fiche,
  ses métriques et ses graphiques. Les numéros de version ne sont jamais réutilisés.
- **Un même prétraitement partout** : le pipeline complet (imputation, normalisation, encodage, dates, texte,
  modèle) est sauvegardé d'un bloc. L'entraînement et la prédiction appliquent exactement les mêmes
  transformations.

---

## 2. Un parcours en cinq étapes

L'interface « Console » (mode clair ou sombre) organise les pages en trois groupes : **Pilotage**,
**Modèles** et **Administration**.

```
┌──────────────────────────────────────────────────────────────────────────────────────────┐
│ ML Hub                                                      [Mode sombre]  admin  [⏻]    │
├────────────────────┬─────────────────────────────────────────────────────────────────────┤
│ PILOTAGE           │  Modèles                                    [Importer un modèle…]  │
│   Tableau de bord  │                                                                     │
│ MODÈLES            │  ┌───────────────────┬─────────┬────────────────┬────────┬───────┐ │
│ ▸ Modèles          │  │ Nom               │ Version │ Algorithme     │ Score  │ Tâche │ │
│   Comparer         │  ├───────────────────┼─────────┼────────────────┼────────┼───────┤ │
│   Entraîner        │  │ churn-clients     │ v4 ★    │ hist_gradient… │ 0,91   │ class.│ │
│   Prédire          │  │ prix-immobilier   │ v2 ★    │ random_forest  │ 0,87   │ régr. │ │
│ ADMINISTRATION     │  │ retards-livraison │ v7 ★    │ ensemble       │ 0,83   │ class.│ │
│   Utilisateurs     │  └───────────────────┴─────────┴────────────────┴────────┴───────┘ │
│   Activité         │                                                                     │
│   Webhooks         │  Datasets importés                                                  │
│                    │  ventes-2026.csv · clients.xlsx (feuille « Export ») · …           │
└────────────────────┴─────────────────────────────────────────────────────────────────────┘
                                                              ★ = version promue (par défaut)
```

*Illustration schématique de l'interface.*

| Étape | Page | Ce que vous faites |
|---|---|---|
| 1. **Importer** | Entraîner | Déposez un CSV (tous encodages et séparateurs, y compris la virgule décimale de Windows) ou un classeur `.xlsx` en choisissant la feuille. |
| 2. **Entraîner** | Entraîner | Choisissez la colonne à prédire, laissez l'algorithme sur « Automatique », donnez un nom, lancez. |
| 3. **Comprendre** | Modèles | Ouvrez la fiche : métriques, courbes, matrice de confusion, importance des variables. |
| 4. **Prédire** | Prédire | Saisissez une ligne à la main ou importez un fichier complet. |
| 5. **Intégrer** | API / SDK | Appelez le modèle depuis un autre programme avec une clé d'API. |

---

## 3. Fonctionnalités principales

### 3.1 Import et gestion des données

- **CSV** : détection de l'encodage et du séparateur, gestion de la virgule décimale.
- **Excel `.xlsx`** : choix de la feuille à l'import (converti en CSV à l'import).
- **Lecture par morceaux** des gros fichiers, avec un cache des datasets déjà lus.
- **Versionnement des datasets** : chaque entraînement fige une copie du fichier utilisé, identifiée par son
  empreinte SHA-256 (voir [4.3](#43-versionnement-des-datasets)).
- **Types de colonnes reconnus automatiquement** : nombres, catégories, **dates** (découpées en année, mois et
  jour de la semaine) et **texte libre** (transformé en mots-clés TF-IDF).

### 3.2 Entraînement

Huit algorithmes scikit-learn sont disponibles, déclarés dans un registre : ajouter un algorithme suffit à
générer son formulaire dans l'interface.

| Algorithme | Classification | Régression |
|---|:---:|:---:|
| Forêt aléatoire (`random_forest`) | ✔ | ✔ |
| Gradient boosting (`gradient_boosting`) | ✔ | ✔ |
| Gradient boosting rapide (`hist_gradient_boosting`) | ✔ | ✔ |
| Arbre de décision (`decision_tree`) | ✔ | ✔ |
| k plus proches voisins (`knn`) | ✔ | ✔ |
| Régression logistique (`logistic_regression`) | ✔ | — |
| Ridge (`ridge`) | — | ✔ |
| SVM (`svm`) | ✔ | ✔ |

Autour de ces algorithmes, ML Hub automatise les bonnes pratiques :

- **Choix automatique de l'algorithme** par validation croisée.
- **Recherche d'hyperparamètres** : aléatoire ou bayésienne avec Optuna (voir [4.1](#41-optimisation-des-hyperparamètres-avec-optuna)).
- **Pondération des classes** pour les données déséquilibrées.
- **Découpage chronologique** pour les données qui évoluent dans le temps (les lignes les plus récentes servent
  au test, pour ne pas « voir le futur »).
- **Seuil de décision réglable** pour les problèmes à deux classes.
- **Repérage des fuites de données** (une colonne qui prédit trop bien à elle seule) et des **catégories très
  rares**, signalés avant l'entraînement.
- **Modèles ensemblistes** : vote ou moyenne de plusieurs modèles.

Les entraînements tournent **en arrière-plan** dans des processus de calcul séparés : ils sont annulables à
tout moment, leur état est conservé après un redémarrage, et l'interface reste réactive pendant le calcul.

```
POST /api/v1/train ──▶ validation immédiate (400 si erreur)
                         │
                         ▼
                    job créé (202) ──▶ l'interface suit l'avancement chaque seconde
                         │
                         ▼
   exclusion des colonnes inutiles ─▶ découpage train / test (20 %, stratifié ou chronologique)
                         │
                         ▼
   recherche d'hyperparamètres (validation croisée sur le jeu d'entraînement uniquement)
                         │
                         ▼
   entraînement final ─▶ métriques sur le jeu de test ─▶ nouvelle version publiée dans le catalogue
```

### 3.3 Catalogue de modèles versionnés

Chaque entraînement crée une **nouvelle version immuable**. Pour chaque modèle, vous disposez :

- d'une **fiche complète** : colonnes attendues et leurs types, plages de valeurs vues, paramètres, métriques,
  graphiques (courbe ROC, précision / rappel, prédit / réel, distribution des erreurs) et importance des
  variables ;
- de l'**historique des versions** et de l'évolution de leurs performances ;
- d'une **version promue**, utilisée par défaut par les appels qui ne précisent pas de version ;
- d'un **rapport imprimable** (HTML avec graphiques vectoriels) ;
- de **commentaires d'équipe** sur chaque version ;
- de l'**export / import** en archive `.zip` pour partager un modèle entre deux installations.

### 3.4 Prédiction

- **Saisie manuelle** d'une ligne via un formulaire généré à partir de la fiche, ou **fichier complet**
  (jusqu'à 100 000 lignes par défaut).
- **Avertissements** sur les valeurs inhabituelles (hors des plages vues à l'entraînement, catégories
  inconnues).
- **Explication de chaque prédiction** par les valeurs de Shapley : quelles variables ont poussé la prédiction
  vers le haut ou vers le bas.
- **Contrôle de dérive** du fichier soumis par rapport aux données d'entraînement.

### 3.5 Comparaison de modèles

- **Deux versions côte à côte** : métriques, paramètres et graphiques mis en regard.
- **Comparaison de plusieurs modèles** qui prédisent la même chose, par validation croisée avec **les mêmes
  découpes pour tous** : la comparaison est équitable.

### 3.6 Exploitation et surveillance

- **Tableau de bord** multi-modèles : l'état de tout le catalogue d'un coup d'œil.
- **Réentraînement** sur de nouvelles données, manuel ou **planifié** (le serveur relance l'entraînement
  selon le calendrier choisi).
- **Alertes de dérive** : chaque lot prédit d'au moins 30 lignes, et les 500 dernières lignes prédites une à
  une, sont comparés aux données d'entraînement avec l'indice de stabilité de population (PSI).

  | PSI | Interprétation |
  |---|---|
  | < 0,1 | stable |
  | 0,1 à 0,25 | dérive modérée |
  | > 0,25 | dérive forte |

  Une alerte est affichée dans la fiche, notée dans le journal d'activité et peut déclencher un webhook.

---

## 4. Fonctionnalités avancées

### 4.1 Optimisation des hyperparamètres avec Optuna

Le bouton **« Optimiser les paramètres »** de la page Entraîner lance une recherche bayésienne avec
[Optuna](https://optuna.org) (échantillonneur TPE) : chaque essai est choisi d'après les résultats des
précédents, ce qui trouve en général de meilleurs réglages qu'un tirage au hasard pour le même nombre
d'essais.

- **10 à 200 essais** (50 par défaut), chacun évalué par validation croisée sur le jeu d'entraînement
  seulement : le score de test reste une estimation honnête.
- Les paramètres du formulaire sont évalués en premier : c'est le **score de départ**. La fiche affiche le
  **gain** obtenu ; si aucun essai ne fait mieux, les paramètres de départ sont conservés.
- **Progression en direct** : essai en cours, meilleur score et meilleurs paramètres sont visibles pendant le
  calcul ; l'annulation arrête la recherche immédiatement.
- **Reproductible** : graine fixe, la même demande donne les mêmes essais.

```
Optimisation des paramètres — hist_gradient_boosting
Essai 32 / 50   [██████████████████████░░░░░░░░░░░░]  64 %
Score de départ : 0,872     Meilleur score : 0,904  (+0,032)
Meilleurs paramètres : max_iter=318 · learning_rate=0,047 · max_depth=9
                                                                   [Annuler]
```

*Illustration schématique de l'écran de progression.*

### 4.2 Tests A/B entre deux versions

Testez une nouvelle version **en conditions réelles** avant de la promouvoir :

1. Choisissez la version candidate et la part du trafic qu'elle reçoit (par exemple 10 %).
2. Les appels de l'API qui ne précisent pas de version sont répartis entre la version par défaut et la
   candidate.
3. Le tableau compare les deux : nombre d'appels, temps de calcul, réponses et, si votre programme renvoie les
   vraies valeurs, la justesse de chacune.
4. **Promouvoir et arrêter** fait de la candidate la nouvelle version par défaut ; **Arrêter sans changer**
   garde l'actuelle.

```
               ┌──────────────▶ v4 (promue)    90 % des appels
 Appels API ───┤
               └──────────────▶ v5 (candidate) 10 % des appels
```

### 4.3 Versionnement des datasets

Chaque entraînement garde une **copie figée** du fichier qui l'a nourri, identifiée par son empreinte SHA-256
(une seule copie par contenu, même si plusieurs modèles l'utilisent). La fiche affiche cette empreinte et
propose **Télécharger** et **Réimporter comme dataset**, même si le dataset d'origine a été supprimé depuis.
Vous pouvez ainsi réentraîner à l'identique ou auditer un modèle des mois plus tard.

### 4.4 Import de modèles externes

ML Hub peut accueillir des modèles entraînés ailleurs :

- **Archive `.zip` exportée par ML Hub** (depuis ce serveur ou un autre) : elle devient une nouvelle version.
  L'archive est contrôlée (contenu attendu, chemins, taille décompressée, cohérence de la fiche).
- **Modèle scikit-learn entraîné ailleurs** (`.joblib`, `.pkl`) : ML Hub construit sa fiche à partir d'un
  dataset de référence, puis le modèle bénéficie de tout l'outillage (prédiction, explication, dérive, A/B,
  API).

> ⚠️ Un fichier `.joblib` ou `.pkl` est un pickle : le charger exécute du code. L'import est réservé aux
> administrateurs et exige de confirmer que la source est de confiance.

### 4.5 Modèles ensemblistes

Combinez plusieurs modèles existants en un seul, par **vote** (classification) ou **moyenne** (régression).
L'ensemble devient un modèle versionné comme les autres.

---

## 5. Intégration : API, SDK Python et webhooks

### 5.1 API REST v1

Toutes les fonctionnalités sont accessibles par l'API, servie sous `/api/v1` et documentée en OpenAPI
(documentation interactive sous `/api/v1/docs`, avec des exemples JavaScript et Python).

```powershell
Invoke-RestMethod -Method Post -Uri http://127.0.0.1:8000/api/v1/predict/churn-clients `
  -ContentType "application/json" -Headers @{"X-API-Key"="mlh_..."} `
  -Body '{"row": {"anciennete": 18, "forfait": "Premium", "ville": "Lyon"}}'
```

Authentification par **clé d'API** (en-tête `X-API-Key`, préfixe `mlh_`) ou **jeton JWT**, avec limitation du
débit par clé (1 000 requêtes par minute par défaut).

### 5.2 SDK Python (`mlhub-client`)

Un client Python **sans aucune dépendance** (bibliothèque standard uniquement, Python 3.9+) couvre le cycle
complet : datasets, entraînement, suivi des jobs, prédiction.

```python
from mlhub_client import Client

hub = Client("http://127.0.0.1:8080", api_key="mlh_...")

dataset_id = hub.upload_dataset("clients.xlsx", sheet="Export")
job_id = hub.train(dataset_id, target="resilie", algorithm="auto",
                   task="classification", model_name="churn-clients")
hub.wait(job_id)                                   # attend la fin de l'entraînement

print(hub.predict("churn-clients", row={"anciennete": 18, "forfait": "Premium"}))
```

Méthodes disponibles : `status`, `login`, `models`, `model`, `card`, `datasets`, `upload_dataset`, `train`,
`job`, `cancel`, `wait`, `predict`.

### 5.3 Webhooks signés

ML Hub prévient vos autres outils (messagerie, supervision, CI…) par un appel HTTP `POST` JSON :

| Événement | Déclencheur |
|---|---|
| `train.succeeded` | un entraînement (y compris réentraînement, ensemble, passage planifié) a créé une version |
| `train.failed` | un entraînement s'est terminé en erreur ou a été annulé |
| `drift.alert` | une alerte de dérive a été enregistrée |
| `ping` | envoi d'essai (bouton « Tester ») |

Chaque appel porte l'en-tête `X-MLHub-Signature` (HMAC-SHA256 du corps avec le secret du webhook) pour que
le destinataire vérifie son origine. Les envois partent en arrière-plan, avec un second essai en cas d'échec.

---

## 6. Sécurité et administration

- **Comptes et rôles** (activés avec `MLHUB_AUTH=1`) :

  | Rôle | Droits |
  |---|---|
  | `lecteur` | consulter les modèles et prédire |
  | `data_analyst` | en plus : importer des données, entraîner, comparer |
  | `admin` | en plus : utilisateurs, journal d'activité, webhooks, import de modèles |

  Chaque route de l'API déclare le droit qu'elle exige, et un test automatique vérifie qu'aucune n'est oubliée.
- **Mots de passe** hachés en scrypt, **jetons JWT** signés en HMAC-SHA256.
- **Journal d'activité** : qui a fait quoi et quand (365 jours conservés par défaut).
- **Limites** : débit par clé d'API, échecs de connexion, taille des fichiers envoyés, file d'attente des
  calculs.
- **Par défaut**, sans comptes, ML Hub n'écoute que sur `127.0.0.1` (votre poste uniquement).

---

## 7. Architecture technique

### 7.1 Vue d'ensemble

```
                 ┌───────────────────────────────────────────────┐
  Navigateur ───▶│  web : React + Vite, servi par nginx (:8080)  │
                 │  relaie /api/... vers le backend              │
                 └───────────────────────┬───────────────────────┘
                                         │  /api/v1/*
  SDK Python / scripts ─────────────────▶│
                                         ▼
                 ┌───────────────────────────────────────────────┐
                 │  backend : FastAPI (Python 3.12, :8000)       │
                 │  ├─ routes HTTP, validation, auth, audit      │
                 │  ├─ jobs en arrière-plan                      │
                 │  ├─ 2 processus de calcul (scikit-learn,      │
                 │  │   Optuna), annulables à tout moment        │
                 │  ├─ planificateur, dérive, A/B, webhooks      │
                 │  └─ caches : fiches, modèles, datasets        │
                 └──────────────┬────────────────────┬───────────┘
                                │                    │
                                ▼                    ▼
               ┌────────────────────────┐   ┌───────────────────────────────┐
               │ db : PostgreSQL 17     │   │ storage/ (fichiers)           │
               │ fiches, versions,      │   │ datasets/*.csv                │
               │ jobs, comptes, clés,   │   │ datasets/.versions/<sha256>   │
               │ webhooks, journal      │   │ models/<nom>/v<N>/model.joblib│
               │ (SQLite hors conteneur)│   │ models/<nom>/v<N>/card.json   │
               └────────────────────────┘   └───────────────────────────────┘
```

### 7.2 Pile technique

| Couche | Technologies |
|---|---|
| Interface | React, Vite, servie par nginx ; mode clair / sombre |
| API | FastAPI (Python 3.12), OpenAPI, Uvicorn |
| Machine learning | scikit-learn (pipelines complets), Optuna (TPE), valeurs de Shapley, TF-IDF |
| Données | PostgreSQL 17 en conteneurs, SQLite hors conteneur (via SQLAlchemy) ; fichiers pour les modèles et datasets |
| Conteneurs | Podman (`podman compose`) ou Docker (`docker compose`) : trois services `db`, `backend`, `web` |
| Client | `mlhub-client`, Python 3.9+, bibliothèque standard uniquement |

### 7.3 Choix de conception

- **Registre déclaratif** : un algorithme = une entrée dans `registry.py` ; le formulaire de l'interface se
  génère tout seul.
- **La fiche est la référence** d'un modèle : le formulaire de prédiction, la validation des lignes et le
  contrôle de dérive s'appuient dessus.
- **La base de données fait foi** pour les fiches, les numéros de version, la version promue et les jobs ; des
  copies en fichiers sont tenues à jour pour l'export et les sauvegardes lisibles.
- **Calculs isolés** : les entraînements tournent dans des processus séparés ; le serveur reste disponible
  pour les prédictions pendant un long calcul.
- **Qualité vérifiée par les tests** : un jeu de données volontairement « sale » (valeurs manquantes,
  identifiants, texte libre, CSV Windows, classes déséquilibrées) ; les tests vérifient aussi que la
  documentation de l'API et des algorithmes reste à jour.

---

## 8. Options de déploiement

| | **Poste local** | **NAS (réseau local)** | **VPS (Internet)** |
|---|---|---|---|
| Pour qui | un utilisateur, développement | une équipe sur le réseau de l'entreprise ou de la maison | une équipe distante, accès depuis Internet |
| Fichiers | `compose.yaml` + `.env` | `docker-compose.nas.yml` + `.env.nas` | `docker-compose.vps.yml` + `.env.vps` |
| Moteur | Podman ou Docker | Docker (application du NAS Ugreen ou tout hôte Linux) | Docker |
| Accès | `http://127.0.0.1:8080` | `http://IP-DU-NAS:8080` | `https://votre-domaine` |
| Ports publiés | `127.0.0.1` uniquement | interface seulement (API relayée par nginx) | 80 et 443 seulement (Caddy) |
| Comptes | facultatifs | recommandés | obligatoires |
| Statut | disponible | disponible | en préparation |

### 8.1 Sur votre poste (local)

```powershell
# 1. Fichier .env à la racine du projet (jamais versionné)
POSTGRES_PASSWORD=choisis-un-mot-de-passe

# 2. Construire et démarrer les trois conteneurs
podman compose up -d --build        # ou : docker compose up -d --build

# 3. Ouvrir l'interface
#    http://127.0.0.1:8080           (API : http://127.0.0.1:8000/api/v1/docs)
```

Il est aussi possible de lancer le backend et l'interface sans conteneur pour développer (SQLite, serveur de
développement Vite).

### 8.2 Sur un NAS (réseau local)

Guide complet : [docs/deploiement-nas.md](docs/deploiement-nas.md). Conçu pour un NAS Ugreen sous UGOS Pro
(gamme x86, 8 Go de RAM conseillés), il vaut pour tout hôte Linux avec Docker.

- Trois conteneurs `ml-hub-web`, `ml-hub-backend`, `ml-hub-db` qui redémarrent avec le NAS et exposent un
  état de santé visible dans l'application Docker.
- Seule l'interface publie un port ; la base et le backend ne sont joignables que de l'intérieur.
- Données rangées dans le dossier partagé `docker` (`app/`, `postgres/`, `storage/`), faciles à sauvegarder.

### 8.3 Sur un VPS (Internet), en préparation

Un déploiement pour un serveur exposé sur Internet est en cours de préparation (branche
`feature/security-vps`, pas encore intégrée à `main`). Il ajoute :

- **HTTPS automatique** avec Caddy (certificat Let's Encrypt obtenu et renouvelé seul, HSTS) ;
- un **mode public** (`MLHUB_PUBLIC=1`) : démarrage refusé sans comptes ni secret JWT robuste, import de
  modèles fermé, documentation interactive masquée, webhooks vers des adresses privées refusés ;
- des **conteneurs durcis** : compte sans privilèges, système de fichiers en lecture seule, mémoire et
  processeur plafonnés, réseau interne sans accès à Internet ;
- **nginx** en façade avec en-têtes de sécurité et limites de débit, et **fail2ban** pour bannir les adresses
  abusives.

> Pour une petite équipe, l'option la plus sûre reste de ne rien exposer et de passer par un VPN
> (WireGuard ou Tailscale).

---

## 9. Tableau récapitulatif des fonctionnalités

| Domaine | Fonctionnalité | Interface | API / SDK | Rôle minimal* |
|---|---|:---:|:---:|---|
| **Données** | Import CSV (encodages, séparateurs, virgule décimale) | ✔ | ✔ | data_analyst |
| | Import Excel `.xlsx` avec choix de la feuille | ✔ | ✔ | data_analyst |
| | Versionnement des datasets (copie figée SHA-256) | ✔ | ✔ | data_analyst |
| | Dates et texte libre reconnus automatiquement | ✔ | ✔ | data_analyst |
| **Entraînement** | 8 algorithmes scikit-learn, classification et régression | ✔ | ✔ | data_analyst |
| | Choix automatique de l'algorithme | ✔ | ✔ | data_analyst |
| | Recherche aléatoire d'hyperparamètres | ✔ | ✔ | data_analyst |
| | Optimisation Optuna avec progression en direct | ✔ | ✔ | data_analyst |
| | Pondération des classes, découpage chronologique, seuil | ✔ | ✔ | data_analyst |
| | Repérage des fuites et des catégories rares | ✔ | ✔ | data_analyst |
| | Modèles ensemblistes (vote / moyenne) | ✔ | ✔ | data_analyst |
| | Jobs en arrière-plan, annulables, conservés au redémarrage | ✔ | ✔ | data_analyst |
| **Catalogue** | Versions immuables, version promue | ✔ | ✔ | lecteur |
| | Fiche : métriques, graphiques, importance des variables | ✔ | ✔ | lecteur |
| | Historique des performances, rapport imprimable | ✔ | ✔ | lecteur |
| | Commentaires d'équipe | ✔ | ✔ | lecteur |
| | Export / import `.zip` | ✔ | ✔ | admin (import) |
| | Import de modèles scikit-learn externes | ✔ | ✔ | admin |
| **Comparaison** | Deux versions côte à côte | ✔ | ✔ | data_analyst |
| | Plusieurs modèles par validation croisée (mêmes découpes) | ✔ | ✔ | data_analyst |
| **Prédiction** | Saisie manuelle ou fichier | ✔ | ✔ | lecteur |
| | Avertissements sur les valeurs inhabituelles | ✔ | ✔ | lecteur |
| | Explication par valeurs de Shapley | ✔ | ✔ | lecteur |
| **Exploitation** | Tableau de bord multi-modèles | ✔ | — | lecteur |
| | Réentraînement manuel et planifié | ✔ | ✔ | data_analyst |
| | Alertes de dérive (PSI) | ✔ | ✔ | lecteur |
| | Tests A/B entre deux versions | ✔ | ✔ | data_analyst |
| **Intégration** | API REST v1 documentée (OpenAPI) | — | ✔ | selon la route |
| | SDK Python sans dépendance | — | ✔ | selon la méthode |
| | Webhooks signés (HMAC-SHA256) | ✔ | ✔ | admin |
| **Sécurité** | Comptes, rôles, clés d'API, JWT | ✔ | ✔ | admin |
| | Limitation du débit, journal d'activité | ✔ | ✔ | admin |
| **Déploiement** | Local (Podman / Docker) | | | |
| | NAS (Docker, réseau local) | | | |
| | VPS (HTTPS, mode public durci) : en préparation | | | |

\* Quand les comptes sont activés (`MLHUB_AUTH=1`). Sans comptes, toutes les fonctions sont accessibles
depuis le poste local. La répartition exacte des droits par route est décrite dans la
[référence de l'API](docs/api-reference.md).

---

## 10. Pour aller plus loin

| Document | Pour qui | Contenu |
|---|---|---|
| [README.md](README.md) | tous | installation, variables d'environnement, démarrage rapide |
| [docs/guide-utilisateur.md](docs/guide-utilisateur.md) | utilisateurs | parcours pas à pas dans l'interface |
| [docs/guide-admin.md](docs/guide-admin.md) | administrateurs | comptes, rôles, clés d'API, webhooks, import de modèles |
| [docs/algorithms.md](docs/algorithms.md) | tous | algorithmes, Optuna, dérive, fuites, seuil |
| [docs/model-card.md](docs/model-card.md) | tous | champs de la fiche et définition des métriques |
| [docs/api-reference.md](docs/api-reference.md) | développeurs | référence de chaque route |
| [clients/python/README.md](clients/python/README.md) | développeurs | client Python |
| [docs/architecture.md](docs/architecture.md) | développeurs | structure, flux d'entraînement, choix de conception |
| [docs/containers.md](docs/containers.md) | administrateurs | conteneurs, données, sauvegarde |
| [docs/deploiement-nas.md](docs/deploiement-nas.md) | administrateurs | déploiement sur NAS |
| [docs/roadmap.md](docs/roadmap.md) | tous | feuille de route |
