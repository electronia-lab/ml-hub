"""Temps réel : mesures des capteurs d'un robot, inférence à la volée et commandes, par WebSocket ou MQTT.

Deux transports, un même traitement :

- **WebSocket** (`/api/v1/realtime/ws?device=<nom>`) : le robot envoie des messages JSON (mesures, demandes de
  prédiction) ou des trames binaires légères (float32), et reçoit en retour les prédictions et les commandes.
- **MQTT** (pont vers un broker existant, activé par `MLHUB_MQTT_HOST`) : ML Hub s'abonne à
  `<préfixe>/<robot>/sensors/<flux>` (JSON), `…/bin/<flux>` (float32), `…/schema` et `…/predict`, et publie sur
  `<préfixe>/<robot>/prediction` et `<préfixe>/<robot>/cmd` (statut de ML Hub : `<préfixe>/mlhub/status`).

Les mesures sont aplaties ({"acc": {"x": 1}} → {"acc.x": 1}), gardées en mémoire pour le tableau de bord
(dernières valeurs, petite histoire par champ) et écrites en base (table `robot_samples`) par lots, dans un fil à
part : un robot qui envoie 100 messages par seconde ne fait pas 100 INSERT par seconde. La file d'écriture est
bornée : si la base ne suit pas, les mesures en trop sont comptées comme perdues au lieu d'épuiser la mémoire.
`MLHUB_REALTIME_STORE=0` n'écrit rien (affichage et inférence seulement) ; `MLHUB_REALTIME_DAYS` (30 par défaut,
0 : sans limite) fixe la durée de conservation.

Tout est en mémoire dans le processus du serveur (connexions, compteurs, dernières valeurs) : un seul processus
uvicorn, comme pour le reste de ML Hub.
"""
import asyncio
import io
import json
import logging
import math
import os
import queue
import re
import socket
import struct
import threading
import time
import uuid
from collections import deque
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
from typing import Callable, Optional

import sqlalchemy as sa
from starlette.concurrency import run_in_threadpool

import db
import storage

log = logging.getLogger("mlhub.realtime")

NAME_RE = re.compile(r"^[A-Za-z0-9_.-]{1,100}$")          # nom d'un robot
STREAM_RE = re.compile(r"^[A-Za-z0-9_.-]+(/[A-Za-z0-9_.-]+)*$")   # flux : « imu », « moteurs/gauche »
MAX_FIELDS = 200              # champs (après aplatissement) dans une mesure
MAX_MESSAGE_BYTES = 64 * 1024
QUEUE_MAX = 20_000            # mesures en attente d'écriture en base
FLUSH_ROWS = 500              # lignes par INSERT groupé
FLUSH_EVERY = 0.5             # secondes entre deux écritures
HISTORY = 60                  # valeurs numériques gardées par champ pour les courbes du tableau de bord
ONLINE_FOR = 5.0              # secondes : un robot sans connexion WebSocket est « actif » s'il a parlé depuis
RATE_WINDOW = 5.0             # secondes de la fenêtre du débit affiché
MAX_SAMPLES_PAGE = 1000
MAX_EXPORT_ROWS = 500_000
_PRUNE_EVERY = 600.0          # secondes entre deux purges des vieilles mesures

# Fonction de prédiction fournie par main.py (même chemin que l'API : validation, cache, dérive) :
# predictor(model, version ou None, row, user) -> {"model", "version", "task", "prediction", "probabilities", "warnings"}
predictor: Optional[Callable] = None

_lock = threading.Lock()
_devices: dict[str, dict] = {}
_schemas: dict[tuple[str, str], list[str]] = {}    # (robot, flux) → noms des valeurs des trames binaires
_connections: dict[str, list] = {}                 # robot → connexions WebSocket ouvertes
_counters = {"received": 0, "stored": 0, "dropped": 0, "lost": 0, "predictions": 0, "errors": 0}
_queue: "queue.Queue" = queue.Queue(maxsize=QUEUE_MAX)
_write_lock = threading.Lock()
_writer: Optional[threading.Thread] = None
_stop = threading.Event()
_last_prune = 0.0


def _db():
    return db.engine(storage.MODELS.parent)


def _env_int(name: str, default: int) -> int:
    try:
        return max(0, int(os.environ.get(name, str(default))))
    except ValueError:
        return default


def enabled() -> bool:
    """Partie robotique activée (MLHUB_ROBOTICS=1). Éteinte par défaut : routes en 404, pas de pont MQTT,
    page absente de l'interface ; ML Hub fonctionne alors exactement comme sans ce module."""
    return os.environ.get("MLHUB_ROBOTICS", "0").strip() == "1"


