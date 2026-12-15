# Backend ML Hub (FastAPI). Voir compose.yaml à la racine et docs/containers.md.
FROM docker.io/library/python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    MLHUB_STORAGE=/data \
    FORWARDED_ALLOW_IPS=127.0.0.1,::1,10.0.0.0/8,172.16.0.0/12,192.168.0.0/16,fc00::/7

WORKDIR /app
COPY requirements.txt requirements.lock ./
# Mêmes versions que celles testées sur le poste de développement (requirements.lock)
RUN pip install --no-cache-dir -r requirements.txt -c requirements.lock

COPY *.py ./
# Compte sans privilèges, utilisé par docker-compose.vps.yml (user: 10001:10001). Les autres compose gardent
# root pour ne pas changer les droits des dossiers de données existants (NAS, poste de développement).
RUN useradd --system --uid 10001 --no-create-home --home-dir /nonexistent mlhub

VOLUME ["/data"]
EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=5s --start-period=20s --retries=3 \
  CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/api/v1/auth/status', timeout=4)"
# Un seul processus (pas de --workers) : jobs, caches et compteurs sont en mémoire (docs/architecture.md).
# --proxy-headers : adresse réelle du client lue dans X-Forwarded-For, mis par nginx (qui remplace l'en-tête envoyé
# par le client). L'en-tête n'est cru que s'il vient d'une adresse de FORWARDED_ALLOW_IPS (réseaux privés : celui
# des conteneurs, où se trouve nginx) ; une requête venue d'ailleurs garde son adresse réelle.
CMD ["uvicorn", "main:app", "--host", "0.0.0.0", "--port", "8000", "--proxy-headers"]
