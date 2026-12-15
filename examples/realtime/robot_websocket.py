"""Robot ↔ ML Hub par WebSocket : envoie les mesures en continu, demande des prédictions, affiche les réponses.

Dépendance : ``pip install websockets`` (fake_duck.py doit être dans le même dossier).

    python robot_websocket.py --host 192.168.1.20 --fake
    python robot_websocket.py --host 192.168.1.20 --fake --model equilibre --rate 50
    python robot_websocket.py --fake --json --rate 2          # JSON lisible, lent, pour voir le protocole

Protocole : docs/realtime.md (section « Protocole WebSocket »). Le serveur doit tourner avec MLHUB_ROBOTICS=1.
Avec MLHUB_AUTH=1, passer une clé d'API (--api-key ou variable MLHUB_API_KEY).
"""
import argparse
import asyncio
import json
import os
import struct
import sys
import time

import websockets

from fake_duck import STREAMS, FakeDuck, read_real_sensors, short


def binary_frame(stream: str, fields, data) -> bytes:
    """Trame binaire : longueur du nom du flux (1 octet), nom ASCII, valeurs float32 petit-boutistes."""
    name = stream.encode("ascii")
    return bytes([len(name)]) + name + struct.pack(f"<{len(fields)}f", *(data[k] for k in fields))


async def receive(ws, stats, pending):
    async for message in ws:
        if isinstance(message, bytes):
            print(f"<- trame binaire inattendue ({len(message)} octets)")
            continue
        msg = json.loads(message)
        kind = msg.get("type")
        if kind == "prediction":
            stats["predictions"] += 1
            sent = pending.pop(msg.get("id"), None)
            rtt = f", aller-retour {(time.perf_counter() - sent) * 1000:.1f} ms" if sent else ""
            proba = msg.get("probabilities")
            proba = " " + " ".join(f"{k}:{v:.2f}" for k, v in proba.items()) if isinstance(proba, dict) else ""
            warn = f"  ! {'; '.join(map(str, msg['warnings']))}" if msg.get("warnings") else ""
            print(f"<- prédiction #{msg.get('id')} {msg.get('model')} v{msg.get('version')} : "
                  f"{msg.get('prediction')}{proba} (calcul {msg.get('latency_ms')} ms{rtt}){warn}")
        elif kind == "command":
            print(f"<- COMMANDE {msg.get('name')} {json.dumps(msg.get('data'), ensure_ascii=False)}")
        elif kind == "error":
            stats["errors"] += 1
            pending.pop(msg.get("id"), None)
            print(f"<- erreur (id {msg.get('id')}) : {msg.get('detail')}")
        elif kind == "ack" and "fields" in msg:
            print(f"<- schéma accepté pour « {msg['stream']} » : {len(msg['fields'])} valeurs")
        elif kind == "pong":
            print(f"<- pong {msg.get('time')}")
        elif kind != "ack":
            print(f"<- {message}")


async def run(args):
    url = f"ws://{args.host}:{args.port}/api/v1/realtime/ws?device={args.device}"
    headers = {"X-API-Key": args.api_key} if args.api_key else None
    print(f"Connexion à {url} ({'JSON' if args.json else 'binaire float32'}, {args.rate:g} mesures/s, "
          f"{'données simulées' if args.fake else 'capteurs réels'})")
    duck = FakeDuck(args.scenario, args.seed) if args.fake else None
    stats = {"sent": 0, "bytes": 0, "predictions": 0, "errors": 0}
    pending = {}
    async with websockets.connect(url, additional_headers=headers) as ws:
        hello = json.loads(await ws.recv())
        print(f"<- hello : robot « {hello.get('device')} », serveur {hello.get('server')}, "
              f"{hello.get('max_message_bytes')} octets max par message")
        if not args.json:
            for stream, fields in STREAMS.items():
                await ws.send(json.dumps({"type": "schema", "stream": stream, "fields": fields}))
                print(f"-> schéma « {stream} » : {', '.join(fields)}")
        receiver = asyncio.create_task(receive(ws, stats, pending))

        dt, n, start = 1.0 / args.rate, 0, time.monotonic()
        last_print = 0.0
        try:
            while args.duree is None or n * dt < args.duree:
                state, sample = duck.step(dt) if duck else (None, read_real_sensors())
                ts = time.time()
                for stream, data in sample.items():
                    if args.json:
                        payload = json.dumps({"type": "sample", "stream": stream, "data": data, "ts": ts})
                    else:
                        payload = binary_frame(stream, STREAMS[stream], data)
                    await ws.send(payload)
                    stats["sent"] += 1
                    stats["bytes"] += len(payload)
                now = time.monotonic()
                if args.verbose or now - last_print >= 1.0:   # une ligne par seconde (tout avec --verbose)
                    last_print = now
                    label = f" [{state}]" if state else ""
                    for stream, data in sample.items():
                        print(f"-> {stream}{label} : {short(data)}")
                    print(f"  ({stats['sent']} messages, {stats['bytes'] / 1024:.1f} Ko envoyés)")
                if args.model and n % args.predict_every == 0:
                    row = {k: v for data in sample.values() for k, v in data.items()}
                    req = {"type": "predict", "id": n, "model": args.model, "row": row}
                    if args.version:
                        req["version"] = args.version
                    pending[n] = time.perf_counter()
                    await ws.send(json.dumps(req))
                n += 1
                await asyncio.sleep(max(0.0, start + n * dt - time.monotonic()))   # cadence régulière
            await asyncio.sleep(0.5)          # laisse arriver les dernières réponses
        finally:
            receiver.cancel()
    elapsed = time.monotonic() - start
    print(f"Terminé : {stats['sent']} messages de mesures en {elapsed:.1f} s ({stats['sent'] / elapsed:.1f}/s), "
          f"{stats['predictions']} prédictions reçues, {stats['errors']} erreurs.")