def store_enabled() -> bool:
    return os.environ.get("MLHUB_REALTIME_STORE", "1").strip() != "0"


def keep_days() -> int:
    return _env_int("MLHUB_REALTIME_DAYS", 30)


def _now_iso() -> str:
    return datetime.now().isoformat(timespec="milliseconds")


def _dumps(msg: dict) -> str:
    """JSON valide (NaN et infinis en null, types numpy convertis)."""
    return json.dumps(storage._json_safe(msg), default=str)


# ---------- validation et aplatissement ----------
def check_device(device) -> str:
    device = str(device or "").strip()
    if not NAME_RE.match(device):
        raise ValueError("Nom de robot invalide : 1 à 100 caractères parmi lettres, chiffres, « _ », « - » et « . ».")
    return device


def check_stream(stream) -> str:
    stream = str(stream or "").strip()
    if len(stream) > 100 or not STREAM_RE.match(stream):
        raise ValueError("Nom de flux invalide (par exemple « imu » ou « moteurs/gauche ») : lettres, chiffres, "
                         "« _ », « - », « . » et « / » entre deux parties, 100 caractères au plus.")
    return stream


def _scalar(v):
    if isinstance(v, bool) or v is None:
        return v
    if isinstance(v, (int, float)):
        return v if math.isfinite(v) else None     # NaN, infini : JSON invalide, gardés comme valeur absente
    if isinstance(v, str):
        return v[:500]
    return json.dumps(v)[:500]


def flatten(data, prefix: str = "") -> dict:
    """{"acc": {"x": 1}, "pos": [1, 2]} → {"acc.x": 1, "pos.0": 1, "pos.1": 2}."""
    out = {}
    items = data.items() if isinstance(data, dict) else enumerate(data)
    for k, v in items:
        key = f"{prefix}{k}"
        if isinstance(v, (dict, list)) and v:
            out.update(flatten(v, key + "."))
        else:
            out[key] = _scalar(v)
        if len(out) > MAX_FIELDS:
            raise ValueError(f"Trop de valeurs dans une mesure : {MAX_FIELDS} au plus.")
    return out


def _check_data(data) -> dict:
    if isinstance(data, list) and data and all(isinstance(v, (int, float)) for v in data):
        data = {f"v{i}": v for i, v in enumerate(data)}
    if not isinstance(data, dict) or not data:
        raise ValueError("« data » doit être un objet JSON non vide, par exemple {\"ax\": 0.1, \"ay\": -9.8}.")
    return flatten(data)


def _check_ts(ts) -> Optional[float]:
    if ts is None:
        return None
    if isinstance(ts, bool) or not isinstance(ts, (int, float)) or not math.isfinite(ts):
        raise ValueError("« ts » doit être un nombre (secondes depuis 1970, ou millisecondes).")
    return float(ts) / 1000.0 if ts > 1e11 else float(ts)    # millisecondes acceptées


def set_schema(device: str, stream: str, fields) -> list[str]:
    """Noms des valeurs des trames binaires d'un flux (dans l'ordre)."""
    if not isinstance(fields, list) or not fields or len(fields) > MAX_FIELDS \
            or not all(isinstance(f, str) and 0 < len(f) <= 100 for f in fields):
        raise ValueError(f"« fields » doit être une liste de 1 à {MAX_FIELDS} noms.")
    with _lock:
        _schemas[(device, stream)] = list(fields)
    return list(fields)


def _floats(device: str, stream: str, payload: bytes) -> dict:
    if len(payload) % 4:
        raise ValueError("Trame binaire invalide : les valeurs sont des float32 (4 octets chacune).")
    values = struct.unpack(f"<{len(payload) // 4}f", payload)
    if not values:
        raise ValueError("Trame binaire vide.")
    if len(values) > MAX_FIELDS:
        raise ValueError(f"Trop de valeurs dans une mesure : {MAX_FIELDS} au plus.")
    with _lock:
        names = _schemas.get((device, stream))
    if names and len(names) == len(values):
        return {n: _scalar(v) for n, v in zip(names, values)}
    return {f"v{i}": _scalar(v) for i, v in enumerate(values)}


