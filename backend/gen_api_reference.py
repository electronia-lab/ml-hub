"""Génère docs/api-reference.md à partir du code (description OpenAPI de FastAPI) et de docs/api.md.

    python gen_api_reference.py            écrit docs/api-reference.md
    python gen_api_reference.py --check    code de sortie 1 si le fichier n'est pas à jour

Pour chaque route : droit exigé (lu sur la dépendance auth.need de la route), paramètres de chemin et de
requête, corps (JSON ou multipart, avec types, valeurs par défaut et bornes des modèles Pydantic), code de
succès, erreurs possibles et description reprise de la section « ### MÉTHODE /chemin » de docs/api.md.
Relancer après tout changement de route ou de docs/api.md (tests/test_docs.py vérifie que le fichier suit).
N'utilise jamais le vrai dossier de stockage : un dossier temporaire et SQLite sont imposés avant l'import.
"""
import atexit
import os
import re
import shutil
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
API_MD = ROOT / "docs" / "api.md"
OUT = ROOT / "docs" / "api-reference.md"

ROLE_OF = {"predict": "`lecteur`, `data_analyst`, `admin`", "train": "`data_analyst`, `admin`", "admin": "`admin`"}
SECTION_ORDER = ["Authentification et comptes", "Journal d'activité", "Algorithmes", "Datasets", "Entraînement",
                 "Jobs", "Comparaison", "Modèles", "Ensembles", "Tests A/B", "Commentaires", "Planifications",
                 "Prédiction", "Alertes de dérive", "Temps réel", "Webhooks"]
ERROR_TEXT = {400: "demande invalide (message en français dans `detail`)", 401: "non authentifié (avec `MLHUB_AUTH`)",
              403: "rôle insuffisant (avec `MLHUB_AUTH`)", 404: "ressource introuvable",
              409: "conflit avec l'état du job", 422: "format de requête invalide (validation FastAPI)",
              429: "trop de requêtes avec cette clé d'API (`Retry-After`)"}


def section_of(path: str) -> str:
    p = path.removeprefix("/api/v1")
    rules = [("/realtime", "Temps réel"), ("/auth", "Authentification et comptes"), ("/audit", "Journal d'activité"),
             ("/algorithms", "Algorithmes"), ("/datasets", "Datasets"), ("/train", "Entraînement"),
             ("/jobs", "Jobs"), ("/compare", "Comparaison"), ("/ensembles", "Ensembles"),
             ("/ab-tests", "Tests A/B"), ("/comments", "Commentaires"), ("/schedules", "Planifications"),
             ("/predict", "Prédiction"), ("/explain", "Prédiction"), ("/drift-alerts", "Alertes de dérive"),
             ("/webhooks", "Webhooks")]
    for prefix, name in rules:
        if p.startswith(prefix):
            return name
    for marker, name in (("/ab-tests", "Tests A/B"), ("/comments", "Commentaires"),
                         ("/schedules", "Planifications"), ("/drift-alerts", "Alertes de dérive")):
        if marker in p:
            return name
    return "Modèles"


def api_md_sections() -> dict:
    """{"GET /api/v1/models": "texte de la section"} depuis docs/api.md."""
    out, key, buf = {}, None, []
    for line in API_MD.read_text(encoding="utf-8").splitlines():
        if line.startswith("#"):
            if key:
                out[key] = "\n".join(buf).strip()
            m = re.match(r"### (GET|POST|PUT|PATCH|DELETE) (\S+)\s*$", line)
            key, buf = (f"{m.group(1)} {m.group(2)}" if m else None), []
        elif key:
            buf.append(line)
    if key:
        out[key] = "\n".join(buf).strip()
    return out


def resolve(schema: dict, comps: dict) -> dict:
    while "$ref" in schema:
        schema = comps[schema["$ref"].split("/")[-1]]
    return schema


def type_of(schema: dict, comps: dict, nested: list) -> str:
    if "$ref" in schema:
        name = schema["$ref"].split("/")[-1]
        if name not in nested:
            nested.append(name)
        return f"objet `{name}`"
    if "anyOf" in schema:
        parts = [type_of(s, comps, nested) for s in schema["anyOf"] if s.get("type") != "null"]
        return " ou ".join(parts) or "null"
    t = schema.get("type")
    if t == "array":
        return f"liste de {type_of(schema.get('items', {}), comps, nested)}"
    if t == "object":
        extra = schema.get("additionalProperties")
        return f"objet ({type_of(extra, comps, nested)})" if isinstance(extra, dict) and extra else "objet"
    if t == "string" and schema.get("format") == "binary":
        return "fichier"
    names = {"string": "texte", "integer": "entier", "number": "nombre", "boolean": "booléen"}
    return names.get(t, "libre")


