"""Garde-fous : la documentation doit suivre le code."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import registry  # noqa: E402
from main import app  # noqa: E402

DOCS = Path(__file__).resolve().parents[2] / "docs"


def test_every_route_is_documented():
    api = (DOCS / "api.md").read_text(encoding="utf-8")
    missing = []
    # routes publiées dans la description OpenAPI (toutes les routes de l'API, sous /api/v1)
    for path, ops in app.openapi()["paths"].items():
        for method in ops:
            if f"### {method.upper()} {path}" not in api:
                missing.append(f"{method.upper()} {path}")
    assert not missing, f"Routes absentes de docs/api.md : {missing}"


def test_api_reference_is_up_to_date():
    """docs/api-reference.md est généré depuis le code et api.md : à relancer après un changement de route."""
    import subprocess
    script = Path(__file__).resolve().parent.parent / "gen_api_reference.py"
    r = subprocess.run([sys.executable, str(script), "--check"], capture_output=True, text=True,
                       encoding="utf-8", errors="replace")
    assert r.returncode == 0, r.stdout + r.stderr


def test_every_route_is_in_openapi():
    """Aucune route cachée de la description OpenAPI (sinon elle échapperait au contrôle ci-dessus)."""
    import re
    source = (Path(__file__).resolve().parent.parent / "main.py").read_text(encoding="utf-8")
    declared = len(re.findall(r"^@(?:router|public)\.(get|post|put|patch|delete)\(", source, re.M))
    assert sum(len(ops) for ops in app.openapi()["paths"].values()) == declared


def test_every_algorithm_is_documented():
    text = (DOCS / "algorithms.md").read_text(encoding="utf-8")
    missing = [a for a in registry.ALGORITHMS if f"`{a}`" not in text]
    assert not missing, f"Algorithmes absents de docs/algorithms.md : {missing}"


def test_every_card_metric_is_documented():
    text = (DOCS / "model-card.md").read_text(encoding="utf-8")
    for m in ("accuracy", "balanced_accuracy", "roc_auc", "per_class", "majority_baseline", "r2", "rmse", "mae"):
        assert f"`{m}`" in text, m


def test_every_card_field_is_documented():
    text = (DOCS / "model-card.md").read_text(encoding="utf-8")
    for field in ("feature_importance", "search", "features", "ignored_columns", "balance_classes"):
        assert f"`{field}`" in text, field


def test_docs_index_files_exist():
    for name in ("architecture", "api", "algorithms", "model-card", "user-guide", "changelog", "roadmap"):
        assert (DOCS / f"{name}.md").exists(), name


def test_container_healthcheck_uses_public_route():
    """Avec MLHUB_AUTH, une route protégée répond 401 : le contrôle de santé du conteneur échouerait."""
    import re
    docker = (Path(__file__).resolve().parents[1] / "Dockerfile").read_text(encoding="utf-8")
    url = re.search(r"urlopen\('http://127.0.0.1:8000([^']+)'", docker).group(1)
    import main
    assert url.removeprefix(main.API_PREFIX) in {r.path for r in main.public.routes}


def test_integration_examples_in_interactive_docs(tmp_path):
    """Exemples JavaScript (fetch) et Python (requests) sur les trois routes principales, syntaxe valide."""
    import shutil
    import subprocess

    import examples
    import main
    assert examples.API_PREFIX == main.API_PREFIX
    paths = app.openapi()["paths"]
    for (method, path), s in examples.SAMPLES.items():
        op = paths[main.API_PREFIX + path][method]
        assert [c["label"] for c in op["x-codeSamples"]] == ["JavaScript (fetch)", "Python (requests)"]
        assert "```js" in op["description"] and "```python" in op["description"]
        assert op["description"].count("#### Exemple") == 1      # ajoutés une seule fois
        assert "X-API-Key" in s["javascript"] and "X-API-Key" in s["python"]
        compile(s["python"], path, "exec")
        node = shutil.which("node")
        if node:
            f = tmp_path / "exemple.mjs"
            f.write_text(s["javascript"], encoding="utf-8")
            r = subprocess.run([node, "--check", str(f)], capture_output=True, text=True)
            assert r.returncode == 0, r.stderr
    assert app.openapi()["paths"] is paths   # schéma en cache : pas de double ajout
