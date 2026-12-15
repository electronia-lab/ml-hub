# Déployer ML Hub sur un NAS Ugreen (Docker)

Ce guide installe ML Hub sur un NAS Ugreen sous UGOS Pro avec l'application **Docker** du NAS. Il vaut aussi
pour tout hôte Linux avec Docker et le plugin `docker compose`, **sur un réseau local** : l'interface est en
HTTP, sans HTTPS. Pour un serveur exposé sur Internet, suis [deploiement-vps.md](deploiement-vps.md). Il utilise `docker-compose.nas.yml` et
`.env.nas` ; le `compose.yaml` de développement (Podman, ports sur `127.0.0.1`) n'est pas concerné.

| Service | Rôle | Accès |
|---|---|---|
| `ml-hub-web` | interface + relais de l'API (nginx) | `http://IP-DU-NAS:8080` (API sous `/api/v1/...`, doc sous `/api/v1/docs`) |
| `ml-hub-backend` | API FastAPI, entraînements | aucun port publié, joint par nginx seulement |
| `ml-hub-db` | PostgreSQL 17 | aucun port publié, joint par le backend seulement |

Les trois conteneurs redémarrent seuls avec le NAS (`restart: unless-stopped`) et ont un healthcheck visible
dans l'application Docker.

## Prérequis
- Un NAS Ugreen à processeur x86 (gamme DXP). Les images construites ici sont pour l'architecture du NAS ;
  sur un modèle ARM, le build fonctionne aussi mais est beaucoup plus long.
- L'application **Docker** installée depuis le Centre d'applications. Elle crée le dossier partagé `docker`
  (`/volume1/docker`).
- **8 Go de RAM** ou plus conseillés : un entraînement charge le dataset en mémoire.
- Le **SSH** activé : Panneau de configuration > Terminal > SSH (à désactiver après l'installation si tu
  préfères). Le compte utilisé doit être administrateur.

## 1. Préparer les dossiers sur le NAS
Organisation proposée, dans le dossier partagé `docker` :

```
/volume1/docker/ml-hub/
├── app/        code du projet (copié depuis le PC)
├── postgres/   base PostgreSQL (créée au premier démarrage)
└── storage/    modèles, datasets, copies des fiches et des jobs
```

Crée `ml-hub`, puis `app`, `postgres` et `storage` dedans, depuis l'explorateur de fichiers d'UGOS ou en SSH :

```bash
sudo mkdir -p /volume1/docker/ml-hub/{app,postgres,storage}
```

Laisse `postgres/` **vide** : PostgreSQL refuse de s'initialiser dans un dossier qui contient déjà des fichiers.