def decode_binary(device: str, frame: bytes) -> tuple[str, dict]:
    """Trame WebSocket binaire : 1 octet (longueur n du nom du flux), le nom (n octets ASCII), puis les valeurs
    en float32 petit-boutiste. Renvoie (flux, valeurs nommées d'après le schéma déclaré, sinon v0, v1…)."""
    if not frame:
        raise ValueError("Trame binaire vide.")
    n = frame[0]
    if n == 0 or len(frame) < 1 + n:
        raise ValueError("Trame binaire invalide : 1 octet de longueur, le nom du flux, puis des float32.")
    stream = check_stream(frame[1:1 + n].decode("ascii", errors="replace"))
    return stream, _floats(device, stream, frame[1 + n:])


# ---------- réception d'une mesure ----------
def _device_state(device: str) -> dict:
    d = _devices.get(device)
    if d is None:
        d = _devices[device] = {"device": device, "first_seen": time.time(), "last_seen": 0.0, "sources": set(),
                                "received": 0, "predictions": 0, "errors": 0, "streams": {},
                                "times": deque(maxlen=5000), "last_prediction": None,
                                "last_error": None}
    return d


def ingest(device: str, stream: str, data, source: str, ts=None) -> dict:
    """Enregistre une mesure (tableau de bord, puis base par lots). Lève ValueError si elle est invalide."""
    device, stream = check_device(device), check_stream(stream)
    values = {str(k)[:100]: v for k, v in _check_data(data).items()}
    ts = _check_ts(ts)
    now = time.time()
    with _lock:
        d = _device_state(device)
        d["last_seen"] = now
        d["sources"].add(source)
        d["received"] += 1
        d["times"].append(now)
        s = d["streams"].get(stream)
        if s is None:
            s = d["streams"][stream] = {"count": 0, "history": {}}
        s["count"] += 1
        s["at"], s["ts"], s["values"] = now, ts, values
        for k, v in values.items():
            if isinstance(v, (int, float)) and not isinstance(v, bool):
                h = s["history"].get(k)
                if h is None:
                    if len(s["history"]) >= 50:    # courbes : 50 champs au plus par flux
                        continue
                    h = s["history"][k] = deque(maxlen=HISTORY)
                h.append(v)
        _counters["received"] += 1
    if store_enabled():
        row = {"at": datetime.fromtimestamp(now).isoformat(timespec="milliseconds"), "device": device,
               "stream": stream, "source": source, "ts": ts, "data": values}
        try:
            _queue.put_nowait(row)
        except queue.Full:
            with _lock:
                _counters["dropped"] += 1
        _ensure_writer()
    return values


def _error(device: Optional[str], detail: str):
    with _lock:
        _counters["errors"] += 1
        if device and device in _devices:
            _devices[device]["errors"] += 1
            _devices[device]["last_error"] = {"at": _now_iso(), "detail": detail[:300]}


# ---------- écriture en base, par lots ----------
def _ensure_writer():
    global _writer
    if _writer is not None and _writer.is_alive():
        return
    with _write_lock:
        if _writer is not None and _writer.is_alive():
            return
        _stop.clear()
        _writer = threading.Thread(target=_write_loop, name="mlhub-realtime-writer", daemon=True)
        _writer.start()


def _write_loop():
    while not _stop.is_set():
        time.sleep(FLUSH_EVERY)
        try:
            flush()
        except Exception:
            log.exception("Temps réel : écriture des mesures impossible")


def flush() -> int:
    """Écrit en base les mesures en attente. Renvoie le nombre de lignes écrites."""
    global _last_prune
    written = 0
    with _write_lock:
        while True:
            batch = []
            while len(batch) < FLUSH_ROWS:
                try:
                    batch.append(_queue.get_nowait())
                except queue.Empty:
                    break
            if not batch:
                break
            try:
                with _db().begin() as c:
                    c.execute(db.robot_samples.insert(), batch)
                written += len(batch)
                with _lock:
                    _counters["stored"] += len(batch)
            except Exception:
                with _lock:
                    _counters["lost"] += len(batch)
                log.exception("Temps réel : %d mesure(s) non écrite(s) en base", len(batch))
                break
        if time.monotonic() - _last_prune > _PRUNE_EVERY:
            _last_prune = time.monotonic()
            try:
                prune()
            except Exception:
                log.exception("Temps réel : purge des vieilles mesures impossible")
    return written


def prune() -> int:
    days = keep_days()
    if not days:
        return 0
    limit = (datetime.now() - timedelta(days=days)).isoformat(timespec="milliseconds")
    with _db().begin() as c:
        return c.execute(db.robot_samples.delete().where(db.robot_samples.c.at < limit)).rowcount or 0