def constraints(schema: dict) -> str:
    s = dict(schema)
    for alt in schema.get("anyOf", []):
        s.update({k: v for k, v in alt.items() if k not in ("type",)})
    bits = []
    for key, sym in (("minimum", "≥"), ("exclusiveMinimum", ">"), ("maximum", "≤"), ("exclusiveMaximum", "<")):
        if key in s:
            bits.append(f"{sym} {s[key]}")
    if "minLength" in s:
        bits.append(f"{s['minLength']} caractère(s) au moins")
    if "maxLength" in s:
        bits.append(f"{s['maxLength']} caractères au plus")
    if "minItems" in s:
        bits.append(f"{s['minItems']} élément(s) au moins")
    if "maxItems" in s:
        bits.append(f"{s['maxItems']} éléments au plus")
    if "enum" in s:
        bits.append("parmi " + ", ".join(f"`{v}`" for v in s["enum"]))
    return " ; ".join(bits)


def fmt_default(schema: dict) -> str:
    if "default" not in schema:
        return ""
    v = schema["default"]
    if v is None:
        return "`null`"
    if isinstance(v, bool):
        return "`true`" if v else "`false`"
    if v == "":
        return '`""`'
    if isinstance(v, (list, dict)):
        return f"`{v}`".replace("'", '"')
    return f"`{v}`"


def fields_table(schema: dict, comps: dict, nested: list) -> list:
    props = schema.get("properties", {})
    if not props:
        return ["Objet libre (aucun champ imposé)."]
    req = set(schema.get("required", []))
    rows = ["| Champ | Type | Obligatoire | Défaut | Contraintes |", "|---|---|---|---|---|"]
    for name, p in props.items():
        rows.append(f"| `{name}` | {type_of(p, comps, nested)} | {'oui' if name in req else 'non'} | "
                    f"{fmt_default(p)} | {constraints(p)} |")
    return rows


def body_lines(op: dict, comps: dict) -> list:
    rb = op.get("requestBody")
    if not rb:
        return []
    ctype, media = next(iter(rb["content"].items()))
    schema = resolve(media.get("schema", {}), comps)
    nested: list = []
    kind = "JSON" if ctype == "application/json" else "multipart (`multipart/form-data`)"
    out = [f"**Corps** ({kind}{', obligatoire' if rb.get('required') else ''}) :", ""]
    out += fields_table(schema, comps, nested)
    done = set()
    while nested:
        name = nested.pop(0)
        if name in done:
            continue
        done.add(name)
        out += ["", f"Objet `{name}` :", ""]
        out += fields_table(resolve({"$ref": f"#/components/schemas/{name}"}, comps), comps, nested)
    return out


def param_lines(op: dict, comps: dict) -> list:
    params = op.get("parameters", [])
    if not params:
        return []
    where = {"path": "chemin", "query": "requête", "header": "en-tête"}
    rows = ["**Paramètres** :", "", "| Nom | Où | Type | Obligatoire | Défaut |", "|---|---|---|---|---|"]
    for p in params:
        s = p.get("schema", {})
        rows.append(f"| `{p['name']}` | {where.get(p['in'], p['in'])} | {type_of(s, comps, [])} | "
                    f"{'oui' if p.get('required') else 'non'} | {fmt_default(s)} |")
    return rows


