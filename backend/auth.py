"""Comptes, rôles, connexion (JWT) et clés d'API.

L'interrupteur `MLHUB_AUTH` (1, true, yes ou on) active le contrôle ; il est éteint par défaut : l'application
reste ouverte, comme avant, pour un usage sur ce PC. Une fois activé, chaque appel à l'API doit porter :
- soit un jeton de connexion (`Authorization: Bearer <jeton>`), obtenu par POST /auth/login avec nom et mot
  de passe : c'est ce qu'utilise l'interface ;
- soit la clé d'API d'un utilisateur actif (`X-API-Key: <clé>`) : pour les programmes.

Rôles : `admin` (tout, dont les comptes et l'import de modèles), `data_analyst` (datasets, entraînement,
comparaison, gestion des modèles, prédiction) et `lecteur` (consulter les modèles et prédire).

Une clé est tirée au hasard (`mlh_` + 43 caractères) et n'est affichée qu'une fois, à sa création ; la base
n'en garde que l'empreinte SHA-256 (la clé est trop longue pour être devinée, une empreinte simple suffit) et
le début, pour la reconnaître dans une liste.

Mots de passe : scrypt (bibliothèque standard), avec sel. Jetons : JWT signés HS256 (secret `MLHUB_JWT_SECRET`,
sinon tiré au hasard et gardé dans la base), valables `MLHUB_JWT_HOURS` heures (12 par défaut). Le rôle et
l'état du compte sont relus en base à chaque appel : une désactivation ou un changement de rôle s'applique
tout de suite ; un changement de mot de passe invalide les jetons déjà donnés.

Premier compte : créé au premier démarrage (« admin », ou le nom de MLHUB_ADMIN_USER ; mot de passe
MLHUB_ADMIN_PASSWORD ou aléatoire écrit dans le journal), ou `python manage.py create-user <nom> --role admin`
(affiche sa clé, demande un mot de passe).
"""
import base64
import hashlib
import hmac
import json
import logging
import os
import secrets
import threading
import time
from datetime import datetime
from typing import Optional

import sqlalchemy as sa
from fastapi import HTTPException, Request

import db
import ratelimit
import storage

log = logging.getLogger("mlhub.auth")

ROLES = ("admin", "data_analyst", "lecteur")
# Droits de chaque rôle : predict (consulter et prédire), train (données, entraînement, gestion des modèles),
# admin (comptes, import de modèles : un modèle importé peut exécuter du code sur le serveur).
PERMISSIONS = {"admin": {"predict", "train", "admin"}, "data_analyst": {"predict", "train"}, "lecteur": {"predict"}}
ROLE_LABELS = {"admin": "administrateur", "data_analyst": "data analyst", "lecteur": "lecteur"}
PERMISSION_LABELS = {"predict": "consulter les modèles et prédire",
                     "train": "gérer les données et entraîner des modèles", "admin": "administrer"}
MIN_PASSWORD = 8
KEY_PREFIX = "mlh_"
_TOUCH_EVERY = 60          # secondes : « dernière utilisation » d'une clé écrite au plus une fois par minute
_touched: dict[int, float] = {}
_touch_lock = threading.Lock()


def enabled() -> bool:
    """Lu à chaque appel : les tests (et un redémarrage) peuvent changer l'interrupteur."""
    return os.environ.get("MLHUB_AUTH", "").strip().lower() in ("1", "true", "yes", "on")


def _db():
    return db.engine(storage.MODELS.parent)


def _now() -> str:
    return datetime.now().isoformat(timespec="seconds")


def _hash_key(raw: str) -> str:
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def _public_user(row) -> dict:
    return {"id": row.id, "username": row.username, "role": row.role, "active": bool(row.active),
            "has_password": bool(row.password_hash), "created_at": row.created_at}


def _public_key(row) -> dict:
    return {"id": row.id, "user_id": row.user_id, "name": row.name, "prefix": row.prefix,
            "created_at": row.created_at, "last_used_at": row.last_used_at, "revoked": bool(row.revoked)}