# ---------- inférence ----------
def predict(device: Optional[str], model, row, version=None, user: Optional[str] = None,
            request_id=None) -> dict:
    """Prédiction d'une ligne par un modèle versionné (promue, sinon la plus récente, ou `version`).
    Renvoie le message de réponse ({"type": "prediction", ...} ou {"type": "error", ...}) ; ne lève jamais."""
    started = time.perf_counter()
    base = {"id": request_id} if request_id is not None else {}
    try:
        if not isinstance(model, str) or not model:
            raise ValueError("« model » : nom du modèle à utiliser.")
        if not isinstance(row, dict) or not row:
            raise ValueError("« row » : objet JSON des colonnes attendues par le modèle.")
        if version is not None and (isinstance(version, bool) or not isinstance(version, int)):
            raise ValueError("« version » doit être un entier.")
        if predictor is None:
            raise RuntimeError("Inférence indisponible.")
        out = predictor(model, version, row, user)
    except Exception as e:
        _error(device, str(e))
        return {"type": "error", **base, "detail": str(e) or e.__class__.__name__}
    msg = {"type": "prediction", **base, **out, "latency_ms": round((time.perf_counter() - started) * 1000, 2)}
    with _lock:
        _counters["predictions"] += 1
        if device:
            d = _device_state(device)
            d["predictions"] += 1
            d["last_seen"] = time.time()
            d["last_prediction"] = {"at": _now_iso(), "model": msg.get("model"), "version": msg.get("version"),
                                    "prediction": msg.get("prediction"), "latency_ms": msg["latency_ms"]}
    return msg


# ---------- connexions WebSocket ----------
class Connection:
    """Une connexion WebSocket ouverte : envois sérialisés (réponses et commandes venant d'autres fils)."""

    def __init__(self, ws, device: str, user: Optional[str]):
        self.ws, self.device, self.user = ws, device, user
        self.loop = asyncio.get_running_loop()
        self.send_lock = asyncio.Lock()
        self.since = time.time()

    async def send(self, msg: dict):
        async with self.send_lock:
            await self.ws.send_text(_dumps(msg))

    def send_threadsafe(self, msg: dict, timeout: float = 2.0) -> bool:
        try:
            asyncio.run_coroutine_threadsafe(self.send(msg), self.loop).result(timeout)
            return True
        except Exception:
            return False


def _register(conn: Connection):
    with _lock:
        _connections.setdefault(conn.device, []).append(conn)
        d = _device_state(conn.device)
        d["sources"].add("ws")
        d["last_seen"] = time.time()


def _unregister(conn: Connection):
    with _lock:
        lst = _connections.get(conn.device, [])
        if conn in lst:
            lst.remove(conn)
        if not lst:
            _connections.pop(conn.device, None)


async def handle_text(conn: Connection, text: str) -> Optional[dict]:
    """Un message JSON du robot. Renvoie la réponse à envoyer (ou None)."""
    if len(text.encode("utf-8")) > MAX_MESSAGE_BYTES:
        _error(conn.device, "message trop long")
        return {"type": "error", "detail": f"Message trop long : {MAX_MESSAGE_BYTES // 1024} Ko au plus."}
    try:
        msg = json.loads(text)
    except ValueError:
        _error(conn.device, "JSON invalide")
        return {"type": "error", "detail": "Message illisible : un objet JSON est attendu."}
    if not isinstance(msg, dict):
        return {"type": "error", "detail": "Message illisible : un objet JSON est attendu."}
    kind, rid = msg.get("type"), msg.get("id")
    base = {"id": rid} if rid is not None else {}
    try:
        if kind == "sample":
            ingest(conn.device, msg.get("stream"), msg.get("data"), "ws", msg.get("ts"))
            return {"type": "ack", **base} if msg.get("ack") else None
        if kind == "samples":
            items = msg.get("items")
            if not isinstance(items, list) or not items or len(items) > 1000:
                raise ValueError("« items » : liste de 1 à 1000 mesures {stream, data, ts}.")
            for it in items:
                if not isinstance(it, dict):
                    raise ValueError("Chaque mesure de « items » est un objet {stream, data, ts}.")
                ingest(conn.device, it.get("stream"), it.get("data"), "ws", it.get("ts"))
            return {"type": "ack", **base, "count": len(items)} if msg.get("ack") else None
        if kind == "schema":
            fields = set_schema(conn.device, check_stream(msg.get("stream")), msg.get("fields"))
            return {"type": "ack", **base, "stream": msg.get("stream"), "fields": fields}
        if kind == "predict":
            return await run_in_threadpool(   # calcul hors de la boucle asyncio
                predict, conn.device, msg.get("model"), msg.get("row"), msg.get("version"), conn.user, rid)
        if kind == "ping":
            return {"type": "pong", **base, "time": time.time()}
        raise ValueError("Type de message inconnu : sample, samples, schema, predict ou ping.")
    except ValueError as e:
        _error(conn.device, str(e))
        return {"type": "error", **base, "detail": str(e)}


