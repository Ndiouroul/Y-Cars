# Y-Cars — reconstruction Docker (hypothèse)

> ⚠️ **Ce n'est pas la configuration d'origine du projet.**
> Elle a été déduite de l'arborescence (les fichiers source sont absents).
> Les noms de modules, collections, buckets et topics restent à confirmer.

## Données déduites de l'arborescence

| Indice | Déduction |
|---|---|
| `containers/` + `domaine/`, `application/use_cases/`, `ports/`, `adapters/` | architecture hexagonale / DDD |
| `containers/interface/` + `templates/`, `static/`, `routes/` | application web Flask |
| `containers/processing/` + `messaging/consumer/`, `producer_flask/` | worker événementiel |
| `events/schemas/`, `redpanda_data/` | broker Redpanda (API Kafka) |
| `scripts/postgres/` | PostgreSQL + scripts d'init |
| `storage/img`, `storage/models` | volume de stockage persistant |
| `containers/bootstrap/` + `containers/interface/bootstrap/` | bootstrap cœur + bootstrap web |

## Trois bases + un broker

- **PostgreSQL** : transactions (clients, chauffeurs, concessionnaires,
  paiements, pièces). DSN : `postgresql+psycopg://cons:cons@postgres:5432/y_cars`.
- **ArangoDB** : graphe marketplace (véhicules, annonces, relations).
  Base `y_cars`, graphe cible `marketplace` (hypothèse).
- **SeaweedFS** : images véhicules, QR codes, documents.
  Buckets `y-cars-images`, `y-cars-qr`, `y-cars-documents` (hypothèse).
- **Redpanda** : événements de domaine (`events/schemas/`).

## Fichiers

```
Y-Cars/
├── compose.yaml              # redpanda + postgres + arango + seaweedfs + interface + processing
├── dockerfiles/Dockerfile    # image unique, commande surchargée par service
├── requirements-draft.txt    # dépendances provisoires
├── seaweedfs-s3.json         # identités S3 de dev
├── .env.example              # variables à copier en .env
└── README.md
```

## Bootstrap attendu

`containers/bootstrap/` doit initialiser, dans cet ordre :

1. attente de PostgreSQL / ArangoDB / SeaweedFS ;
2. migrations PostgreSQL (`scripts/postgres/` ou Alembic) ;
3. base + collections + graphe ArangoDB ;
4. buckets SeaweedFS ;
5. topics Redpanda ;
6. conteneur d'injection de dépendances.

`containers/interface/bootstrap/` consomme ce conteneur pour brancher Flask
(sessions, blueprints, templates). Une implémentation de référence se trouve
dans `../_reconstruction/bootstrap/`.

## Utilisation

```bash
cd ~/Mines/Projects/Web/Cons/Y-Cars
cp .env.example .env
docker compose up -d --build

# Avec la console Redpanda (http://localhost:8080)
docker compose --profile tools up -d

# Logs
docker compose logs -f interface processing
```

## Résultat attendu dans l'état actuel

- `redpanda`, `postgres`, `arango`, `seaweedfs` **peuvent démarrer**.
- `interface` et `processing` **échoueront au runtime** : les modules Python
  n'existent pas encore (dossiers vides). Ce n'est pas un bug de la config.
- Les buckets et le graphe Arango ne seront créés que quand le bootstrap réel
  sera en place ; en attendant, ils restent absents.

## Pour passer de l'hypothèse au réel

1. Restaurer les sources de `Y-Cars/`.
2. Lire le vrai `requirements/` et le point d'entrée (`wsgi.py`, `app.py`, `main.py`).
3. Remplacer `requirements-draft.txt` et les `command:` du compose.
4. Confirmer bases, collections, buckets et topics.
5. Ajouter un `.dockerignore` (exclure `redpanda_data/`, `storage/`, `.idea/`,
   `__pycache__/`, `.pytest_cache/`).
