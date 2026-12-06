"""Gestion de l'activité des professionnels → comptabilité (modèle Y-Shops, readme_cons §5.1).

Chaque professionnel tient la comptabilité de son activité dans le grand livre commun, périmètre
``scope_id`` = sa boutique (concessionnaire, vendeur de pièces) ou ``user:<id>`` (chauffeur, mécanicien, et
charges non affectées à une boutique). Les opérations proviennent :
- des actions de la plateforme (vente d'un véhicule, mouvement de stock « vente », location terminée,
  frais de publication réglés) ;
- de saisies déclarées (vente de prestation, achat, charge, encaissement d'une créance, règlement fournisseur).
Chaque opération est idempotente (référence unique) et produit un événement comptable.
"""
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from ..db import Session
from ..models import BusinessEntry, Shop
from ..utils import DomainError, NotFound, money
from . import access
from .common import audit, emit, next_number

KINDS = {"sale": "Vente / prestation", "purchase": "Achat", "expense": "Charge", "collection": "Encaissement client",
         "settlement": "Règlement fournisseur"}
METHODS = {"cash": "Espèces", "wave": "Wave", "orange_money": "Orange Money", "bank": "Banque",
           "credit": "À crédit (créance / dette)"}
CATEGORIES = {
    "sale": {"vehicle_sale": "Vente de véhicule", "vehicle_rental": "Location de véhicule", "part_sale": "Vente de pièces",
             "driving_service": "Prestation de chauffeur", "repair_service": "Prestation de mécanique",
             "other_sale": "Autre vente"},
    "purchase": {"vehicle_purchase": "Achat de véhicule", "stock_purchase": "Achat de pièces",
                 "other_purchase": "Autre achat"},
    "expense": {"rent": "Loyer", "salaries": "Salaires", "fuel": "Carburant", "utilities": "Eau / électricité",
                "transport": "Transport", "maintenance": "Entretien", "marketing": "Publicité",
                "payment_fees": "Frais bancaires et mobiles", "other": "Autre charge"},
    "collection": {"receivable": "Créance client"}, "settlement": {"payable": "Dette fournisseur"},
}


def scopes(user):
    """Périmètres comptables de la personne : ses boutiques + son activité propre."""
    rows = [(f"user:{user.id}", "Activité propre / non affectée")]
    rows += [(s.id, s.name) for s in Session.scalars(select(Shop).where(Shop.owner_user_id == user.id)
                                                     .order_by(Shop.created_at))]
    return rows


def _check_scope(user, scope_id):
    if scope_id in (None, "", f"user:{user.id}"):
        return f"user:{user.id}"
    shop = Session.get(Shop, scope_id)
    if not shop or shop.owner_user_id != user.id:
        raise NotFound("Périmètre introuvable.")
    return shop.id


def record(user, kind, amount, method, label, category="", scope_id=None, resource=("", ""), reference=None):
    access.require_perm(user, "accounting.view")
    if kind not in KINDS:
        raise DomainError("Nature d'opération invalide.")
    if method not in METHODS or (method == "credit" and kind in ("collection", "settlement")):
        raise DomainError("Moyen de règlement invalide.")
    amount = money(amount)
    if amount <= 0:
        raise DomainError("Montant positif attendu.")
    label = (label or "").strip()[:160]
    if len(label) < 3:
        raise DomainError("Libellé requis.")
    if category and category not in CATEGORIES[kind]:
        raise DomainError("Catégorie invalide.")
    scope = _check_scope(user, scope_id)
    if reference and Session.scalar(select(BusinessEntry.id).where(BusinessEntry.reference == reference)):
        return None
    entry = BusinessEntry(number=next_number("OPE"), user_id=user.id, scope_id=scope, kind=kind,
                          category=category or next(iter(CATEGORIES[kind])), label=label, amount=amount,
                          method=method, resource_type=resource[0], resource_id=resource[1], reference=reference)
    try:
        with Session.begin_nested():
            Session.add(entry)
            Session.flush()
    except IntegrityError:
        return None
    emit(f"pro.{kind}.recorded", entry.id, amount=amount, method=method, category=entry.category, label=label,
         dims={"scope_id": scope, "party_id": user.id, "item_id": resource[1] or entry.id, "category": entry.category})
    audit(user, f"business.{kind}", "business_entry", entry.id, after={"amount": str(amount), "scope": scope})
    return entry


def entries(user, scope_id=None, limit=300):
    q = select(BusinessEntry).where(BusinessEntry.user_id == user.id)
    if scope_id:
        q = q.where(BusinessEntry.scope_id == scope_id)
    return Session.scalars(q.order_by(BusinessEntry.created_at.desc()).limit(limit)).all()