def handle_binary(conn: Connection, frame: bytes) -> Optional[dict]:
    try:
        stream, values = decode_binary(conn.device, frame)
        ingest(conn.device, stream, values, "ws")
        return None
    except ValueError as e:
        _error(conn.device, str(e))
        return {"type": "error", "detail": str(e)}


async def serve(ws, device: str, user: Optional[dict]):
    """Boucle d'une connexion WebSocket déjà authentifiée et acceptée."""
    conn = Connection(ws, device, user["username"] if user else None)
    _register(conn)
    log.info("Temps réel : robot « %s » connecté par WebSocket", device)
    try:
        await conn.send({"type": "hello", "device": device, "server": "ML Hub", "time": time.time(),
                         "max_message_bytes": MAX_MESSAGE_BYTES})
        while True:
            message = await ws.receive()
            if message["type"] == "websocket.disconnect":
                break
            if message.get("bytes") is not None:
                reply = handle_binary(conn, message["bytes"])
            elif message.get("text") is not None:
                reply = await handle_text(conn, message["text"])
            else:
                reply = None
            if reply is not None:
                await conn.send(reply)
    except Exception as e:      # connexion coupée par le robot (réseau, redémarrage) : rien d'anormal
        if e.__class__.__name__ not in ("WebSocketDisconnect", "ClientDisconnected", "ConnectionClosed"):
            log.warning("Temps réel : connexion de « %s » interrompue (%s)", device, e)
    finally:
        _unregister(conn)
        log.info("Temps réel : robot « %s » déconnecté", device)


# ---------- commandes vers le robot ----------
def send_command(device: str, name, data=None) -> dict:
    """Envoie une commande au robot par toutes les voies ouvertes (WebSocket, MQTT). ValueError si aucune."""
    device = check_device(device)
    if not isinstance(name, str) or not name.strip() or len(name) > 100:
        raise ValueError("« name » : nom de la commande (100 caractères au plus).")
    msg = {"type": "command", "id": uuid.uuid4().hex[:12], "name": name.strip(),
           "data": data if data is not None else {}, "at": _now_iso()}
    with _lock:
        conns = list(_connections.get(device, []))
    sent_ws = sum(1 for c in conns if c.send_threadsafe(msg))
    sent_mqtt = bridge.publish_command(device, msg)
    if not sent_ws and not sent_mqtt:
        raise LookupError(f"Robot « {device} » injoignable : aucune connexion WebSocket ouverte et pont MQTT "
                          "non connecté.")
    return {"id": msg["id"], "websocket": sent_ws, "mqtt": sent_mqtt}