## 2. Copier le code depuis le PC
Le dossier partagé `docker` est visible depuis Windows (`\\IP-DU-NAS\docker`). Depuis PowerShell, à la racine
du projet, sans les dossiers lourds ou privés (le `.env` du PC n'est pas copié) :

```powershell
robocopy D:\DEV\ml-hub \\IP-DU-NAS\docker\ml-hub\app /E `
  /XD node_modules dist storage data .venv .git __pycache__ .pytest_cache _backup_avant_maj `
  /XF .env .env.nas
```

## 3. Écrire les réglages
En SSH sur le NAS :

```bash
cd /volume1/docker/ml-hub/app
cp .env.nas.example .env.nas
vi .env.nas          # ou édite-le depuis Windows dans \\IP-DU-NAS\docker\ml-hub\app
```

À remplir au minimum :
- `POSTGRES_PASSWORD` : lettres et chiffres seulement. Il n'est appliqué qu'à la création de la base (voir
  [containers.md](containers.md) pour le changer ensuite).
- `MLHUB_NAS_DIR` : le dossier de l'étape 1 (`/volume1/docker/ml-hub` par défaut).
- `MLHUB_ADMIN_PASSWORD` : mot de passe du compte `admin` créé au premier démarrage (à retirer après).
- `MLHUB_JWT_SECRET` : conseillé, par exemple la sortie de `openssl rand -hex 32`.

`MLHUB_AUTH=1` (connexion obligatoire) est la valeur par défaut sur le NAS : l'app est visible de tout le
réseau local, et un modèle importé peut exécuter du code. Ne le passe pas à `0`.

`MLHUB_WEB_PORT` vaut `8080`. Les ports 80, 443, 9999 et 9443 sont déjà utilisés par UGOS ; si 8080 est pris
par une autre app, choisis-en un autre.

## 4. Construire et démarrer

```bash
cd /volume1/docker/ml-hub/app
sudo docker compose -f docker-compose.nas.yml --env-file .env.nas up -d --build
```

Le premier build prend de 5 à 15 minutes selon le NAS (téléchargement de Python, Node et des bibliothèques).
Suis le démarrage avec :

```bash
sudo docker compose -f docker-compose.nas.yml --env-file .env.nas ps
sudo docker logs -f ml-hub-backend
```

Quand les trois conteneurs sont `healthy`, ouvre **http://IP-DU-NAS:8080** et connecte-toi avec `admin`.
Sans `MLHUB_ADMIN_PASSWORD`, le mot de passe tiré au hasard est dans le journal :

```bash
sudo docker logs ml-hub-backend 2>&1 | grep "premier compte"
```

Change-le dans « Mon compte », puis retire `MLHUB_ADMIN_PASSWORD` de `.env.nas`.

Les conteneurs apparaissent ensuite dans l'application Docker d'UGOS (onglet Conteneurs), où tu peux voir
leur état, leurs journaux, et les arrêter ou les redémarrer.

Astuce : pour ne pas retaper les options, crée un alias dans ta session SSH :

```bash
alias mlhub='sudo docker compose -f /volume1/docker/ml-hub/app/docker-compose.nas.yml --env-file /volume1/docker/ml-hub/app/.env.nas'
mlhub ps
```

## Clients et programmes
L'API n'a pas de port à elle sur le NAS : elle passe par l'interface, sur le même port. Remplace dans les
exemples `http://127.0.0.1:8000` par `http://IP-DU-NAS:8080` (les chemins `/api/v1/...` ne changent pas).
Avec `MLHUB_AUTH=1`, chaque appel demande une clé d'API (page « Utilisateurs » ou « Mon compte »).

## Reprendre les données du PC (facultatif)
Deux possibilités, avant d'utiliser l'app sur le NAS :

**Fichiers seulement** (fiches, versions promues, jobs, modèles et datasets ; comptes, clés d'API, planifications et webhooks non repris) :
arrête les conteneurs du NAS, copie le contenu de `D:\DEV\ml-hub\storage\` dans
`\\IP-DU-NAS\docker\ml-hub\storage\`, puis redémarre. Au démarrage, le backend importe dans PostgreSQL les
versions trouvées en fichiers.

**Tout, base comprise** (si tu utilisais déjà les conteneurs Podman sur le PC) :

```powershell
# sur le PC
podman compose exec -T db pg_dump -U mlhub -Fc mlhub > mlhub.dump
```

Copie `storage\` comme ci-dessus et `mlhub.dump` dans `\\IP-DU-NAS\docker\ml-hub\`, puis sur le NAS, avant
tout démarrage complet :

```bash
cd /volume1/docker/ml-hub/app
sudo docker compose -f docker-compose.nas.yml --env-file .env.nas up -d db
sudo docker exec -i ml-hub-db pg_restore -U mlhub -d mlhub --clean --if-exists < ../mlhub.dump
sudo docker compose -f docker-compose.nas.yml --env-file .env.nas up -d --build
```

## Mettre à jour
Recopie le code (commande `robocopy` de l'étape 2 : `.env.nas` et les données ne sont pas touchés), puis :

```bash
cd /volume1/docker/ml-hub/app
sudo docker compose -f docker-compose.nas.yml --env-file .env.nas up -d --build
sudo docker image prune -f      # anciennes images devenues inutiles
```

Les jobs en cours au moment du redémarrage sont marqués « interrompus » : mets à jour hors des entraînements.

`--build` est indispensable quand une dépendance Python change : l'image du backend installe alors les
versions de `backend/requirements.lock`. C'est le cas de la mise à jour qui ajoute **Optuna** (bouton
« Optimiser les paramètres ») : aucun réglage à ajouter dans `.env.nas`, aucune migration de base. Pour
vérifier après le redémarrage :

```bash
sudo docker exec ml-hub-backend python -c "import optuna; print(optuna.__version__)"   # 5.1.0
```

## Sauvegarder
- `storage/` et `postgres/` sont de simples dossiers du NAS : sauvegarde `/volume1/docker/ml-hub` avec l'outil
  de sauvegarde d'UGOS (vers un disque USB ou un autre NAS).
- Une copie à chaud des fichiers de `postgres/` n'est pas toujours cohérente. Fais aussi un export régulier
  de la base, par exemple dans une tâche planifiée :

  ```bash
  docker exec ml-hub-db pg_dump -U mlhub -Fc mlhub > /volume1/docker/ml-hub/storage/mlhub-$(date +%F).dump
  ```

## Accès depuis l'extérieur et HTTPS
L'interface est en HTTP simple sur le réseau local : les mots de passe et clés d'API y circulent en clair.
- **N'ouvre pas** le port 8080 sur ta box. Pour un accès à distance, passe par un VPN (par exemple l'app
  Tailscale du NAS, ou le serveur VPN de ta box).
- Pour du HTTPS avec un nom de domaine, ajoute un reverse proxy (Nginx Proxy Manager ou Traefik, en conteneur)
  qui relaie vers `http://IP-DU-NAS:8080`. Il n'est pas inclus dans `docker-compose.nas.yml` : sur un usage
  local, il ajoute surtout de la maintenance. Si tu en mets un, règle sa taille maximale de requête à 1 Go
  et ses délais à 600 s, comme le nginx de l'interface, pour les gros imports et les longs calculs.

## Dépannage
| Symptôme | Cause probable |
|---|---|
| `POSTGRES_PASSWORD` manquant au lancement | `--env-file .env.nas` oublié, ou commande lancée hors du dossier `app` |
| `ml-hub-db` redémarre en boucle, « directory exists but is not empty » | `postgres/` n'était pas vide au premier démarrage |
| « Base de données injoignable » | `POSTGRES_PASSWORD` changé dans `.env.nas` après la création de la base |
| Page inaccessible depuis le PC | port déjà pris (`MLHUB_WEB_PORT`), ou pare-feu d'UGOS (Panneau de configuration > Sécurité) |
| Le NAS ralentit pendant un entraînement | décommente `mem_limit` (environ `4g` pour 8 Go de RAM) et `cpus` du service `backend`, baisse `MLHUB_MODEL_CACHE_MB` |
| « Optimiser les paramètres » est long | normal sur un NAS : chaque essai entraîne le modèle 5 fois. Baisse le nombre d'essais (10 à 30) ou les découpes, ou réduis `n_estimators` côté forêt / boosting ; « Annuler » arrête tout de suite |
| `No module named 'optuna'` dans les journaux du backend | image pas reconstruite : relance avec `--build` |
| Le build échoue à `npm ci` ou `pip install` | le NAS n'a pas accès à Internet, ou manque de place sur le volume |