# ---------- utilisateurs ----------
def _clean_username(username: str) -> str:
    username = (username or "").strip()
    if not username or len(username) > 100:
        raise ValueError("Nom d'utilisateur vide ou trop long (100 caractères au plus).")
    return username


def _check_role(role: str) -> str:
    if role not in ROLES:
        raise ValueError(f"Rôle inconnu « {role} » : {', '.join(ROLES)}.")
    return role


def create_user(username: str, role: str, password: Optional[str] = None) -> dict:
    """Crée un compte. Sans mot de passe, il ne peut se servir que de clés d'API."""
    username, role = _clean_username(username), _check_role(role)
    pw_hash = hash_password(password) if password else None
    with _db().begin() as c:
        if c.execute(sa.select(db.users.c.id).where(db.users.c.username == username)).first():
            raise ValueError(f"L'utilisateur « {username} » existe déjà.")
        uid = c.execute(db.users.insert().values(username=username, role=role, active=True, password_hash=pw_hash,
                                                 created_at=_now())).inserted_primary_key[0]
        return _public_user(c.execute(sa.select(db.users).where(db.users.c.id == uid)).one())


def _active_admins(c, exclude: Optional[int] = None) -> int:
    q = sa.select(sa.func.count()).select_from(db.users).where(db.users.c.role == "admin", db.users.c.active.is_(True))
    if exclude is not None:
        q = q.where(db.users.c.id != exclude)
    return c.execute(q).scalar_one()


def update_user(user_id: int, role: Optional[str] = None, active: Optional[bool] = None,
                password: Optional[str] = None) -> dict:
    """Change le rôle, l'état ou le mot de passe. Refuse de retirer le dernier administrateur actif."""
    if role is not None:
        _check_role(role)
    pw_hash = hash_password(password) if password else None
    with _db().begin() as c:
        row = c.execute(sa.select(db.users).where(db.users.c.id == user_id)).first()
        if row is None:
            raise FileNotFoundError("Utilisateur introuvable.")
        loses_admin = row.role == "admin" and row.active and (
            (role is not None and role != "admin") or active is False)
        if loses_admin and _active_admins(c, exclude=user_id) == 0:
            raise ValueError("Impossible : c'est le dernier administrateur actif. Nomme d'abord un autre administrateur.")
        values = {}
        if role is not None:
            values["role"] = role
        if active is not None:
            values["active"] = bool(active)
        if pw_hash:
            values["password_hash"] = pw_hash
        if values:
            c.execute(db.users.update().where(db.users.c.id == user_id).values(**values))
        return _public_user(c.execute(sa.select(db.users).where(db.users.c.id == user_id)).one())


def delete_user(user_id: int):
    """Supprime le compte et ses clés. Refuse de supprimer le dernier administrateur actif."""
    with _db().begin() as c:
        row = c.execute(sa.select(db.users).where(db.users.c.id == user_id)).first()
        if row is None:
            raise FileNotFoundError("Utilisateur introuvable.")
        if row.role == "admin" and row.active and _active_admins(c, exclude=user_id) == 0:
            raise ValueError("Impossible : c'est le dernier administrateur actif.")
        c.execute(db.api_keys.delete().where(db.api_keys.c.user_id == user_id))
        c.execute(db.users.delete().where(db.users.c.id == user_id))


def count_users() -> int:
    with _db().connect() as c:
        return c.execute(sa.select(sa.func.count()).select_from(db.users)).scalar_one()


def list_users() -> list[dict]:
    with _db().connect() as c:
        return [_public_user(r) for r in c.execute(sa.select(db.users).order_by(db.users.c.username))]


def get_user(user_id: int) -> dict:
    with _db().connect() as c:
        row = c.execute(sa.select(db.users).where(db.users.c.id == user_id)).first()
    if row is None:
        raise FileNotFoundError("Utilisateur introuvable.")
    return _public_user(row)