# ---------- pont MQTT ----------
class MqttBridge:
    """Client MQTT (paho-mqtt) relié au broker du réseau local. Les rappels arrivent dans le fil de paho ;
    les prédictions sont faites dans un petit groupe de fils pour ne jamais bloquer la réception."""

    def __init__(self):
        self.client = None
        self.state = "disabled"
        self.error: Optional[str] = None
        self.since: Optional[float] = None
        self.prefix = "mlhub"
        self.host = ""
        self.port = 1883
        self.received = 0
        self._pool: Optional[ThreadPoolExecutor] = None

    # configuration
    @staticmethod
    def models_allowed() -> Optional[set]:
        """Modèles utilisables par MQTT : None = tous. MLHUB_MQTT_MODELS (noms séparés par des virgules) ;
        par défaut tous sans MLHUB_AUTH, aucun avec MLHUB_AUTH (les messages MQTT ne portent pas de compte)."""
        raw = os.environ.get("MLHUB_MQTT_MODELS")
        if raw is None or not raw.strip():
            import auth
            return set() if auth.enabled() else None
        names = {n.strip() for n in raw.split(",") if n.strip()}
        return None if "*" in names else names

    def status(self) -> dict:
        return {"enabled": self.state != "disabled", "state": self.state, "host": self.host or None,
                "port": self.port if self.host else None, "prefix": self.prefix, "error": self.error,
                "since": datetime.fromtimestamp(self.since).isoformat(timespec="seconds") if self.since else None,
                "received": self.received}

    def _set(self, state: str, error: Optional[str] = None):
        self.state, self.error, self.since = state, error, time.time()

    def start(self):
        host = os.environ.get("MLHUB_MQTT_HOST", "").strip()
        if not host or self.client is not None:
            return False
        try:
            import paho.mqtt.client as mqtt
        except ImportError:
            self._set("error", "paho-mqtt n'est pas installé (pip install -r requirements.txt).")
            log.error("Pont MQTT : %s", self.error)
            return False
        self.host, self.port = host, _env_int("MLHUB_MQTT_PORT", 1883) or 1883
        self.prefix = os.environ.get("MLHUB_MQTT_PREFIX", "mlhub").strip().strip("/") or "mlhub"
        cid = os.environ.get("MLHUB_MQTT_CLIENT_ID", "").strip() or f"mlhub-{socket.gethostname()}"[:60]
        client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id=cid)
        user = os.environ.get("MLHUB_MQTT_USERNAME", "").strip()
        if user:
            client.username_pw_set(user, os.environ.get("MLHUB_MQTT_PASSWORD") or None)
        if os.environ.get("MLHUB_MQTT_TLS", "0").strip() == "1":
            client.tls_set()
        client.will_set(f"{self.prefix}/mlhub/status", "offline", qos=1, retain=True)
        client.reconnect_delay_set(1, 30)
        client.on_connect = self._on_connect
        client.on_disconnect = self._on_disconnect
        client.on_connect_fail = self._on_connect_fail
        client.on_message = self._on_message
        self._pool = ThreadPoolExecutor(max_workers=2, thread_name_prefix="mlhub-mqtt-predict")
        self.client = client
        self._set("connecting")
        try:
            client.connect_async(self.host, self.port, keepalive=30)
            client.loop_start()     # fil réseau de paho, reconnexion automatique
        except Exception as e:
            self._set("error", str(e))
            log.error("Pont MQTT : connexion à %s:%s impossible (%s)", self.host, self.port, e)
        log.info("Pont MQTT : broker %s:%s, préfixe « %s »", self.host, self.port, self.prefix)
        return True

    def stop(self):
        client, self.client = self.client, None
        if client is None:
            return
        try:
            if self.state == "connected":
                client.publish(f"{self.prefix}/mlhub/status", "offline", qos=1, retain=True).wait_for_publish(2)
            client.disconnect()
            client.loop_stop()
        except Exception:
            log.exception("Pont MQTT : arrêt")
        if self._pool:
            self._pool.shutdown(wait=False, cancel_futures=True)
            self._pool = None
        self._set("disabled")

    # rappels de paho
    def _on_connect(self, client, _userdata, _flags, reason_code, _properties=None):
        if getattr(reason_code, "is_failure", False):
            self._set("error", f"connexion refusée par le broker ({reason_code})")
            log.error("Pont MQTT : %s", self.error)
            return
        p = self.prefix
        client.subscribe([(f"{p}/+/sensors/#", 0), (f"{p}/+/bin/#", 0), (f"{p}/+/predict", 0),
                          (f"{p}/+/schema", 1)])
        client.publish(f"{p}/mlhub/status", "online", qos=1, retain=True)
        self._set("connected")
        log.info("Pont MQTT : connecté à %s:%s", self.host, self.port)

    def _on_connect_fail(self, _client, _userdata):
        if self.client is not None:
            self._set("disconnected", f"broker {self.host}:{self.port} injoignable, nouvel essai automatique")

    def _on_disconnect(self, _client, _userdata, _flags, reason_code, _properties=None):
        if self.client is not None:
            self._set("disconnected", None if str(reason_code) in ("Success", "Normal disconnection")
                      else f"connexion perdue ({reason_code}), nouvel essai automatique")

    def _on_message(self, _client, _userdata, msg):
        try:
            self.handle(msg.topic, msg.payload)
        except Exception:
            log.exception("Pont MQTT : message de %s non traité", msg.topic)

    # traitement (appelé directement par les tests)
    def handle(self, topic: str, payload: bytes):
        """<préfixe>/<robot>/sensors/<flux> (JSON), …/bin/<flux> (float32), …/schema, …/predict."""
        if not topic.startswith(self.prefix + "/"):
            return
        parts = topic[len(self.prefix) + 1:].split("/")
        if len(parts) < 2 or parts[0] == "mlhub":
            return
        self.received += 1
        try:
            device = check_device(parts[0])
        except ValueError:
            _error(None, f"MQTT : robot invalide dans {topic}")
            return
        kind = parts[1]
        if len(payload) > MAX_MESSAGE_BYTES:
            _error(device, f"MQTT : message trop long sur {topic}")
            return
        try:
            if kind == "bin" and len(parts) >= 3:       # binaire : float32 petit-boutistes
                stream = check_stream("/".join(parts[2:]))
                ingest(device, stream, _floats(device, stream, payload), "mqtt")
            elif kind == "sensors" and len(parts) >= 3:
                stream = check_stream("/".join(parts[2:]))
                msg = self._json(payload)
                if msg is None:
                    raise ValueError("mesure illisible : objet JSON attendu (binaire : topic …/bin/<flux>).")
                if isinstance(msg, dict) and "data" in msg:
                    ingest(device, stream, msg["data"], "mqtt", msg.get("ts"))
                else:                                    # l'objet (ou la liste de nombres) est la mesure
                    ingest(device, stream, msg, "mqtt")
            elif kind == "schema" and len(parts) == 2:
                msg = self._json(payload)
                if not isinstance(msg, dict):
                    raise ValueError("schema : objet JSON {stream, fields} attendu.")
                set_schema(device, check_stream(msg.get("stream")), msg.get("fields"))
            elif kind == "predict" and len(parts) == 2:
                msg = self._json(payload)
                if not isinstance(msg, dict):
                    raise ValueError("predict : objet JSON {id, model, row, version} attendu.")
                self._predict(device, msg)
        except ValueError as e:
            _error(device, f"MQTT ({topic}) : {e}")

    @staticmethod
    def _json(payload: bytes):
        try:
            return json.loads(payload.decode("utf-8"))
        except (UnicodeDecodeError, ValueError):
            return None

    def _predict(self, device: str, msg: dict):
        rid = msg.get("id")
        allowed = self.models_allowed()
        if allowed is not None and msg.get("model") not in allowed:
            _error(device, f"MQTT : modèle « {msg.get('model')} » non autorisé")
            self.publish(f"{self.prefix}/{device}/prediction", {
                "type": "error", **({"id": rid} if rid is not None else {}),
                "detail": f"Modèle « {msg.get('model')} » non autorisé par MQTT (MLHUB_MQTT_MODELS)."})
            return

        def run():
            reply = predict(device, msg.get("model"), msg.get("row"), msg.get("version"), "mqtt", rid)
            self.publish(f"{self.prefix}/{device}/prediction", reply)
        if self._pool is not None:
            self._pool.submit(run)
        else:              # sans fil de calcul (tests) : tout de suite
            run()

    def publish(self, topic: str, payload: dict, qos: int = 0) -> bool:
        client = self.client
        if client is None or self.state != "connected":
            return False
        try:
            info = client.publish(topic, _dumps(payload), qos=qos)
            return getattr(info, "rc", 0) == 0
        except Exception:
            log.exception("Pont MQTT : publication sur %s impossible", topic)
            return False

    def publish_command(self, device: str, msg: dict) -> bool:
        return self.publish(f"{self.prefix}/{device}/cmd", msg, qos=1)


