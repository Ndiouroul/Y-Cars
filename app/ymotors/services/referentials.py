"""Référentiels administrables (§9.1 « structure extensible », §35.3) et grilles de forfaits (§11).

- catégories de véhicules : chaque catégorie décrit ses champs techniques et d'état (formulaires conditionnels,
  §9.3) et l'unité d'usage (kilomètres ou heures de fonctionnement) ;
- marques et modèles, catégories de pièces, spécialisations mécaniques, niveaux de formation, motifs de
  signalement : modifiables sans toucher au code ;
- forfaits : les six niveaux et leurs quotas sont ceux du cahier des charges, sans invention (§40.3).
"""
from decimal import Decimal

from sqlalchemy import select

from ..db import Session
from ..models import Plan, RefEntry
from ..utils import DomainError, NotFound, money, slugify
from . import access
from .common import audit

KINDS = {"vehicle_category": "Catégories de véhicules", "brand": "Marques", "model": "Modèles",
         "part_category": "Catégories de pièces", "specialization": "Spécialisations mécaniques",
         "training_level": "Niveaux de formation", "report_reason": "Motifs de signalement",
         "license": "Catégories de permis"}

# Champs proposés : (code, libellé, type, options). Types : text | int | number | select | bool.
FUEL = ["essence", "diesel", "hybride", "electrique", "gpl", "autre"]
GEARBOX = ["manuelle", "automatique", "semi-automatique"]
_ROAD_TECH = [("engine", "Motorisation", "text", None), ("fuel", "Carburant / énergie", "select", FUEL),
              ("displacement_cc", "Cylindrée (cm³)", "int", None), ("power_hp", "Puissance (ch)", "int", None),
              ("transmission", "Transmission", "select", ["traction", "propulsion", "integrale"]),
              ("gearbox", "Boîte de vitesses", "select", GEARBOX), ("cylinders", "Nombre de cylindres", "int", None),
              ("consumption_l100", "Consommation (L/100 km)", "number", None),
              ("features", "Caractéristiques particulières", "text", None)]
_CONDITION = [("general", "État général", "select", ["neuf", "tres_bon", "bon", "correct", "a_reparer"]),
              ("mechanical", "État mécanique déclaré", "text", None), ("body", "État de la carrosserie", "text", None),
              ("maintenance_history", "Historique d'entretien disponible", "bool", None),
              ("documents", "Documents disponibles", "text", None),
              ("previous_owners", "Propriétaires précédents", "int", None),
              ("observations", "Observations", "text", None)]

