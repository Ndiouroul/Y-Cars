"""Paramètres de la plateforme, versionnés en base (modifiables sans redéploiement, historisés).

Les règles que le cahier des charges laisse ouvertes (§39) sont ici, avec une valeur par défaut documentée
(docs/decisions) : elles se changent sans code. Chaque décision de validation enregistre la version appliquée.
"""
import copy

from sqlalchemy import func, select

from ..db import Session
from ..models import SettingsVersion
from ..utils import DomainError
from . import access
from .common import audit

DEFAULTS = {
    # Validation intelligente (§19, §39.5). Y-GPU analyse ; la décision appartient à Y-Motors.
    "validation": {
        "auto_approve_min_confidence": 0.8,   # COHERENT, aucune incohérence ≥ seuil bloquant → approuvé
        "auto_reject_min_confidence": 0.85,   # INCOHERENT avec au moins cette confiance → refusé
        "blocking_severity": "HIGH",          # une incohérence de cette gravité impose une revue humaine
        "local_engine_can_auto_approve": False,  # moteur de repli (sans vision) : jamais d'approbation seul
        "max_attempts": 6,                    # au-delà : file d'erreurs (dead letter), revue humaine possible
        "retry_base_seconds": 60,             # backoff exponentiel
        "review_sla_hours": 48,               # délai maximal de traitement humain (alerte)
        "media_url_ttl_seconds": 900,         # durée de vie des liens temporaires d'images transmis à Y-GPU
    },
    # Forfaits (§11, §39.2) — décisions par défaut documentées dans docs/decisions/ADR-002, à approuver.
    "subscriptions": {
        "period_days": 30,                    # durée d'une période de forfait
        "auto_renew": True,                   # renouvellement automatique à l'échéance
        "charge_grace_days": 15,              # délai de paiement d'un frais de publication
        "block_new_publications_when_overdue": True,
        "unpublish_when_overdue": False,      # retrait des annonces impayées (désactivé par défaut)
        "release_quota_on": ["archived", "sold", "suspended_by_owner"],  # libèrent l'emplacement
        "count_pending_in_quota": False,      # une annonce en validation ne consomme pas d'emplacement
        "downgrade_requires_fit": True,       # changement vers un forfait inférieur : usage ≤ nouveaux quotas
    },
    "listings": {
        "max_vehicle_images": 12,
        "max_part_images": 5,                 # fixé par le cahier des charges (§10.3)
        "min_image_width": 400,
        "min_image_height": 300,
        "sensitive_vehicle_fields": ["category", "brand", "model", "version_name", "manufacture_year",
                                     "description", "images", "mileage", "operating_hours", "technical",
                                     "condition", "sale_price", "rental_price"],
        "sensitive_part_fields": ["name", "category", "part_type", "brand", "manufacturer_reference",
                                  "description", "images", "compatibilities", "condition", "price"],
    },
    # Classement (§12.7, §39.6) : le forfait groupe, ces poids départagent au sein d'un même forfait.
    "ranking": {
        "weights": {"relevance": 0.4, "availability": 0.15, "proximity": 0.2, "quality": 0.15, "recency": 0.1},
        "min_relevance": 0.34,                # en dessous : l'annonce n'est pas pertinente, quel que soit le forfait
        "recency_days": 60,
        "max_candidates": 1500,
        "page_size": 20,
    },
    "bookings": {
        "confirmation": "manual",             # manual | automatic (§39.4)
        "request_ttl_hours": 48,              # une demande sans réponse expire
        "max_days": 90,
    },
    "requests": {"ttl_days": 30, "max_open_per_customer": 10, "quotation_default_days": 7},
    "messaging": {"max_length": 4000, "rate_per_minute": 20},
    "assistant": {"history_messages": 12, "retention_days": 90, "max_results": 6},
    "privacy": {"default_location_visibility": "city"},
    "gpu": {"min_withdrawal": 1000},
}


def current():
    row = Session.scalar(select(SettingsVersion).where(SettingsVersion.active.is_(True))
                         .order_by(SettingsVersion.version.desc()))
    data = copy.deepcopy(DEFAULTS)
    if row:
        for k, v in (row.data or {}).items():
            if isinstance(v, dict) and isinstance(data.get(k), dict):
                data[k].update(v)
            else:
                data[k] = v
    return data


def version_number():
    return Session.scalar(select(func.max(SettingsVersion.version))) or 0


def ensure_default():
    if not Session.scalar(select(SettingsVersion.id).limit(1)):
        Session.add(SettingsVersion(version=1, data=copy.deepcopy(DEFAULTS), note="Paramètres initiaux", active=True))
        Session.flush()


def _validate(data):
    try:
        v, sub, rk = data["validation"], data["subscriptions"], data["ranking"]
        approve, reject = float(v["auto_approve_min_confidence"]), float(v["auto_reject_min_confidence"])
        attempts, period, grace = int(v["max_attempts"]), int(sub["period_days"]), int(sub["charge_grace_days"])
        weights = {k: float(x) for k, x in rk["weights"].items()}
        min_rel = float(rk["min_relevance"])
        parts_max = int(data["listings"]["max_part_images"])
    except (KeyError, TypeError, ValueError, AttributeError):
        raise DomainError("Structure des paramètres invalide.")
    if not (0 < approve <= 1 and 0 < reject <= 1):
        raise DomainError("Seuils de confiance : entre 0 et 1.")
    if not 1 <= attempts <= 50 or not 1 <= period <= 366 or not 0 <= grace <= 120:
        raise DomainError("Valeurs hors limites (tentatives 1–50, période 1–366 j, délai de paiement 0–120 j).")
    if any(w < 0 for w in weights.values()) or not 0 <= min_rel <= 1:
        raise DomainError("Poids de classement positifs et pertinence minimale entre 0 et 1.")
    if parts_max > 5:
        raise DomainError("Le cahier des charges limite les pièces à cinq photos.")
    if data["validation"].get("blocking_severity") not in ("LOW", "MEDIUM", "HIGH", "CRITICAL"):
        raise DomainError("Gravité bloquante : LOW, MEDIUM, HIGH ou CRITICAL.")
    if data["bookings"].get("confirmation") not in ("manual", "automatic"):
        raise DomainError("Confirmation des réservations : manual ou automatic.")


def publish(actor, data, note):
    access.require(access.has_role(actor, "admin"), "Seul un administrateur publie des paramètres.")
    if not isinstance(data, dict):
        raise DomainError("Objet JSON attendu.")
    merged = copy.deepcopy(DEFAULTS)
    for k, v in data.items():
        if k in merged and isinstance(merged[k], dict) and isinstance(v, dict):
            merged[k].update(v)
        elif k in merged:
            merged[k] = v
    _validate(merged)
    if len((note or "").strip()) < 5:
        raise DomainError("Décrivez la modification.")
    for row in Session.scalars(select(SettingsVersion).where(SettingsVersion.active.is_(True))):
        row.active = False
    row = SettingsVersion(version=version_number() + 1, data=merged, note=note.strip()[:255], active=True,
                          created_by_id=actor.id)
    Session.add(row)
    Session.flush()
    audit(actor, "settings.published", "settings", row.id, after={"version": row.version}, reason=note)
    return row


def versions():
    return Session.scalars(select(SettingsVersion).order_by(SettingsVersion.version.desc()).limit(50)).all()
