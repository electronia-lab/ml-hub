"""Gestion des comptes en ligne de commande (pour créer le premier administrateur, ou dépanner).

    python manage.py create-user <nom> [--role admin|data_analyst|lecteur]   crée le compte et affiche sa clé
                                        (dans un terminal, propose aussi de choisir un mot de passe)
    python manage.py set-password <nom>                                      demande un nouveau mot de passe
    python manage.py create-key <nom> [--name "script de paie"]              nouvelle clé pour ce compte
    python manage.py list                                                    comptes et clés (sans les clés)

Utilise la même base que le serveur : DATABASE_URL (PostgreSQL), sinon SQLite dans le dossier de stockage
(MLHUB_STORAGE). En conteneur : podman compose exec backend python manage.py create-user admin
"""
import argparse
import getpass
import sys

import auth


def ask_password(optional: bool) -> str:
    """Mot de passe saisi deux fois, sans écho. Hors terminal : aucun (clés d'API seulement)."""
    if not sys.stdin.isatty():
        if optional:
            return ""
        raise ValueError("Lance cette commande dans un terminal pour saisir le mot de passe.")
    hint = " (vide : clés d'API seulement)" if optional else ""
    pw = getpass.getpass(f"Mot de passe{hint} : ")
    if not pw and optional:
        return ""
    if getpass.getpass("Confirme le mot de passe : ") != pw:
        raise ValueError("Les deux saisies diffèrent.")
    auth.hash_password(pw)      # vérifie la longueur avant de créer quoi que ce soit
    return pw


def main(argv=None) -> int:
    p = argparse.ArgumentParser(prog="manage.py", description="Comptes et clés d'API de ML Hub.")
    sub = p.add_subparsers(dest="cmd", required=True)
    cu = sub.add_parser("create-user", help="crée un compte et affiche sa première clé d'API")
    cu.add_argument("username")
    cu.add_argument("--role", default="admin", choices=auth.ROLES)
    ck = sub.add_parser("create-key", help="nouvelle clé d'API pour un compte existant")
    ck.add_argument("username")
    ck.add_argument("--name", default="")
    sp = sub.add_parser("set-password", help="change le mot de passe d'un compte")
    sp.add_argument("username")
    sub.add_parser("list", help="liste les comptes et leurs clés")
    a = p.parse_args(argv)
    try:
        if a.cmd == "create-user":
            user = auth.create_user(a.username, a.role, ask_password(optional=True) or None)
            key = auth.create_key(user["id"], "première clé")
            print(f"Compte « {user['username']} » créé (rôle {user['role']}).")
            print(f"Clé d'API (affichée une seule fois, à garder) : {key['key']}")
        elif a.cmd == "create-key":
            user = auth.find_user(a.username)
            if user is None:
                raise ValueError(f"Utilisateur « {a.username} » introuvable.")
            key = auth.create_key(user["id"], a.name)
            print(f"Clé d'API pour « {user['username']} » (affichée une seule fois) : {key['key']}")
        elif a.cmd == "set-password":
            user = auth.find_user(a.username)
            if user is None:
                raise ValueError(f"Utilisateur « {a.username} » introuvable.")
            auth.update_user(user["id"], password=ask_password(optional=False))
            print(f"Mot de passe de « {user['username']} » changé.")
        else:
            keys = auth.list_keys()
            for u in auth.list_users():
                state = "" if u["active"] else " (désactivé)"
                pw = "mot de passe" if u["has_password"] else "sans mot de passe"
                print(f"{u['username']} — {u['role']}{state}, {pw}")
                for k in keys:
                    if k["user_id"] == u["id"]:
                        print(f"    {k['prefix']}…  {k['name']}  créée {k['created_at']}"
                              + ("  RÉVOQUÉE" if k["revoked"] else ""))
    except (ValueError, FileNotFoundError) as e:
        print(f"Erreur : {e}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