def find_user(username: str) -> Optional[dict]:
    with _db().connect() as c:
        row = c.execute(sa.select(db.users).where(db.users.c.username == username.strip())).first()
    return _public_user(row) if row else None


# ---------- clés d'API ----------
def create_key(user_id: int, name: str = "") -> dict:
    """Nouvelle clé pour l'utilisateur. Renvoie la clé en clair (`key`) : elle ne sera plus jamais lisible."""
    get_user(user_id)
    # sans nom : daté, pour la reconnaître dans la liste
    name = (name or "").strip()[:100] or f"clé du {datetime.now():%d/%m/%Y %H:%M}"
    raw = KEY_PREFIX + secrets.token_urlsafe(32)
    with _db().begin() as c:
        kid = c.execute(db.api_keys.insert().values(
            user_id=user_id, name=name, prefix=raw[:12], key_hash=_hash_key(raw),
            created_at=_now(), revoked=False)).inserted_primary_key[0]
        row = c.execute(sa.select(db.api_keys).where(db.api_keys.c.id == kid)).one()
    return {**_public_key(row), "key": raw}


def list_keys(user_id: Optional[int] = None) -> list[dict]:
    q = sa.select(db.api_keys).order_by(db.api_keys.c.id)
    if user_id is not None:
        q = q.where(db.api_keys.c.user_id == user_id)
    with _db().connect() as c:
        keys = [_public_key(r) for r in c.execute(q)]
    for k in keys:    # débit : requêtes de la dernière minute et limite (MLHUB_RATE_LIMIT, 0 : sans limite)
        k["last_minute"] = ratelimit.usage(k["id"])
        k["rate_limit"] = ratelimit.limit()
    return keys


def active_key_counts() -> dict[int, int]:
    """Nombre de clés non révoquées par utilisateur (une seule requête groupée)."""
    k = db.api_keys.c
    with _db().connect() as c:
        return {r[0]: r[1] for r in c.execute(sa.select(k.user_id, sa.func.count())
                                                  .where(k.revoked.is_(False)).group_by(k.user_id))}


def revoke_key(key_id: int, user_id: Optional[int] = None) -> dict:
    """Révoque une clé (définitivement). `user_id` : limite aux clés de cet utilisateur."""
    q = sa.select(db.api_keys).where(db.api_keys.c.id == key_id)
    if user_id is not None:
        q = q.where(db.api_keys.c.user_id == user_id)
    with _db().begin() as c:
        row = c.execute(q).first()
        if row is None:
            raise FileNotFoundError("Clé introuvable.")
        c.execute(db.api_keys.update().where(db.api_keys.c.id == key_id).values(revoked=True))
        return {**_public_key(row), "revoked": True}


def user_for_key(raw: str) -> Optional[dict]:
    """Utilisateur actif de la clé, ou None (clé inconnue, révoquée, ou compte désactivé)."""
    if not raw or not raw.startswith(KEY_PREFIX):
        return None
    digest = _hash_key(raw.strip())
    with _db().connect() as c:
        row = c.execute(
            sa.select(db.api_keys.c.id.label("key_id"), db.users)
            .join(db.users, db.users.c.id == db.api_keys.c.user_id)
            .where(db.api_keys.c.key_hash == digest, db.api_keys.c.revoked.is_(False))).first()
    if row is None or not row.active:
        return None
    _touch(row.key_id)
    return {**_public_user(row), "via": "api_key", "key_id": row.key_id}


def _touch(key_id: int):
    now = time.monotonic()
    with _touch_lock:
        if now - _touched.get(key_id, -_TOUCH_EVERY) < _TOUCH_EVERY:
            return
        _touched[key_id] = now
    with _db().begin() as c:
        c.execute(db.api_keys.update().where(db.api_keys.c.id == key_id).values(last_used_at=_now()))


# ---------- mots de passe ----------
_SCRYPT = {"n": 2 ** 14, "r": 8, "p": 1}


