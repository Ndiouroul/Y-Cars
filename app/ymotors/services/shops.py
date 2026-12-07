"""Boutiques (§8) : création indépendante des produits, quota de boutiques du forfait, horaires, géolocalisation.

Cycle : draft → pending_validation → active (instantané public validé) ; une modification sensible crée une
version et repasse en validation sans retirer la version publique déjà approuvée ; suspended (administration),
closed (fermeture par le propriétaire — libère l'emplacement du forfait).
"""
import re
from datetime import datetime
from zoneinfo import ZoneInfo

from flask import current_app
from sqlalchemy import func, select

from ..db import Session
from ..models import Part, PartShop, Shop, Vehicle, VehicleShop
from ..utils import Conflict, DomainError, NotFound, clean_phone, slugify, utcnow
from . import access, subscriptions, validation
from .common import apply_territory, audit, emit, notify

STATUS = {"draft": "Brouillon", "pending_validation": "En validation", "active": "Active", "suspended": "Suspendue",
          "closed": "Fermée"}
DAYS = ["Lundi", "Mardi", "Mercredi", "Jeudi", "Vendredi", "Samedi", "Dimanche"]
TIME_RE = re.compile(r"^([01]\d|2[0-3]):[0-5]\d$")
KINDS = {"dealer": "Concession automobile", "parts_seller": "Pièces détachées"}


def parse_hours(text):
    """« 08:00-12:30, 14:00-19:00 » → [["08:00","12:30"],["14:00","19:00"]]."""
    ranges = []
    for part in (text or "").replace(";", ",").split(","):
        part = part.strip()
        if not part:
            continue
        bits = [b.strip() for b in part.split("-")]
        if len(bits) != 2 or not all(TIME_RE.match(b) for b in bits) or bits[0] == bits[1]:
            raise DomainError(f"Plage horaire invalide : « {part} » (format 08:00-18:00).")
        ranges.append(bits)
    if len(ranges) > 4:
        raise DomainError("Quatre plages au plus par jour.")
    return ranges


def format_hours(ranges):
    return ", ".join(f"{a}-{b}" for a, b in ranges or [])


def is_open(shop, now=None):
    tz = ZoneInfo(current_app.config.get("TIMEZONE", "Africa/Dakar"))
    now = now or datetime.now(tz)
    hm = now.strftime("%H:%M")
    for a, b in (shop.opening_hours or {}).get(str(now.weekday()), []):
        if (a <= hm < b) if a < b else (hm >= a or hm < b):
            return True
    return False


def _coord(value, lo, hi, field):
    if value in (None, ""):
        return None
    try:
        f = float(str(value).replace(",", "."))
    except ValueError:
        raise DomainError(f"{field} invalide.")
    if not lo <= f <= hi:
        raise DomainError(f"{field} hors limites.")
    return f


def mine(user, include_closed=False):
    q = select(Shop).where(Shop.owner_user_id == user.id)
    if not include_closed:
        q = q.where(Shop.status != "closed")
    return Session.scalars(q.order_by(Shop.created_at)).all()


def get_own(user, shop_id):
    return access.owned(user, Session.get(Shop, shop_id or ""))


def snapshot(shop):
    return {"name": shop.name, "description": shop.description, "address": shop.address, "district": shop.district,
            "city": shop.city, "region": shop.region, "country": shop.country, "lat": shop.lat, "lng": shop.lng,
            "phone": shop.phone, "opening_hours": shop.opening_hours, "images": list(shop.images or []),
            "kind": shop.kind}


def save(user, form, files=None, shop_id=None):
    access.require_perm(user, "shops.manage")
    if shop_id:
        shop = get_own(user, shop_id)
        if shop.status in ("closed", "suspended"):
            raise Conflict("Cette boutique ne peut pas être modifiée dans son état actuel.")
        before = snapshot(shop)
    else:
        subscriptions.check_shop_creation(user)
        shop = Shop(owner_user_id=user.id, kind=user.role, slug="")
        before = None
    shop.name = (form.get("name") or "").strip()[:120]
    if len(shop.name) < 2:
        raise DomainError("Nom de la boutique requis.")
    shop.description = (form.get("description") or "").strip()[:3000]
    for f, n in (("address", 255), ("district", 80), ("country", 60)):
        setattr(shop, f, (form.get(f) or "").strip()[:n])
    apply_territory(shop, form)
    if len(shop.address) < 8:
        raise DomainError("Adresse complète requise (quartier, rue, numéro, repère).")
    shop.country = shop.country or "Sénégal"
    shop.phone = clean_phone(form.get("phone"), required=True)
    shop.lat = _coord(form.get("lat"), -90, 90, "Latitude")
    shop.lng = _coord(form.get("lng"), -180, 180, "Longitude")
    hours = {}
    for d in range(7):
        if form.get(f"hours_{d}") is not None:
            r = parse_hours(form.get(f"hours_{d}"))
            if r:
                hours[str(d)] = r
    if any(form.get(f"hours_{d}") is not None for d in range(7)):
        shop.opening_hours = hours
    if not shop_id:
        base = slugify(f"{shop.name} {shop.city}", "boutique")[:70]
        slug, i = base, 2
        while Session.scalar(select(Shop.id).where(Shop.slug == slug)):
            slug, i = f"{base}-{i}", i + 1
        shop.slug = slug
        Session.add(shop)
        Session.flush()
        audit(user, "shop.created", "shop", shop.id, after={"name": shop.name})
        emit("shop.created", shop.id, shop_id=shop.id, owner_id=user.id)
    if files:
        from . import media
        for f in files.getlist("images") if hasattr(files, "getlist") else []:
            if f and f.filename:
                if len(shop.images or []) >= 8:
                    raise DomainError("Huit images au plus par boutique.")
                shop.images = list(shop.images or []) + [media.save(f, user, "shops", shop.id, min_size=(400, 300))]
    remove = form.getlist("remove_image") if hasattr(form, "getlist") else []
    if remove:
        shop.images = [k for k in shop.images or [] if k not in remove]
    after = snapshot(shop)
    if before is None:
        validation.record_version("shop", shop, user, after, operation="CREATE")
    elif after != before:
        validation.record_version("shop", shop, user, after, changed=[k for k in after if after[k] != before.get(k)])
    else:
        return shop
    if shop.status == "draft":
        shop.status = "pending_validation"
    validation.submit("shop", shop, user.id, "CREATE" if before is None else "UPDATE")
    if before is not None:
        audit(user, "shop.updated", "shop", shop.id, after={"version": shop.version})
    return shop