def main():
    if hasattr(sys.stdout, "reconfigure"):     # console Windows : pas d'erreur sur les accents
        sys.stdout.reconfigure(errors="replace")
    ap = argparse.ArgumentParser(description="Robot de démonstration pour le temps réel de ML Hub (WebSocket).")
    ap.add_argument("--host", default="127.0.0.1", help="adresse du serveur ML Hub (défaut 127.0.0.1)")
    ap.add_argument("--port", type=int, default=8000, help="port (8000 en direct, 8080 par nginx / NAS)")
    ap.add_argument("--device", default="duck", help="nom du robot (défaut duck)")
    ap.add_argument("--fake", action="store_true", help="données simulées d'un Open Duck Mini")
    ap.add_argument("--scenario", choices=["marche", "mixte"], default="mixte",
                    help="marche continue, ou alternance marche / arrêt / chute (défaut mixte)")
    ap.add_argument("--rate", type=float, default=50, help="mesures par seconde et par flux (défaut 50)")
    ap.add_argument("--duree", type=float, default=None, help="arrêt après N secondes (défaut : Ctrl+C)")
    ap.add_argument("--json", action="store_true", help="mesures en JSON au lieu de trames binaires float32")
    ap.add_argument("--model", help="modèle à interroger (colonnes : champs de imu et joints)")
    ap.add_argument("--version", type=int, help="version du modèle (défaut : promue, sinon la plus récente)")
    ap.add_argument("--predict-every", type=int, default=25, help="une prédiction toutes les N mesures (défaut 25)")
    ap.add_argument("--api-key", default=os.environ.get("MLHUB_API_KEY"), help="clé d'API si MLHUB_AUTH=1")
    ap.add_argument("--seed", type=int, default=None, help="graine du simulateur")
    ap.add_argument("--verbose", action="store_true", help="afficher chaque mesure envoyée")
    args = ap.parse_args()
    if args.rate <= 0 or args.predict_every < 1:
        ap.error("--rate doit être positif et --predict-every au moins 1")
    try:
        asyncio.run(run(args))
    except KeyboardInterrupt:
        print("\nArrêt demandé.")
    except websockets.exceptions.InvalidStatus as e:
        code = e.response.status_code
        hint = {404: " : partie robotique éteinte (MLHUB_ROBOTICS=1) ou mauvaise adresse",
                401: " : clé d'API manquante ou invalide", 403: " : droits insuffisants"}.get(code, "")
        sys.exit(f"Connexion refusée par le serveur (HTTP {code}){hint}.")
    except websockets.exceptions.ConnectionClosed as e:
        reason = e.rcvd.reason if e.rcvd else ""
        sys.exit(f"Connexion fermée par le serveur (code {e.rcvd.code if e.rcvd else '?'}) {reason}".strip())
    except OSError as e:
        sys.exit(f"Serveur injoignable ({e}). Vérifier --host / --port, et uvicorn --host 0.0.0.0.")


if __name__ == "__main__":
    main()
