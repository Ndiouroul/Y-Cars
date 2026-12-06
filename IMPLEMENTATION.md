# Y-Motors — état de l'implémentation

Réécriture complète du cahier des charges `README.md` sur l'architecture commune Cons (Flask 3,
SQLAlchemy 2, PostgreSQL, service comptable indépendant). Code dans `app/`.
L'ancien prototype « y-cars » (`containers/`, `events/`, `scripts/`, `static/`, `templates/`, `tests/` à la
racine, `dockerfiles/Dockerfile`, `requirements/base.txt` et `prod.txt`) n'est plus utilisé ; il est conservé,
avec son compose dans `docker-compose.legacy.yml` et ses variables dans `.env.legacy.example`, tant qu'il n'a
pas été archivé.

## Démarrage

```bash
cp .env.example .env                       # remplir les secrets (déjà générés dans le .env existant)
docker compose -p y-cars stop interface    # l'ancienne interface occupe le port 5001
docker compose up -d --build               # projet compose « y-motors », distinct de l'ancien « y-cars »
# application : http://127.0.0.1:${APP_PORT:-5001}  (à placer derrière un reverse proxy HTTPS)
docker compose --profile events up -d      # facultatif : Redpanda (+ YM_KAFKA_BROKERS=redpanda:9092)
docker compose --profile s3 up -d          # facultatif : SeaweedFS (STORAGE_BACKEND=s3, seaweedfs-s3.local.json)
docker compose --profile monitoring up -d  # facultatif : Prometheus (fichier monitoring/token)
```

Données de démonstration (hors production) : `SEED_DEMO=true` au premier démarrage, ou
`docker compose run --rm web flask --app wsgi:app ymotors seed`. Comptes `demo_concession`, `demo_pieces`,
`demo_chauffeur`, `demo_mecanicien`, `demo_client` (mot de passe : `SEED_DEMO_PASSWORD` du `.env`).