def hash_password(password: str) -> str:
    if not password or len(password) < MIN_PASSWORD:
        raise ValueError(f"Mot de passe trop court : {MIN_PASSWORD} caractères au moins.")
    if len(password) > 200:
        raise ValueError("Mot de passe trop long (200 caractères au plus).")
    salt = secrets.token_bytes(16)
    digest = hashlib.scrypt(password.encode("utf-8"), salt=salt, dklen=32, **_SCRYPT)
    return "scrypt${n}${r}${p}$".format(**_SCRYPT) + _b64(salt) + "$" + _b64(digest)


def check_password(password: str, stored: Optional[str]) -> bool:
    try:
        algo, n, r, p, salt, digest = (stored or "").split("$")
        if algo != "scrypt":
            return False
        got = hashlib.scrypt(password.encode("utf-8"), salt=_unb64(salt), dklen=32, n=int(n), r=int(r), p=int(p))
        return hmac.compare_digest(got, _unb64(digest))
    except (ValueError, TypeError):
        return False


def change_password(user_id: int, current: str, new: str) -> dict:
    with _db().connect() as c:
        row = c.execute(sa.select(db.users).where(db.users.c.id == user_id)).first()
    if row is None:
        raise FileNotFoundError("Utilisateur introuvable.")
    if row.password_hash and not check_password(current or "", row.password_hash):
        raise PermissionError("Mot de passe actuel incorrect.")
    return update_user(user_id, password=new)


# ---------- jetons de connexion (JWT HS256) ----------
def _b64(b: bytes) -> str:
    return base64.urlsafe_b64encode(b).rstrip(b"=").decode("ascii")


def _unb64(s: str) -> bytes:
    return base64.urlsafe_b64decode(s + "=" * (-len(s) % 4))


# empreinte factice, comparée quand le compte n'existe pas (voir login)
_DUMMY_HASH = "scrypt${n}${r}${p}$".format(**_SCRYPT) + _b64(bytes(16)) + "$" + _b64(bytes(32))


_secrets: dict[str, bytes] = {}    # secret lu en base, par adresse de base


def _secret() -> bytes:
    env = os.environ.get("MLHUB_JWT_SECRET", "").strip()
    if env:
        return env.encode("utf-8")
    eng = _db()
    if str(eng.url) in _secrets:
        return _secrets[str(eng.url)]
    _secrets[str(eng.url)] = _stored_secret(eng)
    return _secrets[str(eng.url)]


def _stored_secret(eng) -> bytes:
    with eng.begin() as c:
        row = c.execute(sa.select(db.app_settings.c.value).where(db.app_settings.c.key == "jwt_secret")).first()
        if row:
            return row.value.encode("utf-8")
        value = secrets.token_urlsafe(48)
        c.execute(db.app_settings.insert().values(key="jwt_secret", value=value))
    # deux serveurs qui démarrent ensemble : on relit celui qui a été gardé
    with eng.connect() as c:
        return c.execute(sa.select(db.app_settings.c.value)
                         .where(db.app_settings.c.key == "jwt_secret")).scalar_one().encode("utf-8")


def _token_hours() -> float:
    try:
        return max(0.05, float(os.environ.get("MLHUB_JWT_HOURS", "12")))
    except ValueError:
        return 12.0


def _pw_mark(pw_hash: Optional[str]) -> str:
    """Empreinte courte du mot de passe enregistré : un jeton donné avant un changement n'est plus valable."""
    return hashlib.sha256((pw_hash or "").encode("utf-8")).hexdigest()[:12]


def make_token(user_row) -> dict:
    now = int(time.time())
    exp = now + int(_token_hours() * 3600)
    header = _b64(json.dumps({"alg": "HS256", "typ": "JWT"}, separators=(",", ":")).encode())
    payload = _b64(json.dumps({"sub": str(user_row.id), "name": user_row.username, "role": user_row.role,
                               "iat": now, "exp": exp, "pw": _pw_mark(user_row.password_hash)},
                              separators=(",", ":")).encode())
    sig = _b64(hmac.new(_secret(), f"{header}.{payload}".encode("ascii"), hashlib.sha256).digest())
    return {"access_token": f"{header}.{payload}.{sig}", "token_type": "bearer",
            "expires_at": datetime.fromtimestamp(exp).isoformat(timespec="seconds")}