def set_status(shop, status, reason="", actor=None):
    if status not in STATUS:
        raise DomainError("Statut invalide.")
    previous = shop.status
    shop.status, shop.status_reason = status, (reason or "")[:255]
    if status == "closed":
        # Les produits restent intacts ; les liens vers cette boutique cessent d'être publics et libèrent l'emplacement.
        for link in Session.scalars(select(VehicleShop).where(VehicleShop.shop_id == shop.id)):
            subscriptions.release("vehicle", link.vehicle_id, "shop_closed", shop_id=shop.id, force=True)
    emit("shop.status.changed", shop.id, shop_id=shop.id, previous=previous, status=status)
    audit(actor, f"shop.{status}", "shop", shop.id, before={"status": previous}, after={"status": status}, reason=reason)
    return shop


def close(user, shop_id):
    shop = get_own(user, shop_id)
    if shop.status == "closed":
        raise Conflict("Boutique déjà fermée.")
    return set_status(shop, "closed", "Fermeture par le propriétaire", user)


def moderate(actor, shop_id, status, reason):
    """Administration (§27.4) : suspension, réactivation, vérification."""
    access.require(access.can_moderate(actor), "Action réservée à la modération.")
    shop = Session.get(Shop, shop_id or "")
    if not shop:
        raise NotFound("Boutique introuvable.")
    if status == "verified":
        shop.verified_at = utcnow()
        audit(actor, "shop.verified", "shop", shop.id, reason=reason)
        notify(shop.owner_user_id, "trust", f"Boutique vérifiée : {shop.name}", link=f"/pro/boutiques/{shop.id}")
        return shop
    if status not in ("suspended", "active"):
        raise DomainError("Statut invalide.")
    if len((reason or "").strip()) < 5:
        raise DomainError("Motif obligatoire.")
    if status == "active" and not shop.validated_version:
        raise Conflict("Cette boutique n'a jamais été validée.")
    set_status(shop, status, reason, actor)
    notify(shop.owner_user_id, "trust", f"Boutique {STATUS[status].lower()} : {shop.name}", reason, email=True)
    return shop


# ------------------------------------------------------------------ validation (§19)
def load(entity_id):
    return Session.get(Shop, entity_id)


def owner_link(shop):
    return f"/pro/boutiques/{shop.id}"


def validation_payload(shop):
    snap = snapshot(shop)
    return {"owner_type": shop.kind, "data": {k: v for k, v in snap.items() if k != "images"},
            "description": shop.description, "texts": [shop.name, shop.description, shop.address],
            "images": list(shop.images or []), "publication": {"kind": shop.kind}}


def local_checks(shop):
    findings = []
    if shop.lat is None or shop.lng is None:
        findings.append({"category": "MISSING_COORDINATES", "severity": "LOW",
                         "description": "Coordonnées géographiques absentes : la recherche par proximité l'ignorera."})
    if len(shop.description or "") < 30:
        findings.append({"category": "SHORT_DESCRIPTION", "severity": "LOW", "description": "Description très courte."})
    return findings


def on_decision(shop, decision, req):
    if decision == "approved":
        shop.public = {**snapshot(shop), "version": req.entity_version}
        if shop.status == "pending_validation":
            shop.status = "active"
            emit("shop.published", shop.id, shop_id=shop.id)
    elif shop.status == "pending_validation" and not shop.validated_version:
        shop.status = "draft"


# ------------------------------------------------------------------ lecture publique
def public_shop(slug):
    shop = Session.scalar(select(Shop).where(Shop.slug == (slug or "")))
    if not shop or shop.status != "active" or not shop.public or shop.owner.state != "active":
        raise NotFound("Boutique introuvable.")
    return shop


def products(shop, limit=60):
    vehicles = Session.scalars(select(Vehicle).where(Vehicle.status.in_(("published", "reserved", "rented")),
                                                     Vehicle.shop_links.any(VehicleShop.shop_id == shop.id))
                               .order_by(Vehicle.published_at.desc()).limit(limit)).all()
    parts = Session.scalars(select(Part).where(Part.status.in_(("published", "out_of_stock")),
                                               Part.shop_links.any(PartShop.shop_id == shop.id))
                            .order_by(Part.published_at.desc()).limit(limit)).all()
    return vehicles, parts


def counts_by_status():
    return dict(Session.execute(select(Shop.status, func.count()).group_by(Shop.status)).all())