bridge = MqttBridge()


def start():
    """Au démarrage du serveur : pont MQTT si la robotique est activée et MLHUB_MQTT_HOST défini."""
    if enabled():
        bridge.start()


def stop():
    bridge.stop()
    _stop.set()
    try:
        flush()
    except Exception:
        log.exception("Temps réel : dernières mesures non écrites")


def reset():
    """Tests : oublie robots, connexions, schémas, compteurs et mesures en attente."""
    with _lock:
        _devices.clear()
        _schemas.clear()
        _connections.clear()
        for k in _counters:
            _counters[k] = 0
    while True:
        try:
            _queue.get_nowait()
        except queue.Empty:
            break


# ---------- lecture (tableau de bord, analyse) ----------
def status() -> dict:
    now = time.time()
    devices = []
    with _lock:
        for d in sorted(_devices.values(), key=lambda d: d["device"]):
            conns = _connections.get(d["device"], [])
            age = now - d["last_seen"] if d["last_seen"] else None
            recent = sum(1 for t in d["times"] if now - t <= RATE_WINDOW)   # messages par seconde, 5 s
            rate = recent / max(1.0, min(RATE_WINDOW, now - d["first_seen"]))
            streams = [{"name": name, "count": s["count"],
                        "at": datetime.fromtimestamp(s["at"]).isoformat(timespec="milliseconds"),
                        "ts": s["ts"], "values": dict(s["values"]),
                        "history": {k: list(h) for k, h in s["history"].items()}}
                       for name, s in sorted(d["streams"].items())]
            devices.append({
                "device": d["device"], "websocket_connections": len(conns),
                "online": bool(conns) or (age is not None and age < ONLINE_FOR),
                "sources": sorted(d["sources"]),
                "last_seen": datetime.fromtimestamp(d["last_seen"]).isoformat(timespec="milliseconds")
                if d["last_seen"] else None,
                "age_s": round(age, 2) if age is not None else None,
                "received": d["received"], "rate_hz": round(rate, 2), "predictions": d["predictions"],
                "errors": d["errors"], "last_error": d["last_error"], "last_prediction": d["last_prediction"],
                "streams": streams})
        counters = dict(_counters)
    return {"devices": devices, "mqtt": bridge.status(),
            "storage": {"enabled": store_enabled(), "keep_days": keep_days(), "queued": _queue.qsize(),
                        **{k: counters[k] for k in ("stored", "dropped", "lost")}},
            "received": counters["received"], "predictions": counters["predictions"], "errors": counters["errors"]}