def login(username: str, password: str) -> dict:
    """Jeton de connexion, ou PermissionError (message identique que le nom ou le mot de passe soit faux)."""
    with _db().connect() as c:
        row = c.execute(sa.select(db.users).where(db.users.c.username == (username or "").strip())).first()
    # même calcul (scrypt) que le compte existe ou non : la durée ne révèle pas les noms d'utilisateur
    ok = check_password(password or "", row.password_hash if row is not None else _DUMMY_HASH)
    ok = ok and row is not None and bool(row.active)
    if not ok:
        raise PermissionError("Nom d'utilisateur ou mot de passe incorrect (ou compte désactivé).")
    return {**make_token(row), "user": _public_user(row)}


def user_for_token(token: str) -> Optional[dict]:
    """Utilisateur actif du jeton, ou None (signature fausse, expiré, mot de passe changé, compte désactivé)."""
    try:
        header, payload, sig = token.split(".")
        if json.loads(_unb64(header)).get("alg") != "HS256":
            return None
        expected = hmac.new(_secret(), f"{header}.{payload}".encode("ascii"), hashlib.sha256).digest()
        if not hmac.compare_digest(expected, _unb64(sig)):
            return None
        claims = json.loads(_unb64(payload))
        if int(claims["exp"]) < time.time():
            return None
        uid = int(claims["sub"])
    except (ValueError, KeyError, TypeError):
        return None
    with _db().connect() as c:
        row = c.execute(sa.select(db.users).where(db.users.c.id == uid)).first()
    if row is None or not row.active or claims.get("pw") != _pw_mark(row.password_hash):
        return None
    return {**_public_user(row), "via": "token"}


def admin_username() -> str:
    """MLHUB_ADMIN_USER : nom du premier administrateur (« admin » par défaut ; un nom moins prévisible est
    conseillé sur un serveur exposé, voir docs/deploiement-vps.md)."""
    return os.environ.get("MLHUB_ADMIN_USER", "").strip()[:100] or "admin"


def bootstrap() -> Optional[str]:
    """Au démarrage, interrupteur activé et aucun compte : crée le premier administrateur (MLHUB_ADMIN_USER).
    Mot de passe : MLHUB_ADMIN_PASSWORD s'il est défini, sinon tiré au hasard et écrit une seule fois dans le
    journal du serveur (à changer ensuite dans « Mon compte »). Renvoie le mot de passe tiré, ou None."""
    if not enabled() or count_users():
        return None
    password = os.environ.get("MLHUB_ADMIN_PASSWORD", "")
    name = admin_username()
    if password:
        try:
            create_user(name, "admin", password)
            log.warning("MLHUB_AUTH : compte « %s » créé avec le mot de passe de MLHUB_ADMIN_PASSWORD (à retirer du "
                        "fichier .env maintenant).", name)
        except ValueError as e:
            log.error("MLHUB_ADMIN_PASSWORD refusé : %s", e)
        return None
    password = secrets.token_urlsafe(15)          # 20 caractères aléatoires
    create_user(name, "admin", password)
    log.warning("MLHUB_AUTH : premier compte créé. Nom : %s ; mot de passe (affiché cette seule fois) : %s "
                "— change-le dans « Mon compte » après la première connexion.", name, password)
    return password


# ---------- contrôle des requêtes ----------
def client_ip(request: Request) -> str:
    """Adresse du client. Derrière nginx : celle que nginx a mise dans X-Forwarded-For (il remplace l'en-tête reçu,
    voir frontend/nginx/default.conf.template), lue par uvicorn (--proxy-headers) seulement si la requête vient
    d'une adresse de FORWARDED_ALLOW_IPS (backend/Dockerfile) : un client ne peut pas choisir son adresse."""
    return request.client.host if request.client else "?"


