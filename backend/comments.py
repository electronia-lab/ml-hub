"""Commentaires d'équipe sur les versions d'un modèle (table `model_comments`).

Chacun peut annoter une version (« bon sur les grandes entreprises, à surveiller sur les PME ») ; seuls
l'auteur et les administrateurs peuvent supprimer un commentaire (sans authentification : tout le monde).
Les commentaires suivent le renommage du modèle et disparaissent avec la version.
"""
from datetime import datetime
from typing import Optional

import sqlalchemy as sa

import db
import storage

MAX_LEN = 2000
t = db.model_comments


def _db():
    return db.engine(storage.MODELS.parent)


def list_for(name: str, version: Optional[int] = None) -> list[dict]:
    q = sa.select(t).where(t.c.model_name == storage.slug(name)).order_by(t.c.id)
    if version is not None:
        q = q.where(t.c.version == version)
    with _db().connect() as c:
        return [dict(r._mapping) for r in c.execute(q)]


def add(name: str, version: int, text: str, user: Optional[str]) -> dict:
    card = storage.load_card(name, version)   # FileNotFoundError (404) si la version n'existe pas
    text = (text or "").strip()
    if not text:
        raise ValueError("Le commentaire est vide.")
    if len(text) > MAX_LEN:
        raise ValueError(f"Commentaire trop long ({len(text)} caractères, {MAX_LEN} au plus).")
    row = {"model_name": card["name"], "version": version, "username": user, "text": text,
           "created_at": datetime.now().isoformat(timespec="seconds")}
    with _db().begin() as c:
        row["id"] = c.execute(t.insert().values(**row)).inserted_primary_key[0]
    return row


def delete(comment_id: int, user: Optional[dict]):
    """`user` : compte connecté (None sans authentification). LookupError si inconnu, PermissionError sinon."""
    with _db().begin() as c:
        r = c.execute(sa.select(t).where(t.c.id == comment_id)).first()
        if r is None:
            raise LookupError(comment_id)
        if user is not None and user["role"] != "admin" and r.username != user["username"]:
            raise PermissionError("Seuls l'auteur du commentaire et les administrateurs peuvent le supprimer.")
        c.execute(t.delete().where(t.c.id == comment_id))


def counts() -> dict:
    """Nombre de commentaires par modèle (tableau de bord)."""
    with _db().connect() as c:
        return {r[0]: r[1] for r in c.execute(sa.select(t.c.model_name, sa.func.count()).group_by(t.c.model_name))}


def rename_model(old: str, new: str):
    with _db().begin() as c:
        c.execute(t.update().where(t.c.model_name == storage.slug(old)).values(model_name=storage.slug(new)))


def delete_for_model(name: str, version: Optional[int] = None):
    q = t.delete().where(t.c.model_name == storage.slug(name))
    if version is not None:
        q = q.where(t.c.version == version)
    with _db().begin() as c:
        c.execute(q)
