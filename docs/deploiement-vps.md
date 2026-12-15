# Déployer ML Hub sur un VPS exposé sur Internet

Ce guide installe ML Hub sur un serveur Linux loué (VPS) avec Docker, accessible depuis Internet **en HTTPS**.
Il utilise `docker-compose.vps.yml`, `.env.vps` et le dossier `deploy/vps/`. Les autres compose
(`compose.yaml` pour ce PC, `docker-compose.nas.yml` pour le réseau local) ne sont pas faits pour Internet.

> **Si l'outil ne sert qu'à toi ou à une petite équipe**, le plus sûr reste de ne rien exposer : installe un
> VPN (WireGuard ou Tailscale) sur le VPS et ouvre ML Hub seulement à travers lui. Ce guide reste valable, il
> suffit alors de fermer les ports 80 et 443 au public dans le pare-feu.

| Service | Rôle | Accès |
|---|---|---|
| `ml-hub-proxy` | Caddy : HTTPS (certificat Let's Encrypt automatique), redirection HTTP vers HTTPS, HSTS | seul service publié : ports 80 et 443 |
| `ml-hub-web` | nginx : interface, relais de l'API, en-têtes de sécurité, limites de débit, journal d'accès | aucun port publié |
| `ml-hub-backend` | API FastAPI, entraînements | aucun port publié, réseau interne sans Internet |
| `ml-hub-db` | PostgreSQL 17 | aucun port publié, réseau interne sans Internet |

## Ce que ce déploiement change par rapport au NAS

Le backend tourne avec `MLHUB_PUBLIC=1` (voir `backend/security.py`) :

- il **refuse de démarrer** sans `MLHUB_AUTH=1` ou sans `MLHUB_JWT_SECRET` d'au moins 32 caractères ;
- l'**import de modèles** (`.joblib`, `.pkl`, zip) est fermé (`403`), car un fichier pickle exécute du code sur le
  serveur. `MLHUB_ALLOW_IMPORT=1` le rouvre (voir « Importer un modèle » plus bas) ;
- la **documentation interactive** `/api/v1/docs`, `/api/v1/redoc` et `/api/v1/openapi.json` n'est plus servie
  (`MLHUB_DOCS=1` pour la rouvrir) ;
- les **webhooks** ne peuvent plus viser une adresse privée, locale ou le service de métadonnées de l'hébergeur ;
- aucune origine **CORS** n'est autorisée.

Et côté conteneurs :

- le backend tourne avec un compte sans privilèges (`10001`), système de fichiers en lecture seule, aucune
  capacité Linux, mémoire et processeur plafonnés (`MLHUB_MEM_LIMIT`, `MLHUB_CPUS`) ;
- backend, base et nginx sont sur un réseau **sans accès à Internet** : même un modèle malveillant ne pourrait
  pas appeler l'extérieur ;
- nginx remplace l'en-tête `X-Forwarded-For` et ne croit que Caddy : l'adresse notée dans le journal d'activité
  et utilisée par les limites de connexion est la vraie ;
- nginx limite le débit par adresse (10 connexions par minute, 30 requêtes par seconde sur l'API) et ajoute
  les en-têtes de sécurité (CSP, `X-Frame-Options`, `nosniff`, `Referrer-Policy`) ; Caddy ajoute HSTS ;
- les envois sont plafonnés à 100 Mo (`MLHUB_MAX_UPLOAD_MB`, `NGINX_MAX_BODY`) et les sessions à 4 h
  (`MLHUB_JWT_HOURS`).

## Prérequis

- Un VPS Linux (Debian 12 ou Ubuntu 24.04 par exemple), **4 Go de RAM** au moins, avec Docker et le plugin
  `docker compose` installés (paquet officiel de Docker).
- Un **nom de domaine** dont l'enregistrement DNS `A` (et `AAAA` si le VPS a une IPv6) pointe vers le VPS.
  Caddy en a besoin pour obtenir le certificat.
- Un accès SSH **par clé**.

## 1. Sécuriser le serveur

À faire avant d'installer ML Hub :

```bash
# Mises à jour de sécurité automatiques
sudo apt update && sudo apt install -y unattended-upgrades fail2ban
sudo dpkg-reconfigure -plow unattended-upgrades

# SSH : clé seulement, pas de connexion root (dans /etc/ssh/sshd_config)
#   PasswordAuthentication no
#   PermitRootLogin no
sudo systemctl restart ssh

# Pare-feu de l'hôte : SSH, HTTP et HTTPS seulement
sudo apt install -y ufw
sudo ufw default deny incoming
sudo ufw allow OpenSSH
sudo ufw allow 80/tcp
sudo ufw allow 443/tcp
sudo ufw allow 443/udp
sudo ufw enable
```

**Attention : Docker contourne ufw.** Un port publié par un conteneur est joignable même si ufw le bloque, car
Docker écrit ses propres règles. Ici seul Caddy publie des ports (80 et 443), ce qui est voulu. N'ajoute jamais
de `ports:` aux autres services. Pour filtrer le trafic vers les conteneurs (liste d'adresses, bannissements),
utilise la chaîne `DOCKER-USER` d'iptables : c'est ce que fait la configuration fail2ban de l'étape 6.

## 2. Copier le code et préparer les dossiers

Copie le projet sur le VPS (par `git clone`, ou `scp`/`rsync` sans `storage/`, `.env`, `node_modules/`, `.venv/`,
`_backup_avant_maj/`), par exemple dans `/opt/ml-hub`. Ne copie **pas** `storage/` du PC (datasets clients,
modèles) si tu n'en as pas besoin sur le serveur.

```bash
sudo mkdir -p /srv/ml-hub/{postgres,storage,caddy/data,caddy/config,logs/nginx,logs/caddy}
# le backend tourne avec le compte 10001 : il doit pouvoir écrire dans storage
sudo chown -R 10001:10001 /srv/ml-hub/storage
```

Laisse `postgres/` **vide** : PostgreSQL refuse de s'initialiser dans un dossier qui contient déjà des fichiers.

## 3. Écrire les réglages

```bash
cd /opt/ml-hub
cp .env.vps.example .env.vps
chmod 600 .env.vps
nano .env.vps
```

À remplir au minimum :

| Variable | Valeur |
|---|---|
| `MLHUB_DOMAIN` | ton domaine, par exemple `mlhub.exemple.fr` |
| `POSTGRES_PASSWORD` | `openssl rand -hex 24` (nouveau, jamais celui du PC ou du NAS) |
| `MLHUB_JWT_SECRET` | `openssl rand -hex 32` |
| `MLHUB_ADMIN_USER` | un nom d'administrateur moins prévisible que `admin` |
| `MLHUB_ADMIN_PASSWORD` | un mot de passe long et unique (à retirer après le premier démarrage) |

## 4. Démarrer

```bash
docker compose -f docker-compose.vps.yml --env-file .env.vps up -d --build
docker compose -f docker-compose.vps.yml --env-file .env.vps ps
```

Ouvre `https://ton-domaine` : le cadenas doit être là, et `http://` doit rediriger vers `https://`. Si Caddy
n'obtient pas de certificat, vérifie le DNS et que les ports 80 et 443 sont ouverts chez l'hébergeur
(`docker logs ml-hub-proxy`).

Si le backend s'arrête au démarrage avec « Démarrage refusé (MLHUB_PUBLIC=1) », le message dit quel réglage
manque (`docker logs ml-hub-backend`).

## 5. Après le premier démarrage

1. Connecte-toi avec le compte de `MLHUB_ADMIN_USER`.
2. **Retire `MLHUB_ADMIN_PASSWORD`** de `.env.vps`, puis relance :
   `docker compose -f docker-compose.vps.yml --env-file .env.vps up -d` (sinon il reste visible dans
   `docker inspect`).
3. Crée les autres comptes dans « Utilisateurs », avec le rôle le plus faible qui suffit (lecteur, data
   analyst). Donne plutôt des clés d'API aux programmes qu'un mot de passe.

## 6. Journaux, fail2ban et surveillance

- Journal d'accès de nginx (JSON, une ligne par requête, adresse réelle du client) :
  `/srv/ml-hub/logs/nginx/access.log`. Journal de Caddy : `/srv/ml-hub/logs/caddy/access.log`.
- Journal d'activité de ML Hub (connexions, échecs, modifications, refus 401 et 403) : page « Activité » de
  l'interface (administrateurs).
- **fail2ban** bannit une heure une adresse qui accumule 20 refus (401, 403, 429) en 10 minutes :

  ```bash
  sudo cp deploy/vps/fail2ban/filter.d/mlhub.conf /etc/fail2ban/filter.d/
  sudo cp deploy/vps/fail2ban/jail.d/mlhub.local /etc/fail2ban/jail.d/
  sudo systemctl restart fail2ban
  sudo fail2ban-client status mlhub
  ```

  Si `MLHUB_VPS_DIR` n'est pas `/srv/ml-hub`, adapte `logpath` dans `mlhub.local`.
- Surveillance de disponibilité : un service externe (Uptime Kuma sur une autre machine, ou un service en
  ligne) qui appelle `https://ton-domaine/api/v1/auth/status` toutes les minutes.
- Pense à regarder régulièrement la page « Activité » : connexions d'administrateurs inattendues, rafales
  d'échecs, créations de comptes.

## 7. Sauvegardes

Les données utiles sont dans `/srv/ml-hub/postgres` (fiches, comptes, journal) et `/srv/ml-hub/storage`
(modèles, datasets). Sauvegarde-les **chiffrées** et hors du VPS, par exemple avec restic ou borg, et teste une
restauration. Pour une copie cohérente de la base :

```bash
docker exec ml-hub-db pg_dump -U mlhub mlhub | gzip > mlhub-$(date +%F).sql.gz
```

Si les datasets contiennent des données personnelles (clients), vérifie aussi tes obligations RGPD (durée de
conservation, accès).

## 8. Mises à jour

```bash
cd /opt/ml-hub
git pull       # ou nouvelle copie du code
docker compose -f docker-compose.vps.yml --env-file .env.vps build --pull
docker compose -f docker-compose.vps.yml --env-file .env.vps up -d
```

`--pull` reprend les dernières images de base (correctifs de sécurité de Python, nginx, PostgreSQL, Caddy).
Fais-le au moins une fois par mois. Pour vérifier les dépendances Python avant un déploiement :
`pip-audit -r backend/requirements.lock`.

## Importer un modèle

L'import est fermé parce qu'un fichier `.joblib`/`.pkl` peut exécuter n'importe quel code sur le serveur. Si tu
dois importer un modèle **que tu as exporté toi-même** :

1. mets `MLHUB_ALLOW_IMPORT=1` dans `.env.vps` et relance (`up -d`) ;
2. fais l'import ;
3. remets `MLHUB_ALLOW_IMPORT=0` et relance.

## Webhooks

Le backend n'a pas accès à Internet : les webhooks vers un service extérieur échouent. Pour les utiliser,
ajoute `edge` à la liste `networks` du service `backend` dans `docker-compose.vps.yml`. Les adresses privées
restent refusées (`MLHUB_WEBHOOK_ALLOW_PRIVATE`), et les redirections ne sont pas suivies.

## Réglages propres au mode public

| Variable | Par défaut (VPS) | Rôle |
|---|---|---|
| `MLHUB_PUBLIC` | `1` | mode public (voir plus haut) ; `0` ailleurs |
| `MLHUB_ALLOW_IMPORT` | `0` | import de modèles pickle |
| `MLHUB_DOCS` | `0` | documentation interactive de l'API |
| `MLHUB_WEBHOOK_ALLOW_PRIVATE` | `0` | webhooks vers des adresses privées ou locales |
| `MLHUB_CORS_ORIGINS` | vide | origines autorisées à appeler l'API depuis un autre site, séparées par des virgules |
| `MLHUB_ADMIN_USER` | `admin` | nom du premier administrateur |
| `MLHUB_LOGIN_USER_RATE_LIMIT` | 5 × `MLHUB_LOGIN_RATE_LIMIT` | échecs par minute pour un même nom, toutes adresses confondues |
| `MLHUB_MEM_LIMIT`, `MLHUB_CPUS` | `4g`, `2` | plafonds du backend |
| `NGINX_MAX_BODY` | `100m` | taille maximale d'un envoi côté nginx |
