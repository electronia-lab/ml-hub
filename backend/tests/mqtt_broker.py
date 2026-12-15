"""Petit broker MQTT 3.1.1 pour les tests (sans dépendance) : CONNECT, SUBSCRIBE, PUBLISH (QoS 0 et 1),
PINGREQ, DISCONNECT, message de dernière volonté. Les messages sont relayés en QoS 0. Ce n'est pas un broker
complet : juste assez pour vérifier le pont MQTT de ML Hub avec un vrai client paho-mqtt."""
import socket
import struct
import threading


def _read_exact(sock, n):
    buf = b""
    while len(buf) < n:
        chunk = sock.recv(n - len(buf))
        if not chunk:
            raise ConnectionError
        buf += chunk
    return buf


def _read_packet(sock):
    first = _read_exact(sock, 1)[0]
    mult, length = 1, 0
    while True:
        b = _read_exact(sock, 1)[0]
        length += (b & 0x7F) * mult
        if not b & 0x80:
            break
        mult *= 128
    return first >> 4, first & 0x0F, _read_exact(sock, length) if length else b""


def _packet(first: int, body: bytes) -> bytes:
    n, enc = len(body), bytearray()
    while True:
        b, n = n % 128, n // 128
        enc.append(b | (0x80 if n else 0))
        if not n:
            break
    return bytes([first]) + bytes(enc) + body


def _str(data, i):
    n = struct.unpack(">H", data[i:i + 2])[0]
    return data[i + 2:i + 2 + n], i + 2 + n


def _enc(s: bytes) -> bytes:
    return struct.pack(">H", len(s)) + s


def matches(filt: str, topic: str) -> bool:
    f, t = filt.split("/"), topic.split("/")
    for i, part in enumerate(f):
        if part == "#":
            return True
        if i >= len(t) or (part != "+" and part != t[i]):
            return False
    return len(f) == len(t)


class Broker:
    def __init__(self):
        self.server = socket.socket()
        self.server.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self.server.bind(("127.0.0.1", 0))
        self.server.listen()
        self.port = self.server.getsockname()[1]
        self.clients = {}         # socket → {"subs": [filtre], "will": (topic, message) ou None}
        self.lock = threading.Lock()
        self.retained = {}
        self.log = []             # (topic, payload) de tout ce qui est publié
        self.running = True
        threading.Thread(target=self._accept, daemon=True).start()

    def _accept(self):
        while self.running:
            try:
                sock, _ = self.server.accept()
            except OSError:
                return
            threading.Thread(target=self._serve, args=(sock,), daemon=True).start()

    def _send(self, sock, data):
        try:
            sock.sendall(data)
        except OSError:
            pass

    def publish(self, topic: str, payload: bytes, retain=False):
        with self.lock:
            self.log.append((topic, payload))
            if retain:
                self.retained[topic] = payload
            targets = [s for s, c in self.clients.items() if any(matches(f, topic) for f in c["subs"])]
        pkt = _packet(0x30, _enc(topic.encode()) + payload)
        for s in targets:
            self._send(s, pkt)

    def _serve(self, sock):
        clean = False
        try:
            ptype, _, body = _read_packet(sock)
            if ptype != 1:
                return
            _, i = _str(body, 0)
            flags = body[i + 1]
            i += 4
            _, i = _str(body, i)                       # identifiant du client
            will = None
            if flags & 0x04:
                wt, i = _str(body, i)
                wm, i = _str(body, i)
                will = (wt.decode(), wm, bool(flags & 0x20))
            with self.lock:
                self.clients[sock] = {"subs": [], "will": will}
            self._send(sock, b"\x20\x02\x00\x00")       # CONNACK accepté
            while True:
                ptype, pflags, body = _read_packet(sock)
                if ptype == 3:                         # PUBLISH
                    topic, i = _str(body, 0)
                    qos = (pflags >> 1) & 3
                    if qos:
                        pid = body[i:i + 2]
                        i += 2
                        self._send(sock, b"\x40\x02" + pid)
                    self.publish(topic.decode(), body[i:], retain=bool(pflags & 1))
                elif ptype == 8:                       # SUBSCRIBE
                    pid, i, granted, new = body[:2], 2, b"", []
                    while i < len(body):
                        f, i = _str(body, i)
                        i += 1
                        new.append(f.decode())
                        granted += b"\x00"
                    with self.lock:
                        self.clients[sock]["subs"].extend(new)
                        retained = [(t, p) for t, p in self.retained.items() if any(matches(f, t) for f in new)]
                    self._send(sock, _packet(0x90, pid + granted))
                    for t, p in retained:
                        self._send(sock, _packet(0x31, _enc(t.encode()) + p))
                elif ptype == 12:                      # PINGREQ
                    self._send(sock, b"\xd0\x00")
                elif ptype == 14:                      # DISCONNECT
                    clean = True
                    return
        except (ConnectionError, OSError, IndexError, struct.error):
            pass
        finally:
            with self.lock:
                c = self.clients.pop(sock, None)
            if c and c["will"] and not clean:
                self.publish(c["will"][0], c["will"][1], c["will"][2])
            try:
                sock.close()
            except OSError:
                pass

    def close(self):
        self.running = False
        try:
            self.server.close()
        except OSError:
            pass
        with self.lock:
            socks = list(self.clients)
        for s in socks:
            try:
                s.close()
            except OSError:
                pass