def login_wait(request: Request, username: str):
    """Secondes d'attente si cette adresse ou ce nom a trop d'échecs de connexion récents, sinon None."""
    waits = [ratelimit.blocked(("login-ip", client_ip(request))),
             ratelimit.blocked(("login-user", username.strip().lower()), n=ratelimit.login_user_limit())]
    waits = [w for w in waits if w]
    return max(waits) if waits else None


def login_failed(request: Request, username: str):
    ratelimit.failure(("login-ip", client_ip(request)))
    ratelimit.failure(("login-user", username.strip().lower()))


def authenticated(request: Request) -> Optional[dict]:
    """Dépendance FastAPI : utilisateur de la requête. Interrupteur éteint : None (accès libre, comme avant)."""
    if not enabled():
        return None
    if getattr(request.state, "user", None):
        return request.state.user
    bearer = request.headers.get("authorization", "")
    raw = request.headers.get("x-api-key", "").strip()
    if request.scope.get("type") == "websocket" and not bearer and not raw:
        # Connexion WebSocket : un navigateur ne peut pas y ajouter d'en-tête, d'où ?token=… ou ?api_key=…
        token = request.query_params.get("token", "").strip()
        bearer = f"Bearer {token}" if token else ""
        raw = request.query_params.get("api_key", "").strip()
    if bearer.lower().startswith("bearer "):
        user = user_for_token(bearer[7:].strip())
        problem = "Session expirée ou invalide : reconnecte-toi."
    elif raw:
        bad = ("badkey", client_ip(request))   # clés inconnues essayées depuis cette adresse
        wait = ratelimit.blocked(bad)
        if wait:
            request.state.audit_skip = True
            raise HTTPException(429, f"Trop de clés d'API invalides depuis cette adresse : réessaie dans {wait} s.",
                                headers={"Retry-After": str(wait)})
        user = user_for_key(raw)
        if user is None:
            ratelimit.failure(bad)
        problem = "Clé d'API invalide ou révoquée, ou compte désactivé."
    else:
        raise HTTPException(401, "Authentification requise : connecte-toi, ou envoie une clé d'API dans "
                                 "l'en-tête X-API-Key.", headers={"WWW-Authenticate": "Bearer"})
    if user is None:
        raise HTTPException(401, problem, headers={"WWW-Authenticate": "Bearer"})
    request.state.user = user
    if user.get("via") == "api_key":
        over = ratelimit.hit(user["key_id"])
        if over:
            wait, log_it = over
            if not log_it:
                request.state.audit_skip = True    # un seul refus noté par minute et par clé
            raise HTTPException(429, f"Trop de requêtes avec cette clé d'API ({ratelimit.limit()} par minute au "
                                     f"plus) : réessaie dans {wait} s.",
                                headers={"Retry-After": str(wait), "X-RateLimit-Limit": str(ratelimit.limit())})
    return user


def websocket_user(ws, permission: str) -> Optional[dict]:
    """Connexion WebSocket : même contrôle qu'une requête (en-têtes Authorization ou X-API-Key, sinon ?token= ou
    ?api_key= dans l'adresse), débit de la clé compté une fois à la connexion. HTTPException si refusée."""
    return need(permission)(ws)


def need(permission: str):
    """Dépendance FastAPI : exige un droit (predict, train ou admin). Sans MLHUB_AUTH : tout est permis."""
    if permission not in PERMISSION_LABELS:
        raise ValueError(permission)

    def check(request: Request):
        user = authenticated(request)
        if user is not None and permission not in PERMISSIONS.get(user["role"], ()):
            raise HTTPException(403, f"Ton rôle ({ROLE_LABELS.get(user['role'], user['role'])}) ne permet pas de "
                                     f"{PERMISSION_LABELS[permission]}.")
        return user
    check.permission = permission    # lu par les tests : chaque route déclare son droit
    return check