def _filters(q, device: Optional[str], stream: Optional[str], since: Optional[str], until: Optional[str]):
    t = db.robot_samples
    if device:
        q = q.where(t.c.device == device)
    if stream:
        q = q.where(t.c.stream == stream)
    if since:
        q = q.where(t.c.at >= since)
    if until:
        q = q.where(t.c.at < until)
    return q


def samples(device: Optional[str] = None, stream: Optional[str] = None, limit: int = 100,
            before: Optional[int] = None) -> dict:
    """Mesures enregistrées, les plus récentes d'abord. `before` : id de la dernière déjà lue."""
    flush()
    limit = max(1, min(int(limit), MAX_SAMPLES_PAGE))
    t = db.robot_samples
    q = _filters(sa.select(t).order_by(t.c.id.desc()).limit(limit + 1), device, stream, None, None)
    if before is not None:
        q = q.where(t.c.id < before)
    with _db().connect() as c:
        rows = list(c.execute(q))
        counts = [{"device": r.device, "stream": r.stream, "count": r.n} for r in c.execute(
            sa.select(t.c.device, t.c.stream, sa.func.count().label("n")).group_by(t.c.device, t.c.stream)
            .order_by(t.c.device, t.c.stream))]
    return {"items": [{"id": r.id, "at": r.at, "device": r.device, "stream": r.stream, "source": r.source,
                       "ts": r.ts, "data": r.data} for r in rows[:limit]],
            "more": len(rows) > limit, "streams": counts}


def delete_samples(device: Optional[str] = None, stream: Optional[str] = None) -> int:
    flush()
    with _db().begin() as c:
        return c.execute(_filters(db.robot_samples.delete(), device, stream, None, None)).rowcount or 0


def export_dataset(device: str, stream: Optional[str] = None, name: Optional[str] = None,
                   since: Optional[str] = None, until: Optional[str] = None) -> dict:
    """Crée un dataset CSV (une ligne par mesure, une colonne par valeur) à entraîner dans ML Hub."""
    import pandas as pd
    device = check_device(device)
    stream = check_stream(stream) if stream else None
    flush()
    t = db.robot_samples
    q = _filters(sa.select(t.c.at, t.c.ts, t.c.stream, t.c.data).order_by(t.c.id).limit(MAX_EXPORT_ROWS + 1),
                 device, stream, since, until)
    with _db().connect() as c:
        rows = list(c.execute(q))
    if not rows:
        raise ValueError("Aucune mesure enregistrée pour ce robot" + (f" et ce flux ({stream})" if stream else "")
                         + " sur cette période.")
    if len(rows) > MAX_EXPORT_ROWS:
        raise ValueError(f"Trop de mesures ({MAX_EXPORT_ROWS} au plus) : réduis la période (since, until).")
    records = []
    for r in rows:
        rec = {"at": r.at, "ts": r.ts}
        if not stream:
            rec["stream"] = r.stream
        rec.update(r.data or {})
        records.append(rec)
    df = pd.DataFrame.from_records(records)
    if df["ts"].isna().all():
        df = df.drop(columns=["ts"])
    buf = io.StringIO()
    df.to_csv(buf, index=False)
    base = name or (f"{device}-{stream.replace('/', '-')}" if stream else device)
    ds_id = storage.save_dataset(f"{base}.csv", buf.getvalue().encode("utf-8"))
    return {"id": ds_id, "n_rows": len(df), "columns": list(df.columns)}
