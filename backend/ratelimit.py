"""Limitation du débit des clés d'API (MLHUB_RATE_LIMIT requêtes par minute et par clé ; 0 : sans limite).

Fenêtre glissante de 60 s, en mémoire, par clé (et par processus du backend : avec plusieurs instances, la
limite s'applique à chacune). Seules les requêtes authentifiées par une clé d'API (en-tête X-API-Key) sont
comptées : l'interface web, qui utilise une connexion, n'est pas limitée. Au-delà : réponse 429 avec
`Retry-After` (secondes avant qu'une place se libère). Seul le premier refus de chaque minute est noté dans le
journal d'activité, pour qu'un programme qui insiste ne le remplisse pas.

Échecs d'authentification (`MLHUB_LOGIN_RATE_LIMIT`, 10 par minute par défaut, 0 : sans limite) : au-delà de N
mots de passe faux par minute pour une même adresse, ou de N clés d'API inconnues par minute pour une même
adresse, la connexion est refusée (429) jusqu'à ce qu'une place se libère. Pour un même nom d'utilisateur, toutes
adresses confondues, la limite est plus haute (`MLHUB_LOGIN_USER_RATE_LIMIT`, 5 × N par défaut) : elle freine une
recherche répartie sur beaucoup d'adresses sans permettre à une seule adresse de bloquer le compte de quelqu'un
d'autre (il lui faudrait 5 fois plus d'essais qu'elle n'en a droit). Freine la recherche de mots de passe par
essais successifs, et le coût (scrypt) de chaque essai pour le serveur.
"""
import math
import os
import threading
import time
from collections import deque

WINDOW = 60.0
DEFAULT = 1000
LOGIN_DEFAULT = 10          # échecs de connexion (ou clés d'API inconnues) par minute, par adresse et par nom
_hits: dict = {}            # key_id → deque des instants des requêtes acceptées
_refused_logged: dict = {}  # key_id → instant du dernier refus noté dans le journal
_lock = threading.Lock()


def limit() -> int:
    try:
        return max(0, int(os.environ.get("MLHUB_RATE_LIMIT", DEFAULT)))
    except ValueError:
        return DEFAULT


def login_limit() -> int:
    """MLHUB_LOGIN_RATE_LIMIT : échecs d'authentification tolérés par minute (0 : sans limite)."""
    try:
        return max(0, int(os.environ.get("MLHUB_LOGIN_RATE_LIMIT", LOGIN_DEFAULT)))
    except ValueError:
        return LOGIN_DEFAULT


def login_user_limit() -> int:
    """MLHUB_LOGIN_USER_RATE_LIMIT : échecs tolérés par minute pour un même nom, toutes adresses confondues
    (5 fois MLHUB_LOGIN_RATE_LIMIT par défaut ; 0 : sans limite par nom)."""
    try:
        return max(0, int(os.environ.get("MLHUB_LOGIN_USER_RATE_LIMIT", 5 * login_limit())))
    except ValueError:
        return 5 * login_limit()


def blocked(key, now: float | None = None, n: int | None = None):
    """Sans rien compter : secondes d'attente si `key` a déjà atteint sa limite dans la minute, sinon None."""
    n = login_limit() if n is None else n
    if not n:
        return None
    now = time.monotonic() if now is None else now
    with _lock:
        q = _hits.get(key)
        if not q:
            return None
        while q and q[0] <= now - WINDOW:
            q.popleft()
        if len(q) < n:
            return None
        return max(1, math.ceil(q[0] + WINDOW - now))


def failure(key, now: float | None = None):
    """Compte un échec d'authentification (mot de passe faux, clé inconnue) pour `key`."""
    if not (login_limit() or login_user_limit()):
        return
    now = time.monotonic() if now is None else now
    with _lock:
        q = _hits.setdefault(key, deque())
        while q and q[0] <= now - WINDOW:
            q.popleft()
        q.append(now)
        if len(_hits) > 10_000:   # adresses ou noms inactifs : on oublie ceux dont la fenêtre est vide
            for k in [k for k, v in _hits.items() if not v or v[-1] <= now - WINDOW]:
                _hits.pop(k, None)


def hit(key_id: int, now: float | None = None):
    """Compte une requête de la clé. Renvoie None si elle passe, sinon (attente en secondes, à noter ?)."""
    n = limit()
    if not n:
        return None
    now = time.monotonic() if now is None else now
    with _lock:
        q = _hits.setdefault(key_id, deque())
        while q and q[0] <= now - WINDOW:
            q.popleft()
        if len(q) < n:
            q.append(now)
            return None
        wait = max(1, math.ceil(q[0] + WINDOW - now))
        log_it = now - _refused_logged.get(key_id, -WINDOW) >= WINDOW
        if log_it:
            _refused_logged[key_id] = now
        return wait, log_it


def usage(key_id: int) -> int:
    """Requêtes de la clé dans la dernière minute."""
    now = time.monotonic()
    with _lock:
        return sum(1 for t in _hits.get(key_id, ()) if t > now - WINDOW)


def reset():
    with _lock:
        _hits.clear()
        _refused_logged.clear()