DEFAULT_CATEGORIES = [
    ("voiture", "Voitures", {"usage_unit": "km", "doors": True, "body_types": [
        "berline", "citadine", "break", "suv", "4x4", "monospace", "coupe", "cabriolet", "pick-up"],
        "technical": _ROAD_TECH, "condition": _CONDITION}),
    ("moto", "Motos et scooters", {"usage_unit": "km", "doors": False, "body_types": [
        "roadster", "sportive", "trail", "custom", "scooter", "cross"],
        "technical": [("engine", "Motorisation", "text", None), ("fuel", "Carburant / énergie", "select", FUEL),
                      ("displacement_cc", "Cylindrée (cm³)", "int", None), ("power_hp", "Puissance (ch)", "int", None),
                      ("gearbox", "Boîte de vitesses", "select", GEARBOX),
                      ("cooling", "Refroidissement", "select", ["air", "liquide"]),
                      ("features", "Caractéristiques particulières", "text", None)],
        "condition": _CONDITION}),
    ("tracteur", "Tracteurs et engins agricoles", {"usage_unit": "hours", "doors": False, "body_types": [],
        "technical": [("engine", "Motorisation", "text", None), ("fuel", "Carburant / énergie", "select", FUEL),
                      ("power_hp", "Puissance (ch)", "int", None),
                      ("traction", "Type de traction", "select", ["2rm", "4rm", "chenilles"]),
                      ("gearbox", "Boîte de vitesses", "select", GEARBOX + ["hydrostatique"]),
                      ("pto", "Prise de force", "text", None), ("hydraulics", "Relevage / hydraulique", "text", None),
                      ("features", "Équipements", "text", None)],
        "condition": _CONDITION}),
    ("camion", "Camions", {"usage_unit": "km", "doors": True, "body_types": [
        "porteur", "tracteur_routier", "benne", "citerne", "frigorifique", "plateau"],
        "technical": _ROAD_TECH + [("payload_t", "Charge utile (t)", "number", None),
                                   ("axles", "Nombre d'essieux", "int", None)],
        "condition": _CONDITION}),
    ("utilitaire", "Utilitaires", {"usage_unit": "km", "doors": True, "body_types": [
        "fourgon", "fourgonnette", "pick-up", "minibus", "plateau"],
        "technical": _ROAD_TECH + [("payload_t", "Charge utile (t)", "number", None)], "condition": _CONDITION}),
    ("autre", "Autres véhicules motorisés", {"usage_unit": "km", "doors": False, "body_types": [],
        "technical": [("engine", "Motorisation", "text", None), ("fuel", "Carburant / énergie", "select", FUEL),
                      ("power_hp", "Puissance (ch)", "int", None), ("features", "Caractéristiques", "text", None)],
        "condition": _CONDITION}),
]
DEFAULT_BRANDS = {
    "toyota": ("Toyota", ["Corolla", "Yaris", "RAV4", "Hilux", "Land Cruiser", "Prado", "Camry", "HiAce"]),
    "peugeot": ("Peugeot", ["208", "301", "308", "3008", "508", "Partner", "Boxer"]),
    "renault": ("Renault", ["Clio", "Logan", "Duster", "Megane", "Kangoo", "Master"]),
    "hyundai": ("Hyundai", ["Accent", "Elantra", "Tucson", "Santa Fe", "i10", "H1"]),
    "kia": ("Kia", ["Picanto", "Rio", "Sportage", "Sorento"]),
    "mercedes": ("Mercedes-Benz", ["Classe C", "Classe E", "Sprinter", "Actros", "GLE"]),
    "nissan": ("Nissan", ["Almera", "Patrol", "Navara", "X-Trail", "Urvan"]),
    "mitsubishi": ("Mitsubishi", ["L200", "Pajero", "Canter"]),
    "suzuki": ("Suzuki", ["Swift", "Vitara", "Jimny"]),
    "honda": ("Honda", ["Civic", "CR-V", "Accord", "CB 125", "PCX"]),
    "yamaha": ("Yamaha", ["YBR 125", "Crypton", "NMAX"]),
    "jakarta": ("Jakarta", ["Jakarta 125", "Jakarta 150"]),
    "massey_ferguson": ("Massey Ferguson", ["MF 375", "MF 4708", "MF 290"]),
    "john_deere": ("John Deere", ["5050D", "5075E", "6120M"]),
    "iveco": ("Iveco", ["Daily", "Eurocargo", "Trakker"]),
    "man": ("MAN", ["TGS", "TGM"]),
}
DEFAULT_PART_CATEGORIES = [
    ("moteur", "Moteur"), ("filtration", "Filtres et entretien"), ("freinage", "Freinage"),
    ("suspension", "Suspension et direction"), ("transmission", "Transmission et embrayage"),
    ("electricite", "Électricité et batterie"), ("refroidissement", "Refroidissement"),
    ("carrosserie", "Carrosserie et vitrage"), ("eclairage", "Éclairage"), ("pneumatiques", "Pneus et jantes"),
    ("echappement", "Échappement"), ("interieur", "Habitacle et accessoires"), ("agricole", "Pièces agricoles"),
    ("poids_lourd", "Pièces poids lourds"), ("moto", "Pièces moto"),
]
DEFAULT_SPECIALIZATIONS = [
    ("mecanique_generale", "Mécanique générale"), ("electricite_auto", "Électricité automobile"),
    ("diagnostic", "Diagnostic électronique"), ("climatisation", "Climatisation"),
    ("carrosserie_peinture", "Carrosserie et peinture"), ("boite_vitesses", "Boîtes de vitesses"),
    ("moteur_diesel", "Moteurs diesel"), ("poids_lourds", "Poids lourds"), ("motos", "Motos"),
    ("engins_agricoles", "Engins agricoles"), ("pneumatique", "Pneumatique et géométrie"),
    ("tolerie", "Tôlerie"),
]
DEFAULT_TRAINING_LEVELS = [
    ("attestation", "Attestation / formation courte"), ("cap", "CAP"), ("bep", "BEP / BT"),
    ("bac_pro", "Bac professionnel / BTI"), ("bts", "BTS / DUT"), ("licence", "Licence"),
    ("master", "Master / ingénieur"), ("autre", "Autre"),
]
DEFAULT_REPORT_REASONS = [
    ("fraude", "Fraude ou arnaque suspectée"), ("faux_contenu", "Informations fausses ou trompeuses"),
    ("photos", "Photos sans rapport ou volées"), ("inapproprie", "Contenu inapproprié"),
    ("doublon", "Annonce en double"), ("comportement", "Comportement abusif"), ("autre", "Autre"),
]
DEFAULT_LICENSES = [("A", "A — motos"), ("B", "B — véhicules légers"), ("C", "C — poids lourds"),
                    ("D", "D — transport de personnes"), ("E", "E — remorques"), ("F", "F — engins agricoles")]

