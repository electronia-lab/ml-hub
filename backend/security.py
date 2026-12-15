"""Réglages de sécurité pour un serveur exposé sur Internet (VPS) : `MLHUB_PUBLIC`.

Hors de ce mode (défaut), rien ne change : l'application reste pensée pour ce PC ou le réseau local.
Avec `MLHUB_PUBLIC=1` (voir docker-compose.vps.yml et docs/deploiement-vps.md) :

- le démarrage est refusé sans `MLHUB_AUTH=1` ni `MLHUB_JWT_SECRET` d'au moins 32 caractères ;
- l'import de modèles (fichiers pickle, qui exécutent du code au chargement) est fermé (`MLHUB_ALLOW_IMPORT`) ;
- la documentation interactive (/api/v1/docs, /redoc, /openapi.json) n'est plus servie (`MLHUB_DOCS`) ;
- les webhooks ne peuvent plus viser une adresse privée, locale ou de métadonnées (`MLHUB_WEBHOOK_ALLOW_PRIVATE`) ;
- aucune origine CORS n'est autorisée (`MLHUB_CORS_ORIGINS`).

Chaque réglage peut aussi être forcé à la main (1 ou 0), dans un mode comme dans l'autre. Les valeurs sont lues
à chaque appel : les tests (et un redémarrage) peuvent les changer.
"""
import ipaddress
import os
import socket
from urllib.parse import urlparse

import auth

_TRUE = ("1", "true", "yes", "on")
_FALSE = ("0", "false", "no", "off")
MIN_JWT_SECRET = 32
DOCS_PATHS = ("/docs", "/redoc", "/openapi.json")    # sous /api/v1 (docs/oauth2-redirect compris)


def _flag(name: str, default: bool) -> bool:
    v = os.environ.get(name, "").strip().lower()
    if v in _TRUE:
        return True
    if v in _FALSE:
        return False
    return default


def public() -> bool:
    """MLHUB_PUBLIC : serveur exposé sur Internet (réglages par défaut plus stricts)."""
    return _flag("MLHUB_PUBLIC", False)


def imports_allowed() -> bool:
    """MLHUB_ALLOW_IMPORT : import de modèles .joblib/.pkl/zip (fermé par défaut en mode public)."""
    return _flag("MLHUB_ALLOW_IMPORT", not public())


def docs_enabled() -> bool:
    """MLHUB_DOCS : documentation interactive de l'API (masquée par défaut en mode public)."""
    return _flag("MLHUB_DOCS", not public())


def webhook_private_allowed() -> bool:
    """MLHUB_WEBHOOK_ALLOW_PRIVATE : webhooks vers une adresse privée ou locale (refusés en mode public)."""
    return _flag("MLHUB_WEBHOOK_ALLOW_PRIVATE", not public())


def cors_origins() -> list[str]:
    """MLHUB_CORS_ORIGINS : origines autorisées, séparées par des virgules (serveur Vite par défaut, aucune en
    mode public). Lu au démarrage."""
    raw = os.environ.get("MLHUB_CORS_ORIGINS")
    if raw is None:
        return [] if public() else ["http://localhost:5173"]
    return [o.strip() for o in raw.split(",") if o.strip()]


def startup_problems() -> list[str]:
    """Réglages manquants qui empêchent de démarrer en mode public (liste vide : tout va bien)."""
    if not public():
        return []
    problems = []
    if not auth.enabled():
        problems.append("MLHUB_AUTH=1 est obligatoire avec MLHUB_PUBLIC=1 (sinon l'API est ouverte à tous).")
    if len(os.environ.get("MLHUB_JWT_SECRET", "").strip()) < MIN_JWT_SECRET:
        problems.append(f"MLHUB_JWT_SECRET doit compter au moins {MIN_JWT_SECRET} caractères avec MLHUB_PUBLIC=1 "
                        "(par exemple : openssl rand -hex 32).")
    return problems


def check_startup():
    problems = startup_problems()
    if problems:
        raise RuntimeError("Démarrage refusé (MLHUB_PUBLIC=1) : " + " ".join(problems))


# ---------- webhooks : adresses internes ----------
def _forbidden_ip(ip) -> bool:
    if ip.version == 6 and ip.ipv4_mapped:
        ip = ip.ipv4_mapped
    return (ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_reserved or ip.is_multicast
            or ip.is_unspecified)


def check_webhook_url(url: str, resolve: bool = True):
    """ValueError si l'adresse vise le serveur lui-même, le réseau des conteneurs, le réseau local ou le service de
    métadonnées de l'hébergeur (169.254.169.254), sauf si MLHUB_WEBHOOK_ALLOW_PRIVATE l'autorise. Le nom est
    résolu : un nom public qui pointe vers une adresse interne est refusé aussi (vérifié à nouveau à chaque envoi)."""
    if webhook_private_allowed():
        return
    host = (urlparse(url).hostname or "").strip("[]")
    if not host:
        raise ValueError("L'adresse doit nommer un serveur.")
    try:
        addrs = [ipaddress.ip_address(host)]
    except ValueError:
        if host.lower() in ("localhost",) or host.lower().endswith((".localhost", ".local", ".internal")):
            raise ValueError("Adresse de webhook refusée : serveur local ou interne.")
        if not resolve:
            return
        try:
            infos = socket.getaddrinfo(host, None)
        except socket.gaierror:
            raise ValueError(f"Adresse de webhook introuvable : « {host} ».")
        addrs = [ipaddress.ip_address(i[4][0].split("%")[0]) for i in infos]
    if any(_forbidden_ip(a) for a in addrs):
        raise ValueError("Adresse de webhook refusée : elle vise une adresse privée, locale ou réservée "
                         "(MLHUB_WEBHOOK_ALLOW_PRIVATE=1 pour l'autoriser).")


class HiddenDocs:
    """Middleware ASGI : 404 sur la documentation interactive quand MLHUB_DOCS est éteint."""

    def __init__(self, inner, prefix: str):
        self.inner = inner
        self.paths = tuple(prefix + p for p in DOCS_PATHS)

    async def __call__(self, scope, receive, send):
        if scope["type"] == "http" and not docs_enabled() and scope.get("path", "").startswith(self.paths):
            await send({"type": "http.response.start", "status": 404,
                        "headers": [(b"content-type", b"application/json")]})
            await send({"type": "http.response.body", "body": b'{"detail":"Not Found"}'})
            return
        await self.inner(scope, receive, send)