Services : `bootstrap` (schémas, paramètres versionnés, référentiels, compte de direction, rôle
`ymotors_outbox_reader`), `web`, `worker` (tâches planifiées + relais Kafka), `accounting` (API interne),
`accounting-worker` (consommation de l'outbox), `postgres`, `accounting-db`, `redis`.
Conteneurs en lecture seule, `cap_drop: ALL`, `no-new-privileges`, bases sur réseaux internes sans port
publié, web lié à 127.0.0.1. Les services comptables ne reçoivent que leurs propres variables (pas de
`env_file`). La pile a ses propres secrets `YM_*` : les valeurs historiques faibles du `.env` (pile legacy)
ne sont jamais utilisées.

## Couverture fonctionnelle

| Domaine | Implémentation |
|---|---|
| Inscription par rôle (concessionnaire, vendeur de pièces, chauffeur, mécanicien, client), vérification e-mail, activation, mot de passe oublié | `services/identity.py`, `web/auth.py` |
| Profils professionnels (validation IA + humaine), CV chauffeur (expériences, formations, permis), vérifications (téléphone, identité, documents) | `profiles.py`, `trust.py`, `/compte/profil`, `/compte/cv`, `/compte/verifications` |
| Boutiques : fiche, horaires, géolocalisation, statut, version publique validée | `shops.py`, `/pro/boutiques` |
| Véhicules : 4 formulaires (général, technique, état, photos), vente / location / les deux, multi-boutiques, historique des versions | `vehicles.py`, `/pro/vehicules/<id>` |
| Pièces : compatibilités (50 max), stock par boutique, mouvements idempotents, alertes de seuil | `parts.py`, `/pro/pieces`, `/pro/stocks` |
| Validation intelligente : Y-GPU (rappel signé HMAC, fenêtre 300 s, version contrôlée) ou moteur local + revue humaine motivée ; seule la version validée est publique | `validation.py`, `ygpu.py`, `/admin/validations` |
| Forfaits : quotas (Classic 2 véhicules / boutique, 3 pièces), frais de publication, paiements confirmés par une autre personne, rétrogradation contrôlée | `subscriptions.py`, `payments.py`, `/pro/forfait`, `/admin/paiements` |
| Recherche (achat, location, pièces, chauffeurs, mécaniciens, boutiques), comparateur, assistant conversationnel | `search.py`, `assistant.py`, `/recherche/<domaine>`, `/comparer`, `/assistant` |
| Réservations (location, chauffeur, mécanicien) : disponibilités, chevauchements refusés, cycle de vie complet | `bookings.py`, `/pro/disponibilites`, `/reservations` |
| Demandes de service → réponses → devis (révisions, contre-proposition, expiration) | `requests.py`, `/demandes`, `/devis`, `/pro/devis/nouveau` |
| Messagerie contextualisée, lecture, archivage | `messaging.py`, `/messages` |
| Avis par critères (une fois, après prestation), favoris avec alertes sur prix validé, signalements, modération | `trust.py`, `/admin/signalements`, `/admin/evaluations` |
| Statistiques pro, observabilité admin, audit | `stats.py`, `/pro/statistiques`, `/admin/observabilite`, `/admin/audit` |
| API REST `/api/v1` (80 chemins, 104 opérations) | `web/api.py`, `docs/api/openapi.yaml` (généré par `docs/api/gen_openapi.py`) |

## Exigences communes Cons

- **Comptabilité type Y-Shops** : service indépendant (`ymotors/accounting/`), partie double, journal chaîné
  SHA-256, contre-passations, idempotence par événement, clôtures quotidiennes signées HMAC, anomalies.
  Vues : professionnel (`/pro/comptabilite`), plateforme (`/admin/comptabilite`). L'outbox est lue par un
  rôle PostgreSQL limité à `SELECT` sur `outbox_events`.
- **Allocation GPU** : inscription, pause / reprise / révocation (`/compte/gpu`), contributions poussées par
  Workshop Cloud (`POST /api/v1/gpu/contributions`, jeton de service, idempotent), portefeuille séparé,
  retraits validés par la finance.
- **Gestion locale hors ligne** : appareils enregistrés (`/pro/appareils`, jeton affiché une fois, stocké
  haché), `GET /api/v1/local/snapshot`, `POST /api/v1/local/sync` (lot idempotent, conflits renvoyés sans
  effet, permissions réévaluées à chaque synchronisation).
- **Bus d'événements** : outbox transactionnelle relayée vers Redpanda (`KAFKA_TOPIC`) quand configuré.

## Vérifications

- 27 tests verts sur SQLite et sur PostgreSQL 16 : rendu de toutes les pages par rôle, parcours complet du
  concessionnaire (inscription → e-mail → profil → boutique → 4 formulaires → validation → publication),
  vendeur de pièces et dépassement de quota, CV chauffeur, messagerie et conversation étrangère,
  réservation (chevauchement, avis unique), demande → devis → acceptation, forfait payé et confirmé par un
  tiers, API (demandes, devis, avis, favoris, signalements), rappel Y-GPU falsifié / périmé / hors version,
  jetons expirés ou réutilisés, médias privés, CSRF et en-têtes, redirections et chemins de fichiers.
- Pile complète lancée dans un projet compose isolé (`ymotors-verify`, port 15001, supprimé ensuite) :
  bootstrap, santé de tous les services, recherche, connexion de démonstration, pages pro en 200,
  événements reçus par le service comptable (aucune anomalie), métriques refusées sans jeton.
- Revue de sécurité (corrections apportées pendant la finalisation) :
  - redirection `back` acceptant `/\hôte` → contrôle centralisé `safe_next` (refuse aussi les caractères de contrôle) ;
  - clés de stockage : octet nul, `\`, longueur, et confinement `realpath` sous la racine ;
  - favoris : l'instantané n'expose que la version publique validée ; alertes de prix envoyées seulement
    après validation (plus de fuite d'un prix non publié) ;
  - jeton d'API affiché dans la page, jamais dans un message flash (cookie) ;
  - liens d'e-mail jamais écrits sur disque en production ;
  - `emit()` : identifiant positionnel uniquement (collision `entity_id` corrigée, aussi dans Y-Food et Y-Transit) ;
  - scripts sans `innerHTML` ni `eval`, CSP sans script inline, URL de galerie limitées à `/media/` ;
  - services comptables sans accès au `.env` complet ; secrets propres à la pile.

## Reste à faire / limites

- Remplacement de l'ancien conteneur `y-cars` : à faire par l'utilisateur (voir Démarrage).
- Validation IA spécialisée et assistant Y-GPU : moteur local + revue humaine tant que GPUServeur n'est pas
  terminé (`YGPU_BASE_URL` vide).
- Passerelle SMS réelle (`SMS_GATEWAY_URL`) et secrets Wave / Orange Money à renseigner en production.