# Grilles du cahier des charges (§11.2, §11.3) — reprises à l'identique.
PLAN_GRID = {
    "dealer": [("classic", "Classic", 1, 2, None, 1, 0), ("extra", "Extra", 2, 10, None, 2, 1000),
               ("superieur", "Supérieur", 3, 15, None, 3, 1500), ("premium", "Premium", 4, 20, None, 5, 2000),
               ("diamond", "Diamond", 5, 25, None, 10, 3000), ("elite", "Elite", 6, 50, None, None, 5000)],
    "parts_seller": [("classic", "Classic", 1, None, 3, 1, 100), ("extra", "Extra", 2, None, 15, 2, 125),
                     ("superieur", "Supérieur", 3, None, 25, 3, 150), ("premium", "Premium", 4, None, 40, 5, 200),
                     ("diamond", "Diamond", 5, None, 60, 10, 250), ("elite", "Elite", 6, None, 100, None, 300)],
}
PLAN_TYPES = {"dealer": "Concessionnaires (VTR / BTQ)", "parts_seller": "Vendeurs de pièces détachées"}


def ensure_defaults():
    if Session.scalar(select(RefEntry.id).limit(1)) is None:
        for i, (code, name, data) in enumerate(DEFAULT_CATEGORIES):
            Session.add(RefEntry(kind="vehicle_category", code=code, name=name, position=i, data={
                **data, "technical": [list(f) for f in data["technical"]],
                "condition": [list(f) for f in data["condition"]]}))
        for i, (code, (name, models)) in enumerate(DEFAULT_BRANDS.items()):
            Session.add(RefEntry(kind="brand", code=code, name=name, position=i))
            for j, m in enumerate(models):
                Session.add(RefEntry(kind="model", code=f"{code}:{slugify(m)}", name=m, parent_code=code, position=j))
        for kind, rows in (("part_category", DEFAULT_PART_CATEGORIES), ("specialization", DEFAULT_SPECIALIZATIONS),
                           ("training_level", DEFAULT_TRAINING_LEVELS), ("report_reason", DEFAULT_REPORT_REASONS),
                           ("license", DEFAULT_LICENSES)):
            for i, (code, name) in enumerate(rows):
                Session.add(RefEntry(kind=kind, code=code, name=name, position=i))
    if Session.scalar(select(Plan.id).limit(1)) is None:
        for ptype, rows in PLAN_GRID.items():
            for code, name, rank, per_shop, products, shops, price in rows:
                Session.add(Plan(professional_type=ptype, code=code, name=name, rank=rank,
                                 vehicle_limit_per_shop=per_shop, product_limit=products, shop_limit=shops,
                                 price_per_item=Decimal(price)))
    Session.flush()


# ------------------------------------------------------------------ lecture
def entries(kind, active_only=True, parent=None):
    q = select(RefEntry).where(RefEntry.kind == kind)
    if active_only:
        q = q.where(RefEntry.active.is_(True))
    if parent is not None:
        q = q.where(RefEntry.parent_code == parent)
    return Session.scalars(q.order_by(RefEntry.position, RefEntry.name)).all()


def mapping(kind, active_only=False):
    return {e.code: e.name for e in entries(kind, active_only)}


def category(code):
    e = Session.scalar(select(RefEntry).where(RefEntry.kind == "vehicle_category", RefEntry.code == (code or "")))
    return e


def category_fields(code, section):
    """Champs d'une section (technical | condition) pour une catégorie : [(code, label, type, options)]."""
    e = category(code)
    return [tuple(f) for f in ((e.data or {}).get(section) or [])] if e else []