def build() -> str:
    os.environ.pop("DATABASE_URL", None)
    tmp = tempfile.mkdtemp(prefix="mlhub-apiref-")
    atexit.register(shutil.rmtree, tmp, True)
    os.environ["MLHUB_STORAGE"] = tmp
    os.environ.pop("MLHUB_AUTH", None)
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    from fastapi.routing import APIRoute
    import main

    spec = main.app.openapi()
    comps = spec.get("components", {}).get("schemas", {})
    docs = api_md_sections()
    public_paths = {main.API_PREFIX + r.path for r in main.public.routes}

    entries = []   # routes des deux routeurs inclus sous API_PREFIX (chemins sans le préfixe)
    for route in [*main.public.routes, *main.router.routes]:
        if not isinstance(route, APIRoute) or not route.include_in_schema:
            continue
        perm = None
        for dep in route.dependant.dependencies:
            perm = getattr(dep.call, "permission", None) or perm
        for method in sorted(route.methods):
            entries.append((route, method, perm))

    by_section: dict = {}
    for route, method, perm in entries:
        by_section.setdefault(section_of(route.path), []).append((route, method, perm))

    lines = [
        "# Référence de l'API",
        "",
        "<!-- Fichier généré par backend/gen_api_reference.py : ne pas le modifier à la main. -->",
        "",
        "Référence complète des routes de l'API v1 de ML Hub, générée depuis le code (description OpenAPI de",
        "FastAPI, modèles Pydantic et droits déclarés sur chaque route) et depuis les explications de",
        "[api.md](api.md). Pour régénérer après un changement de route : `python gen_api_reference.py` depuis",
        "`backend/` ; `tests/test_docs.py` échoue si ce fichier n'est plus à jour.",
        "",
        "## Généralités",
        "",
        "- **Préfixe** : toutes les routes sont sous `/api/v1`. Les anciennes adresses sans préfixe et `/v1/...`",
        "  répondent `308` vers `/api/v1/...` (méthode et corps conservés).",
        "- **Documentation interactive** : `/api/v1/docs` (Swagger UI), `/api/v1/redoc`, description brute",
        "  `/api/v1/openapi.json`.",
        "- **Authentification** (seulement si `MLHUB_AUTH=1`) : en-tête `Authorization: Bearer <jeton>` (obtenu",
        "  par `POST /api/v1/auth/login`) ou `X-API-Key: <clé>`. Sans `MLHUB_AUTH`, tout est ouvert et la colonne",
        "  « Rôles » ne s'applique pas.",
        "- **Rôles** : `lecteur` (consulter et prédire), `data_analyst` (en plus : données, entraînement, gestion des",
        "  modèles), `admin` (tout, dont comptes, webhooks, journal et import de modèles).",
        "- **Erreurs** : corps `{\"detail\": \"message\"}` ; pour `422`, `detail` est une liste",
        "  `[{loc, msg, type}]`.",
        "",
        "| Code | Signification |",
        "|---|---|",
    ]
    lines += [f"| `{c}` | {t} |" for c, t in ERROR_TEXT.items()]
    lines += ["", "## Index", "", "| Méthode | Route | Rôles | Succès |", "|---|---|---|---|"]

    ordered = [s for s in SECTION_ORDER if s in by_section] + sorted(set(by_section) - set(SECTION_ORDER))
    for sec in ordered:
        for route, method, perm in by_section[sec]:
            path = main.API_PREFIX + route.path
            roles = "public" if path in public_paths else (ROLE_OF[perm] if perm else "tout compte connecté")
            anchor = re.sub(r"[^a-z0-9_ -]", "", f"{method} {path}".lower()).replace(" ", "-")
            lines.append(f"| `{method}` | [`{path}`](#{anchor}) | {roles} | `{route.status_code or 200}` |")

    for sec in ordered:
        lines += ["", f"## {sec}"]
        for route, method, perm in by_section[sec]:
            path = main.API_PREFIX + route.path
            op = spec["paths"][path][method.lower()]
            public = path in public_paths
            roles = ("public (aucune authentification)" if public else
                     ROLE_OF[perm] if perm else "tout compte connecté (agit sur son propre compte)")
            lines += ["", f"### {method} {path}", "", f"- **Rôles** : {roles}"]
            status = route.status_code or 200
            rclass = getattr(route.response_class, "value", route.response_class)   # DefaultPlaceholder : JSON
            ctype = "HTML" if getattr(rclass, "__name__", "") == "HTMLResponse" else (
                "sans corps" if status == 204 else "JSON")
            lines.append(f"- **Succès** : `{status}` ({ctype})")
            text = docs.get(f"{method} {path}", "")
            codes = {int(c) for c in re.findall(r"`(4\d\d)`", text)} | {int(c) for c in
                                                                       re.findall(r"\b(4\d\d)\b", text)}
            if op.get("parameters") or op.get("requestBody"):
                codes.add(422)
            if not public:
                codes |= {401, 429}
                if perm:
                    codes.add(403)
            codes = sorted(c for c in codes if c in ERROR_TEXT)
            lines.append("- **Erreurs** : " + (", ".join(f"`{c}`" for c in codes) or "aucune"))
            extra = param_lines(op, comps)
            if extra:
                lines += [""] + extra
            extra = body_lines(op, comps)
            if extra:
                lines += [""] + extra
            if text:
                lines += ["", "**Description** (reprise de api.md) :", "", text]
    lines.append("")
    return "\n".join(lines)


if __name__ == "__main__":
    content = build()
    if "--check" in sys.argv:
        current = OUT.read_text(encoding="utf-8") if OUT.exists() else ""
        if current != content:
            print("docs/api-reference.md n'est pas à jour : lance python gen_api_reference.py")
            sys.exit(1)
        print("docs/api-reference.md est à jour.")
    else:
        OUT.write_text(content, encoding="utf-8", newline="\n")
        print(f"{OUT} écrit.")
