# Exemples : robot connecté au temps réel de ML Hub

Trois fichiers, à copier ensemble sur le robot (ou à lancer depuis le PC pour essayer) :

| Fichier | Rôle | Dépendance |
|---|---|---|
| `fake_duck.py` | simulateur de capteurs type Open Duck Mini (IMU + 14 articulations), générateur de CSV étiqueté | aucune |
| `robot_websocket.py` | envoie les mesures par WebSocket, demande des prédictions, affiche réponses et commandes | `websockets` |
| `robot_mqtt.py` | même chose par un broker MQTT | `paho-mqtt` (2.x) |

Pas de numpy : les scripts tournent sur un Raspberry Pi Zero 2W. Les mesures partent par défaut en **trames
binaires float32** (36 octets pour une mesure IMU, contre environ 350 en JSON) ; `--json` passe au JSON lisible.
Protocole complet : [docs/realtime.md](../../docs/realtime.md).

## Essai complet en 4 étapes

1. Serveur avec la partie robotique : `MLHUB_ROBOTICS=1` (et `MLHUB_MQTT_HOST=...` pour MQTT), puis
   `uvicorn main:app --host 0.0.0.0 --port 8000` depuis `backend/`.
2. Dataset simulé, étiqueté `marche` / `arret` / `chute` :

   ```powershell
   python fake_duck.py --csv duck.csv --secondes 120
   ```

3. Dans ML Hub : importer `duck.csv`, entraîner une classification sur la colonne `etat` avec le nom de modèle
   `equilibre`.
4. Lancer le robot simulé :

   ```powershell
   python robot_websocket.py --host 192.168.1.20 --fake --model equilibre
   ```

   ```powershell
   python robot_mqtt.py --host 192.168.1.10 --fake --model equilibre
   ```

Les mesures apparaissent sur la page **Robotique › Temps réel** ; le script affiche une ligne par seconde de ce
qu'il envoie, et chaque prédiction (classe, probabilités, temps de calcul et aller-retour) ou commande reçue.
Avec le scénario `mixte` (par défaut), le robot simulé s'arrête et tombe de temps en temps : les prédictions
doivent suivre (`chute`, puis `arret`).

## Options communes

| Option | Défaut | Rôle |
|---|---|---|
| `--host`, `--port` | `127.0.0.1`, 8000 (WS) / 1883 (MQTT) | serveur ML Hub ou broker MQTT ; 8080 pour passer par nginx (NAS) |
| `--device` | `duck` | nom du robot |
| `--fake` | | données simulées ; sans cette option, `read_real_sensors()` de `fake_duck.py` est appelée (à écrire) |
| `--scenario` | `mixte` | `marche` (marche continue) ou `mixte` (marche, arrêts, chutes) |
| `--rate` | 50 | mesures par seconde et par flux |
| `--duree` | | arrêt après N secondes (sinon Ctrl+C) |
| `--json` | | JSON au lieu du binaire float32 |
| `--model`, `--version` | | modèle à interroger ; version promue par défaut |
| `--predict-every` | 25 | une prédiction toutes les N mesures (2 par seconde à 50 Hz) |
| `--seed` | | graine du simulateur, pour rejouer la même séquence |
| `--verbose` | | afficher chaque mesure envoyée |

WebSocket seulement : `--api-key` (ou variable `MLHUB_API_KEY`) si `MLHUB_AUTH=1`. MQTT seulement :
`--username`, `--password` (ou `MQTT_USERNAME`, `MQTT_PASSWORD`), `--prefix` (= `MLHUB_MQTT_PREFIX`) ; le
modèle doit figurer dans `MLHUB_MQTT_MODELS` si `MLHUB_AUTH=1`.

## Passer aux vrais capteurs

Remplacer `read_real_sensors()` dans `fake_duck.py` : elle doit renvoyer `{"imu": {...}, "joints": {...}}` avec
les champs de `STREAMS` (même ordre que le schéma déclaré pour les trames binaires). Modifier `STREAMS` si le
robot mesure autre chose ; un modèle entraîné sur les données simulées attend les mêmes colonnes.