def brand_name(code_or_name):
    e = Session.scalar(select(RefEntry).where(RefEntry.kind == "brand", RefEntry.code == (code_or_name or "")))
    return e.name if e else (code_or_name or "")


def models_by_brand():
    out = {}
    for m in entries("model"):
        out.setdefault(m.parent_code, []).append(m.name)
    return out


# ------------------------------------------------------------------ administration
def save_entry(actor, kind, form, entry_id=None):
    access.require(access.has_role(actor, "admin", "moderator"), "Action réservée à l'administration.")
    if kind not in KINDS:
        raise DomainError("Référentiel inconnu.")
    name = (form.get("name") or "").strip()[:120]
    if len(name) < 2:
        raise DomainError("Libellé requis.")
    if entry_id:
        e = Session.get(RefEntry, entry_id)
        if not e or e.kind != kind:
            raise NotFound("Entrée introuvable.")
    else:
        parent = (form.get("parent_code") or "").strip()[:60]
        base = slugify(form.get("code") or name, "entree").replace("-", "_")[:40]
        code = f"{parent}:{base}" if kind == "model" and parent else base
        if Session.scalar(select(RefEntry.id).where(RefEntry.kind == kind, RefEntry.code == code)):
            raise DomainError("Ce code existe déjà.")
        e = RefEntry(kind=kind, code=code, name=name, parent_code=parent)
        Session.add(e)
    e.name = name
    e.active = form.get("active", "1") == "1"
    e.position = int(form.get("position") or e.position or 0)
    if kind == "vehicle_category" and form.get("usage_unit") in ("km", "hours"):
        e.data = {**(e.data or {}), "usage_unit": form.get("usage_unit")}
    Session.flush()
    audit(actor, "referential.saved", "referential", e.id, after={"kind": kind, "code": e.code, "name": name})
    return e


# ------------------------------------------------------------------ forfaits (§27.5)
def plans(ptype=None, active_only=True):
    q = select(Plan)
    if ptype:
        q = q.where(Plan.professional_type == ptype)
    if active_only:
        q = q.where(Plan.active.is_(True))
    return Session.scalars(q.order_by(Plan.professional_type, Plan.rank)).all()


def _opt_int(value):
    value = (value or "").strip()
    if value == "":
        return None
    n = int(value)
    if n < 0:
        raise ValueError
    return n


def save_plan(actor, plan_id, form):
    """Modification d'un forfait par l'administration (création, activation, désactivation — §27.5)."""
    access.require(access.has_role(actor, "admin"), "Seul un administrateur modifie les forfaits.")
    plan = Session.get(Plan, plan_id or "")
    if plan is None:
        ptype, code = form.get("professional_type"), slugify(form.get("code") or "", "")[:14]
        if ptype not in PLAN_TYPES or not code:
            raise DomainError("Type et code de forfait requis.")
        if Session.scalar(select(Plan.id).where(Plan.professional_type == ptype, Plan.code == code)):
            raise DomainError("Ce forfait existe déjà.")
        plan = Plan(professional_type=ptype, code=code, rank=1, name=code)
        Session.add(plan)
    before = {"price": plan.price_per_item, "shops": plan.shop_limit, "active": plan.active}
    try:
        plan.name = (form.get("name") or plan.name).strip()[:40]
        plan.rank = int(form.get("rank") or plan.rank)
        plan.vehicle_limit_per_shop = _opt_int(form.get("vehicle_limit_per_shop"))
        plan.product_limit = _opt_int(form.get("product_limit"))
        plan.shop_limit = _opt_int(form.get("shop_limit"))
        plan.price_per_item = money(form.get("price_per_item") or 0)
    except (ValueError, TypeError):
        raise DomainError("Valeurs numériques invalides.")
    if not 1 <= plan.rank <= 6 or plan.price_per_item < 0 or any(
            x is not None and x < 0 for x in (plan.vehicle_limit_per_shop, plan.product_limit, plan.shop_limit)):
        raise DomainError("Rang de 1 à 6, prix et limites positifs attendus.")
    plan.active = form.get("active", "1") == "1"
    Session.flush()
    audit(actor, "plan.saved", "plan", plan.id, before=before,
          after={"price": plan.price_per_item, "shops": plan.shop_limit, "active": plan.active},
          reason=form.get("note", ""))
    return plan
