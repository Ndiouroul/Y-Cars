# syntax=docker/dockerfile:1
# =============================================================================
#  Y-Cars — Dockerfile de RECONSTRUCTION (hypothèse)
#
#  ⚠️  Ce n'est PAS le Dockerfile d'origine.
#  Il est déduit uniquement des noms de dossiers présents dans Y-Cars/.
#  Tout ce qui est marqué [HYPOTHÈSE] doit être vérifié/corrigé.
#
#  Contexte de build : racine du projet Y-Cars (.)
#  Exemple :
#      docker build -f dockerfiles/Dockerfile -t y-cars/app:dev .
# =============================================================================
FROM python:3.12-slim AS runtime

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PYTHONPATH=/app \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

WORKDIR /app

# Dépendances système [HYPOTHÈSE] : libpq pour PostgreSQL, build-essential si
# un paquet Python doit compiler (psycopg2, extensions, etc.).
RUN apt-get update \
 && apt-get install -y --no-install-recommends \
        build-essential \
        libpq-dev \
        curl \
 && rm -rf /var/lib/apt/lists/*

# Dépendances Python : fichier PROVISOIRE (le dossier requirements/ est vide).
# → À remplacer par le vrai requirements/ du projet une fois restauré.
COPY requirements-draft.txt /tmp/requirements.txt
RUN pip install -r /tmp/requirements.txt

# Code applicatif. Les dossiers existent mais sont vides aujourd'hui.
COPY containers/ ./containers/
COPY events/ ./events/

# Utilisateur non-root.
RUN useradd --create-home --uid 10001 appuser \
 && chown -R appuser:appuser /app
USER appuser

EXPOSE 8000

# Commande par défaut [HYPOTHÈSE] : interface Flask servie par gunicorn.
# Le nom du module WSGI (containers.interface.wsgi:app) est une supposition.
# Le service `processing` surcharge cette commande dans compose.yaml.
CMD ["gunicorn", "--bind", "0.0.0.0:8000", "--workers", "2", \
     "--access-logfile", "-", "containers.interface.wsgi:app"]
