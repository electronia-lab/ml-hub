"""Robot ↔ ML Hub par MQTT : publie les mesures sur le broker, demande des prédictions, affiche les réponses.

Dépendance : ``pip install paho-mqtt`` (version 2 ; fake_duck.py doit être dans le même dossier).

    python robot_mqtt.py --host 192.168.1.10 --fake
    python robot_mqtt.py --host 192.168.1.10 --fake --model equilibre
    python robot_mqtt.py --fake --json --rate 2              # JSON lisible, lent, pour voir les topics

Topics (préfixe « mlhub », robot « duck ») : mlhub/duck/bin/<flux> (binaire) ou mlhub/duck/sensors/<flux>
(JSON), mlhub/duck/schema, mlhub/duck/predict ; réponses sur mlhub/duck/prediction, commandes sur
mlhub/duck/cmd. Voir docs/realtime.md (« Topics MQTT »). Côté ML Hub : MLHUB_ROBOTICS=1 et MLHUB_MQTT_HOST.
"""
import argparse
import json
import os
import struct
import sys
import threading
import time

import paho.mqtt.client as mqtt

from fake_duck import STREAMS, FakeDuck, read_real_sensors, short


def main():
    if hasattr(sys.stdout, "reconfigure"):     # console Windows : pas d'erreur sur les accents
        sys.stdout.reconfigure(errors="replace")
    ap = argparse.ArgumentParser(description="Robot de démonstration pour le temps réel de ML Hub (MQTT).")
    ap.add_argument("--host", default="127.0.0.1", help="adresse du broker MQTT (défaut 127.0.0.1)")
    ap.add_argument("--port", type=int, default=1883, help="port du broker (défaut 1883)")
    ap.add_argument("--username", default=os.environ.get("MQTT_USERNAME"), help="compte du broker, si besoin")
    ap.add_argument("--password", default=os.environ.get("MQTT_PASSWORD"))
    ap.add_argument("--prefix", default="mlhub", help="préfixe des topics (MLHUB_MQTT_PREFIX, défaut mlhub)")
    ap.add_argument("--device", default="duck", help="nom du robot (défaut duck)")
    ap.add_argument("--fake", action="store_true", help="données simulées d'un Open Duck Mini")
    ap.add_argument("--scenario", choices=["marche", "mixte"], default="mixte",
                    help="marche continue, ou alternance marche / arrêt / chute (défaut mixte)")
    ap.add_argument("--rate", type=float, default=50, help="mesures par seconde et par flux (défaut 50)")
    ap.add_argument("--duree", type=float, default=None, help="arrêt après N secondes (défaut : Ctrl+C)")
    ap.add_argument("--json", action="store_true", help="mesures en JSON au lieu de float32 binaire")
    ap.add_argument("--model", help="modèle à interroger (doit être autorisé par MLHUB_MQTT_MODELS)")
    ap.add_argument("--version", type=int, help="version du modèle (défaut : promue, sinon la plus récente)")
    ap.add_argument("--predict-every", type=int, default=25, help="une prédiction toutes les N mesures (défaut 25)")
    ap.add_argument("--seed", type=int, default=None, help="graine du simulateur")
    ap.add_argument("--verbose", action="store_true", help="afficher chaque mesure publiée")
    args = ap.parse_args()
    if args.rate <= 0 or args.predict_every < 1:
        ap.error("--rate doit être positif et --predict-every au moins 1")

    base = f"{args.prefix}/{args.device}"
    stats = {"sent": 0, "bytes": 0, "predictions": 0, "errors": 0}
    pending, lock = {}, threading.Lock()
    connected = threading.Event()

    def on_connect(client, _userdata, _flags, reason, _props):
        if reason.is_failure:
            print(f"Connexion refusée par le broker : {reason}")
            return
        print(f"Connecté au broker {args.host}:{args.port}")
        client.subscribe([(f"{base}/prediction", 0), (f"{base}/cmd", 1), (f"{args.prefix}/mlhub/status", 0)])
        print(f"  abonné à {base}/prediction, {base}/cmd et {args.prefix}/mlhub/status")
        if not args.json:
            for stream, fields in STREAMS.items():   # retenu : ML Hub le relit s'il démarre après le robot
                client.publish(f"{base}/schema", json.dumps({"stream": stream, "fields": fields}), qos=1,
                               retain=True)
                print(f"-> {base}/schema « {stream} » : {', '.join(fields)}")
        connected.set()

    def on_message(_client, _userdata, m):
        if m.topic.endswith("/mlhub/status"):
            print(f"<- ML Hub {m.payload.decode(errors='replace')}")
            return
        try:
            msg = json.loads(m.payload)
        except ValueError:
            print(f"<- {m.topic} : {m.payload[:80]!r}")
            return
        if msg.get("type") == "prediction":
            with lock:
                stats["predictions"] += 1
                sent = pending.pop(msg.get("id"), None)
            rtt = f", aller-retour {(time.perf_counter() - sent) * 1000:.1f} ms" if sent else ""
            proba = msg.get("probabilities")
            proba = " " + " ".join(f"{k}:{v:.2f}" for k, v in proba.items()) if isinstance(proba, dict) else ""
            print(f"<- prédiction #{msg.get('id')} {msg.get('model')} v{msg.get('version')} : "
                  f"{msg.get('prediction')}{proba} (calcul {msg.get('latency_ms')} ms{rtt})")
        elif msg.get("type") == "command":
            print(f"<- COMMANDE {msg.get('name')} {json.dumps(msg.get('data'), ensure_ascii=False)}")
        elif msg.get("type") == "error":
            with lock:
                stats["errors"] += 1
                pending.pop(msg.get("id"), None)
            print(f"<- erreur (id {msg.get('id')}) : {msg.get('detail')}")
        else:
            print(f"<- {m.topic} : {msg}")

    stopping = threading.Event()

    def on_disconnect(_client, _userdata, _flags, reason, _props):
        connected.clear()
        if not stopping.is_set():
            print(f"Déconnecté du broker ({reason}) ; nouvel essai automatique...")

    client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id=f"{args.device}-demo")
    if args.username:
        client.username_pw_set(args.username, args.password)
    client.on_connect, client.on_message, client.on_disconnect = on_connect, on_message, on_disconnect
    client.reconnect_delay_set(1, 30)
    print(f"Broker {args.host}:{args.port}, topics {base}/...  ({'JSON' if args.json else 'binaire float32'}, "
          f"{args.rate:g} mesures/s, {'données simulées' if args.fake else 'capteurs réels'})")
    try:
        client.connect(args.host, args.port, keepalive=30)
    except OSError as e:
        sys.exit(f"Broker injoignable ({e}). Vérifier --host / --port.")
    client.loop_start()
    if not connected.wait(10):
        client.loop_stop()
        sys.exit("Pas de connexion au broker après 10 s.")

    duck = FakeDuck(args.scenario, args.seed) if args.fake else None
    dt, n, start, last_print = 1.0 / args.rate, 0, time.monotonic(), 0.0
    try:
        while args.duree is None or n * dt < args.duree:
            state, sample = duck.step(dt) if duck else (None, read_real_sensors())
            if connected.is_set():
                ts = time.time()
                for stream, data in sample.items():
                    if args.json:
                        topic = f"{base}/sensors/{stream}"
                        payload = json.dumps({"data": data, "ts": ts}).encode()
                    else:                           # pas d'en-tête : le flux est dans le topic
                        topic = f"{base}/bin/{stream}"
                        payload = struct.pack(f"<{len(STREAMS[stream])}f", *(data[k] for k in STREAMS[stream]))
                    client.publish(topic, payload)
                    stats["sent"] += 1
                    stats["bytes"] += len(payload)
                if args.model and n % args.predict_every == 0:
                    row = {k: v for data in sample.values() for k, v in data.items()}
                    req = {"id": n, "model": args.model, "row": row}
                    if args.version:
                        req["version"] = args.version
                    with lock:
                        pending[n] = time.perf_counter()
                    client.publish(f"{base}/predict", json.dumps(req))
            now = time.monotonic()
            if args.verbose or now - last_print >= 1.0:
                last_print = now
                label = f" [{state}]" if state else ""
                for stream, data in sample.items():
                    print(f"-> {stream}{label} : {short(data)}")
                print(f"  ({stats['sent']} messages, {stats['bytes'] / 1024:.1f} Ko publiés)")
            n += 1
            time.sleep(max(0.0, start + n * dt - time.monotonic()))
        time.sleep(0.5)
    except KeyboardInterrupt:
        print("\nArrêt demandé.")
    finally:
        stopping.set()
        client.loop_stop()
        client.disconnect()
    elapsed = time.monotonic() - start
    print(f"Terminé : {stats['sent']} messages de mesures en {elapsed:.1f} s, {stats['predictions']} prédictions reçues, "
          f"{stats['errors']} erreurs.")


if __name__ == "__main__":
    main()
