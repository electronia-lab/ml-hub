# Temps réel : relier un robot à ML Hub

ML Hub reçoit en continu les mesures des capteurs d'un robot (IMU, encodeurs, courant des moteurs…), les
affiche en direct (page **Robotique › Temps réel**), les enregistre en base pour les analyser et en faire des
datasets, répond aux demandes de prédiction d'un modèle versionné et envoie des commandes au robot.

Deux transports, au choix ou ensemble :

| | WebSocket | MQTT |
|---|---|---|
| Connexion | le robot se connecte à ML Hub | ML Hub et le robot se connectent au broker du réseau local |
| Authentification | clé d'API (`MLHUB_AUTH=1`) | celle du broker (comptes, ACL) |
| Prédiction | réponse sur la même connexion | réponse sur `<préfixe>/<robot>/prediction` |
| Quand le choisir | inférence à faible latence, pas de broker | robot qui publie déjà en MQTT, plusieurs abonnés |

Module : `backend/realtime.py`. Routes HTTP : [api.md](api.md#temps-réel-robotique). Scripts de robot prêts à
l'emploi, avec un simulateur d'Open Duck Mini : [examples/realtime](../examples/realtime/README.md).

## Mise en route

La partie robotique est **éteinte par défaut** : ML Hub fonctionne alors seul, comme avant (routes
`/api/v1/realtime/...` en `404`, WebSocket refusé, pas de pont MQTT, page absente du menu). Pour l'activer :
`MLHUB_ROBOTICS=1` dans l'environnement du backend, puis redémarrage.

### WebSocket

Rien à configurer côté ML Hub. Adresse : `ws://<serveur>:<port>/api/v1/realtime/ws?device=<nom-du-robot>`.

- **Sans conteneur** : uvicorn écoute par défaut sur `127.0.0.1`, injoignable depuis le robot. Lancer avec
  `--host 0.0.0.0` (ou l'adresse du PC sur le réseau local), et ouvrir le port 8000 du pare-feu Windows pour le
  réseau privé seulement.
- **Podman sur le PC** (`compose.yaml`) : les ports sont publiés sur `127.0.0.1` ; pour le robot, publier le
  port de l'API sur l'adresse du PC dans le réseau local (`192.168.x.y:8000:8000`).
- **NAS** (`docker-compose.nas.yml`) : par l'interface, `ws://<IP-du-NAS>:8080/api/v1/realtime/ws?...` (nginx
  relaie le WebSocket).

Avec `MLHUB_AUTH=1` (recommandé dès que le serveur est sur le réseau), créer un compte `lecteur` pour le robot
et une clé d'API (`manage.py` ou page Utilisateurs). Le rôle `lecteur` suffit pour envoyer des mesures et
demander des prédictions ; envoyer des commandes, lire ou exporter les mesures demande `data_analyst`.

### MQTT

Indiquer le broker dans l'environnement du backend (`.env`, `.env.nas` ou variables avant de lancer uvicorn) :

```
MLHUB_MQTT_HOST=192.168.1.10
MLHUB_MQTT_PORT=1883
MLHUB_MQTT_USERNAME=mlhub          # si le broker demande un compte
MLHUB_MQTT_PASSWORD=...
MLHUB_MQTT_PREFIX=mlhub            # début de tous les topics
MLHUB_MQTT_MODELS=equilibre        # modèles utilisables par MQTT (* : tous)
```

Le pont démarre avec le serveur et se reconnecte seul (1 à 30 s entre deux essais). Son état est affiché sur
la page Temps réel. Les messages MQTT ne portent pas de compte ML Hub : avec `MLHUB_AUTH=1`, seuls les modèles
listés dans `MLHUB_MQTT_MODELS` répondent aux prédictions par MQTT (sans `MLHUB_AUTH`, tous par défaut).
Protéger le broker (comptes, ACL) : quiconque peut y publier peut envoyer des mesures et demander des
prédictions.

## Format des mesures

Une mesure appartient à un **flux** (`imu`, `encodeurs`, `moteurs/gauche` : lettres, chiffres, `_ - .`, parties
séparées par `/`) et contient un objet JSON de valeurs. Les objets imbriqués sont aplatis : `{"acc": {"x": 0.1}}`
devient la colonne `acc.x`, une liste `[1, 2]` les colonnes `0`, `1` (ou `v0`, `v1` si la mesure est une liste
de nombres). 200 valeurs au plus par mesure, 64 Ko au plus par message. `ts` (facultatif) : horodatage du robot,
en secondes ou millisecondes depuis 1970 ; ML Hub note aussi l'heure de réception (`at`).

**Trames binaires** (pour économiser le processeur du Raspberry Pi) : valeurs en float32 petit-boutiste. Leur
nom vient du schéma déclaré pour le flux (message `schema`), sinon `v0`, `v1`…

## Protocole WebSocket

Messages texte en JSON, du robot vers ML Hub :

| `type` | Champs | Réponse |
|---|---|---|
| `sample` | `stream`, `data`, `ts` (facultatif), `ack` (facultatif) | aucune, ou `{"type": "ack"}` si `ack: true` |
| `samples` | `items` : liste de 1 à 1000 `{stream, data, ts}`, `ack` | aucune, ou `{"type": "ack", "count"}` |
| `schema` | `stream`, `fields` : noms des valeurs des trames binaires | `{"type": "ack", "stream", "fields"}` |
| `predict` | `model`, `row` (colonnes attendues), `version` (facultatif), `id` (facultatif, renvoyé) | `prediction` ou `error` |
| `ping` | `id` (facultatif) | `{"type": "pong", "time"}` |

Trame binaire : 1 octet (longueur *n* du nom du flux), le nom (*n* octets ASCII), puis les valeurs float32.

De ML Hub vers le robot :

- `{"type": "hello", "device", "server", "time", "max_message_bytes"}` à la connexion ;
- `{"type": "prediction", "id", "model", "version", "task", "target", "prediction", "probabilities",
  "warnings", "latency_ms"}` — la version utilisée est la version **promue** du modèle, sinon la plus récente
  (`version` pour en forcer une) ; mêmes contrôles et même surveillance de la dérive que l'API ;
- `{"type": "command", "id", "name", "data", "at"}` — commande envoyée depuis ML Hub ;
- `{"type": "error", "id", "detail"}` — message refusé ; la connexion reste ouverte (sauf refus
  d'authentification : code de fermeture `1008`).

### Exemple : robot en Python (`pip install websockets`)

```python
import asyncio, json, struct, time
import websockets

URL = "ws://192.168.1.20:8000/api/v1/realtime/ws?device=duck"
HEADERS = {"X-API-Key": "mlh_..."}          # avec MLHUB_AUTH=1

def lire_imu():                             # à remplacer par la lecture du capteur
    return {"ax": 0.0, "ay": 0.0, "az": 9.81, "gx": 0.0, "gy": 0.0, "gz": 0.0}

async def main():
    async with websockets.connect(URL, additional_headers=HEADERS) as ws:
        print(json.loads(await ws.recv()))                      # hello
        await ws.send(json.dumps({"type": "schema", "stream": "imu",
                                  "fields": ["ax", "ay", "az", "gx", "gy", "gz"]}))

        async def recevoir():
            async for message in ws:
                msg = json.loads(message)
                if msg["type"] == "command":
                    print("commande", msg["name"], msg["data"])
                elif msg["type"] == "prediction":
                    print("prédiction", msg["prediction"], msg["latency_ms"], "ms")
        asyncio.create_task(recevoir())

        while True:
            imu = lire_imu()
            # JSON : await ws.send(json.dumps({"type": "sample", "stream": "imu", "data": imu, "ts": time.time()}))
            await ws.send(bytes([3]) + b"imu" + struct.pack("<6f", *imu.values()))   # binaire, 28 octets
            await ws.send(json.dumps({"type": "predict", "id": int(time.time() * 1000),
                                      "model": "equilibre", "row": imu}))
            await asyncio.sleep(0.02)                            # 50 Hz

asyncio.run(main())
```

## Topics MQTT

Avec le préfixe `mlhub` et le robot `duck` :

| Topic | Sens | Contenu |
|---|---|---|
| `mlhub/duck/sensors/<flux>` | robot → ML Hub | objet JSON des valeurs, ou `{"data": {...}, "ts": ...}` |
| `mlhub/duck/bin/<flux>` | robot → ML Hub | valeurs float32 petit-boutistes, sans en-tête |
| `mlhub/duck/schema` | robot → ML Hub | `{"stream": "imu", "fields": ["ax", ...]}` (à publier en `retain`) |
| `mlhub/duck/predict` | robot → ML Hub | `{"id", "model", "row", "version"}` |
| `mlhub/duck/prediction` | ML Hub → robot | même réponse que par WebSocket (`prediction` ou `error`) |
| `mlhub/duck/cmd` | ML Hub → robot | `{"type": "command", "id", "name", "data", "at"}` (QoS 1) |
| `mlhub/mlhub/status` | ML Hub | `online` / `offline` (retenu, message de dernière volonté) |

### Exemple : robot en Python (`pip install paho-mqtt`)

```python
import json, time
import paho.mqtt.client as mqtt

robot = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id="duck")
robot.on_message = lambda c, u, m: print(m.topic, json.loads(m.payload))
robot.connect("192.168.1.10", 1883)
robot.subscribe([("mlhub/duck/cmd", 1), ("mlhub/duck/prediction", 0)])
robot.loop_start()
while True:
    imu = {"ax": 0.0, "ay": 0.0, "az": 9.81}
    robot.publish("mlhub/duck/sensors/imu", json.dumps({"data": imu, "ts": time.time()}))
    robot.publish("mlhub/duck/predict", json.dumps({"id": 1, "model": "equilibre", "row": imu}))
    time.sleep(0.05)
```

## Stockage et analyse

Les mesures sont écrites dans la table `robot_samples` (PostgreSQL ou SQLite) par lots, toutes les demi-secondes,
dans un fil à part. Si la base ne suit pas, 20 000 mesures au plus attendent ; les suivantes sont comptées comme
perdues (tuile « Enregistrées en base »). Réglages : `MLHUB_REALTIME_STORE=0` (rien n'est écrit : affichage et
prédiction seulement), `MLHUB_REALTIME_DAYS` (30 jours par défaut, `0` : sans limite).

Pour entraîner un modèle sur ces mesures : bouton « Créer un dataset » d'un flux sur la page Temps réel, ou
`POST /api/v1/realtime/datasets` (période `since` / `until`). Le dataset apparaît dans **Entraîner** ; il reste
à y ajouter la colonne cible (par exemple en étiquetant les phases de marche) avant l'entraînement.

Deux flux créés séparément (par exemple `duck-imu` et `duck-joints`) se réunissent en un seul dataset avec
**Fusionner par timestamp**, en bas de la page Modèles, ou `POST /api/v1/datasets/merge` : chaque mesure du
premier flux reçoit la mesure du second la plus proche dans le temps, à 5 ms près par défaut. La colonne `ts`
(horloge du robot) est prise si les deux datasets l'ont, sinon `at` (réception par ML Hub).

## Limites

- Un seul processus serveur (comme le reste de ML Hub) : connexions, dernières valeurs et compteurs sont en
  mémoire et repartent de zéro au redémarrage ; les mesures déjà écrites restent en base.
- Le débit d'une clé d'API (`MLHUB_RATE_LIMIT`) est compté une fois à l'ouverture de la connexion WebSocket,
  pas à chaque message.
- Une prédiction par message : pour un modèle lent, espacer les demandes (les mesures continuent d'arriver
  pendant le calcul sur la même connexion, mais sont traitées après lui).
- Le pont MQTT n'est pas configurable depuis l'interface : variables d'environnement, puis redémarrage.
