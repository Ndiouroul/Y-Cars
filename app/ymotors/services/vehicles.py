"""Véhicules (§9) : quatre formulaires indépendants, versions, validation, quotas, boutiques, historique.

Formulaires (§9.3, §9.4) : general, technical, condition, photos. Chacun a son état (pending | in_progress |
validated), ses règles et peut être modifié séparément ; leur validation locale (champs obligatoires) n'est
jamais une approbation : celle-ci résulte de la validation intelligente puis de la décision de Y-Motors.

Statuts (§9.6) : draft → incomplete → pending_validation → approved → published ; reserved, sold, rented,
unavailable (propriétaire), validation_failed, suspended (administration), archived.
"""
from datetime import date

from sqlalchemy import func, select

from ..db import Session, lock_row
from ..models import Shop, Vehicle, VehicleHistory, VehicleShop
from ..utils import Conflict, DomainError, NotFound, money, utcnow
from . import access, referentials, settings as app_settings, subscriptions, validation
from .common import audit, emit, notify

SECTIONS = {"general": "Informations générales", "technical": "Caractéristiques techniques",
            "condition": "Kilométrage, état et autres informations", "photos": "Photos"}
SECTION_STATES = {"pending": "À compléter", "in_progress": "En cours", "validated": "Validé"}
STATUS = {"draft": "Brouillon", "incomplete": "Incomplet", "pending_validation": "En validation",
          "validation_failed": "Validation refusée", "approved": "Approuvé (à publier)", "published": "Publié",
          "reserved": "Réservé", "sold": "Vendu", "rented": "Loué", "unavailable": "Indisponible",
          "suspended": "Suspendu", "archived": "Archivé"}
MODES = {"sale": "Vente", "rent": "Location", "both": "Vente et location"}
PUBLIC = ("published", "reserved", "rented")
OWNER_TRANSITIONS = {
    "published": {"reserved", "sold", "rented", "unavailable", "archived"},
    "reserved": {"published", "sold", "unavailable", "archived"},
    "rented": {"published", "unavailable", "archived"},
    "unavailable": {"published", "archived"},
    "sold": {"archived"},
    "approved": {"archived"}, "draft": {"archived"}, "incomplete": {"archived"},
    "validation_failed": {"archived"}, "pending_validation": {"archived"},
}
RELEASE_REASON = {"sold": "sold", "archived": "archived", "unavailable": "suspended_by_owner"}


# ------------------------------------------------------------------ accès
def get_own(user, vehicle_id, lock=False):
    q = select(Vehicle).where(Vehicle.id == (vehicle_id or ""))
    v = Session.scalar(lock_row(q) if lock else q)
    return access.owned(user, v)


def mine(user, status=None):
    q = select(Vehicle).where(Vehicle.owner_user_id == user.id)
    if status:
        q = q.where(Vehicle.status == status)
    return Session.scalars(q.order_by(Vehicle.updated_at.desc())).all()


# ------------------------------------------------------------------ formulaires (§9.3)
def _int(value, field, lo, hi, required=False):
    if value in (None, ""):
        if required:
            raise DomainError(f"{field} requis.")
        return None
    try:
        n = int(str(value).replace(" ", ""))
    except ValueError:
        raise DomainError(f"{field} invalide.")
    if not lo <= n <= hi:
        raise DomainError(f"{field} hors limites ({lo} – {hi}).")
    return n


def _price(value, field):
    if value in (None, ""):
        return None
    p = money(str(value).replace(" ", ""))
    if p <= 0:
        raise DomainError(f"{field} : montant positif attendu.")
    return p


def _field_value(ftype, options, raw, label):
    if raw in (None, ""):
        return None
    if ftype == "int":
        return _int(raw, label, 0, 10_000_000)
    if ftype == "number":
        try:
            return round(float(str(raw).replace(",", ".")), 2)
        except ValueError:
            raise DomainError(f"{label} invalide.")
    if ftype == "select":
        if raw not in (options or []):
            raise DomainError(f"{label} : valeur non proposée.")
        return raw
    if ftype == "bool":
        return raw in ("1", "true", "on", "oui")
    return str(raw).strip()[:300]


def _general(v, form):
    year_now = date.today().year
    errors = []
    cat = form.get("category") or ""
    if not referentials.category(cat):
        errors.append("Type de véhicule")
    v.category = cat
    v.brand = (form.get("brand") or "").strip()[:60]
    v.model = (form.get("model") or "").strip()[:80]
    v.version_name = (form.get("version_name") or "").strip()[:80]
    v.manufacture_year = _int(form.get("manufacture_year"), "Année de fabrication", 1900, year_now + 1)
    v.registration_year = _int(form.get("registration_year"), "Année de mise en circulation", 1900, year_now + 1)
    if v.manufacture_year and v.registration_year and v.registration_year < v.manufacture_year:
        raise DomainError("La mise en circulation précède l'année de fabrication.")
    v.color = (form.get("color") or "").strip()[:40]
    v.body_type = (form.get("body_type") or "").strip()[:40]
    v.doors = _int(form.get("doors"), "Nombre de portes", 0, 9)
    v.seats = _int(form.get("seats"), "Nombre de places", 1, 120)
    v.description = (form.get("description") or "").strip()[:5000]
    mode = form.get("commercial_mode")
    if mode not in MODES:
        errors.append("Mode de commercialisation")
    v.commercial_mode = mode or "sale"
    v.sale_price = _price(form.get("sale_price"), "Prix de vente")
    v.rental_price = _price(form.get("rental_price"), "Tarif de location")
    v.rental_min_days = _int(form.get("rental_min_days"), "Durée minimale", 1, 365) or 1
    v.rental_conditions = (form.get("rental_conditions") or "").strip()[:2000]
    if not v.brand:
        errors.append("Marque")
    if not v.model:
        errors.append("Modèle")
    if not v.manufacture_year:
        errors.append("Année de fabrication")
    if len(v.description) < 30:
        errors.append("Description commerciale (30 caractères au moins)")
    if v.commercial_mode in ("sale", "both") and not v.sale_price:
        errors.append("Prix de vente")
    if v.commercial_mode in ("rent", "both") and not v.rental_price:
        errors.append("Tarif de location")
    return errors


def _technical(v, form):
    fields = referentials.category_fields(v.category, "technical")
    if not fields:
        return ["Choisissez d'abord le type de véhicule"]
    data = {}
    for code, label, ftype, options in fields:
        value = _field_value(ftype, options, form.get(f"tech_{code}"), label)
        if value not in (None, ""):
            data[code] = value
    v.technical = data
    v.fuel = data.get("fuel", "")
    v.transmission = data.get("gearbox", "")
    errors = []
    codes = [f[0] for f in fields]
    if "fuel" in codes and not data.get("fuel"):
        errors.append("Carburant / énergie")
    if "gearbox" in codes and not data.get("gearbox"):
        errors.append("Boîte de vitesses")
    if "power_hp" in codes and not data.get("power_hp") and not data.get("displacement_cc"):
        errors.append("Puissance ou cylindrée")
    return errors


def _condition(v, form):
    cat = referentials.category(v.category)
    if not cat:
        return ["Choisissez d'abord le type de véhicule"]
    unit = (cat.data or {}).get("usage_unit", "km")
    data = {}
    for code, label, ftype, options in referentials.category_fields(v.category, "condition"):
        value = _field_value(ftype, options, form.get(f"cond_{code}"), label)
        if value not in (None, ""):
            data[code] = value
    v.condition = data
    v.general_condition = data.get("general", "")
    errors = []
    if unit == "hours":
        v.operating_hours = _int(form.get("operating_hours"), "Heures de fonctionnement", 0, 200_000)
        v.mileage = _int(form.get("mileage"), "Kilométrage", 0, 3_000_000)
        if v.operating_hours is None:
            errors.append("Heures de fonctionnement")
    else:
        v.mileage = _int(form.get("mileage"), "Kilométrage", 0, 3_000_000)
        if v.mileage is None:
            errors.append("Kilométrage")
    if not v.general_condition:
        errors.append("État général")
    return errors


def _photos(v, form, files, user):
    cfg = app_settings.current()["listings"]
    images = list(v.images or [])
    remove = set(form.getlist("remove_image")) if hasattr(form, "getlist") else set()
    images = [k for k in images if k not in remove]
    from . import media
    replace_key = form.get("replace_key")
    if files and replace_key in images and files.get("replacement") and files["replacement"].filename:
        new = media.save(files["replacement"], user, "vehicles", v.id,
                         min_size=(cfg["min_image_width"], cfg["min_image_height"]))
        images[images.index(replace_key)] = new
    for f in (files.getlist("images") if files and hasattr(files, "getlist") else []):
        if f and f.filename:
            if len(images) >= int(cfg["max_vehicle_images"]):
                raise DomainError(f"{cfg['max_vehicle_images']} photos au plus.")
            images.append(media.save(f, user, "vehicles", v.id,
                                     min_size=(cfg["min_image_width"], cfg["min_image_height"])))
    order = [k for k in (form.get("order") or "").split(",") if k in images]
    if order:
        images = order + [k for k in images if k not in order]
    primary = form.get("primary")
    if primary in images:
        images.remove(primary)
        images.insert(0, primary)
    v.images = images
    return [] if images else ["Au moins une photo"]


HANDLERS = {"general": _general, "technical": _technical, "condition": _condition}


def snapshot(v):
    return {"category": v.category, "brand": v.brand, "model": v.model, "version_name": v.version_name,
            "manufacture_year": v.manufacture_year, "registration_year": v.registration_year, "color": v.color,
            "body_type": v.body_type, "doors": v.doors, "seats": v.seats, "description": v.description,
            "commercial_mode": v.commercial_mode, "sale_price": str(v.sale_price) if v.sale_price else None,
            "rental_price": str(v.rental_price) if v.rental_price else None, "rental_min_days": v.rental_min_days,
            "rental_conditions": v.rental_conditions, "technical": dict(v.technical or {}),
            "condition": dict(v.condition or {}), "mileage": v.mileage, "operating_hours": v.operating_hours,
            "images": list(v.images or []), "fuel": v.fuel, "transmission": v.transmission,
            "general_condition": v.general_condition}


def save_section(user, section, form, files=None, vehicle_id=None):
    """Enregistre et valide localement un formulaire. Renvoie (véhicule, erreurs)."""
    access.require_perm(user, "vehicles.manage")
    if section not in SECTIONS:
        raise DomainError("Formulaire inconnu.")
    if vehicle_id:
        v = get_own(user, vehicle_id, lock=True)
        if v.status in ("suspended", "archived", "sold"):
            raise Conflict(f"Véhicule {STATUS[v.status].lower()} : modification impossible.")
        before = snapshot(v)
    else:
        if section != "general":
            raise DomainError("Commencez par les informations générales.")
        v = Vehicle(owner_user_id=user.id, status="draft", sections={s: "pending" for s in SECTIONS})
        Session.add(v)
        Session.flush()
        before = None
    if section == "photos":
        errors = _photos(v, form, files, user)
    else:
        errors = HANDLERS[section](v, form)
    sections = dict(v.sections or {s: "pending" for s in SECTIONS})
    sections[section] = "in_progress" if errors else "validated"
    if section == "general" and before and before["category"] != v.category:
        # Changement de catégorie : les champs conditionnels doivent être revus.
        for s in ("technical", "condition"):
            if sections.get(s) == "validated":
                sections[s] = "in_progress"
    v.sections = sections
    after = snapshot(v)
    if before is None:
        validation.record_version("vehicle", v, user, after, operation="CREATE")
        audit(user, "vehicle.created", "vehicle", v.id)
        emit("vehicle.created", v.id, vehicle_id=v.id, owner_id=user.id)
    elif after != before:
        changed = [k for k in after if after[k] != before.get(k)]
        sensitive = validation.record_version("vehicle", v, user, after, changed=changed)
        audit(user, "vehicle.updated", "vehicle", v.id, after={"section": section, "version": v.version})
        _after_change(user, v, sensitive)
    _refresh_completeness(v)
    return v, errors


def all_validated(v):
    return all((v.sections or {}).get(s) == "validated" for s in SECTIONS)


def _refresh_completeness(v):
    """Brouillon : jamais soumis. Incomplet : une annonce déjà soumise dont un formulaire n'est plus valide ;
    redevient soumissible dès que les quatre formulaires sont à nouveau validés."""
    if v.status == "incomplete" and all_validated(v):
        v.status = "draft" if not v.validated_version else "incomplete"


def _after_change(user, v, sensitive):
    """Une modification sensible d'une annonce déjà soumise relance la validation de la nouvelle version."""
    if v.status in ("pending_validation", "approved", "validation_failed") + PUBLIC + ("unavailable",):
        if not all_validated(v):
            if v.status in ("pending_validation", "approved", "validation_failed"):
                v.status = "incomplete"
            return
        if sensitive:
            if v.status in ("approved", "validation_failed"):
                v.status = "pending_validation"
            validation.submit("vehicle", v, user.id, "UPDATE")


def submit(user, vehicle_id):
    """Soumission de la version complète à la validation intelligente (§19.3)."""
    v = get_own(user, vehicle_id, lock=True)
    if not all_validated(v):
        missing = [SECTIONS[s] for s in SECTIONS if (v.sections or {}).get(s) != "validated"]
        raise DomainError("Formulaires à compléter : " + ", ".join(missing) + ".")
    if v.status not in ("draft", "incomplete", "validation_failed"):
        raise Conflict("Ce véhicule est déjà soumis.")
    if v.status == "incomplete" and v.validated_version:
        v.status = "pending_validation"
    if user.state != "active":
        raise DomainError("Complétez votre profil avant de soumettre une annonce.")
    v.status, v.status_reason = "pending_validation", ""
    req = validation.submit("vehicle", v, user.id, "CREATE" if not v.validated_version else "UPDATE")
    audit(user, "vehicle.submitted", "vehicle", v.id, after={"version": v.version})
    return req


# ------------------------------------------------------------------ boutiques (§8.4, §8.5)
def set_shops(user, vehicle_id, shop_ids, overrides=None):
    access.require_perm(user, "vehicles.manage")
    v = get_own(user, vehicle_id, lock=True)
    wanted = []
    for sid in dict.fromkeys(shop_ids or []):
        shop = Session.get(Shop, sid)
        if not shop or shop.owner_user_id != user.id:
            raise NotFound("Boutique introuvable.")  # §10.4 : la boutique doit appartenir au vendeur
        if shop.status in ("closed", "suspended"):
            raise Conflict(f"La boutique « {shop.name} » n'accepte pas de produit.")
        wanted.append(shop.id)
    current = {l.shop_id: l for l in v.shop_links}
    added = [sid for sid in wanted if sid not in current]
    for sid, link in list(current.items()):
        if sid not in wanted:
            v.shop_links.remove(link)
            subscriptions.release("vehicle", v.id, "unlinked", shop_id=sid, force=True)
    for sid in added:
        v.shop_links.append(VehicleShop(vehicle_id=v.id, shop_id=sid))
    Session.flush()
    for link in v.shop_links:
        o = (overrides or {}).get(link.shop_id)
        if o is not None:
            link.price_override = _price(o, "Prix en boutique") if o != "" else None
    if v.status in PUBLIC and added:
        subscriptions.consume(user, "vehicle", v.id, added, v.name)
    audit(user, "vehicle.shops", "vehicle", v.id, after={"shops": ",".join(wanted)})
    return v


def set_shop_availability(user, vehicle_id, shop_id, status):
    v = get_own(user, vehicle_id)
    link = next((l for l in v.shop_links if l.shop_id == shop_id), None)
    if not link:
        raise NotFound("Lien boutique introuvable.")
    if status not in ("available", "reserved", "sold", "unavailable"):
        raise DomainError("Disponibilité invalide.")
    link.availability_status = status
    emit("vehicle.shop_availability", v.id, vehicle_id=v.id, shop_id=shop_id, status=status)
    return link


def active_shop_ids(v):
    return [l.shop_id for l in v.shop_links if l.shop.status == "active"]


# ------------------------------------------------------------------ publication et statuts
def publish(user, v, system=False):
    """Publication après approbation : boutique active et quota contrôlés (§11.1)."""
    if v.validated_version != v.version or v.validation_status != "approved":
        raise Conflict("La version actuelle n'est pas approuvée.")
    shops = active_shop_ids(v)
    if not shops:
        v.status, v.status_reason = "approved", "Associez une boutique active pour publier"
        raise DomainError(v.status_reason)
    owner = v.owner
    try:
        subscriptions.consume(owner, "vehicle", v.id, shops, v.name)
    except subscriptions.QuotaExceeded as exc:
        v.status, v.status_reason = "approved", str(exc)
        raise
    v.public = {**snapshot(v), "version": v.version}
    first = v.published_at is None
    v.status, v.status_reason = "published", ""
    v.availability_status = "available"
    v.published_at = v.published_at or utcnow()
    emit("vehicle.published", v.id, vehicle_id=v.id, owner_id=v.owner_user_id, first=first)
    if not system:
        audit(user, "vehicle.published", "vehicle", v.id)
    return v


def publish_by_owner(user, vehicle_id):
    v = get_own(user, vehicle_id, lock=True)
    if v.status not in ("approved", "unavailable"):
        raise Conflict("Seul un véhicule approuvé ou indisponible se publie.")
    return publish(user, v)


def set_status(v, status, reason="", system=False, actor=None):
    previous = v.status
    v.status, v.status_reason = status, (reason or "")[:255]
    if status in ("reserved", "sold", "unavailable", "published"):
        v.availability_status = {"published": "available"}.get(status, status)
    if status in RELEASE_REASON:
        subscriptions.release("vehicle", v.id, RELEASE_REASON[status])
    if status == "suspended":
        subscriptions.release("vehicle", v.id, "suspended")
    emit("vehicle.status.changed", v.id, vehicle_id=v.id, previous=previous, status=status, reason=reason)
    from . import trust
    trust.notify_followers("vehicle", v.id, f"{v.name} : {STATUS[status].lower()}")
    if not system:
        audit(actor, f"vehicle.{status}", "vehicle", v.id, before={"status": previous}, after={"status": status},
              reason=reason)
    return v


def change_status(user, vehicle_id, status, reason=""):
    v = get_own(user, vehicle_id, lock=True)
    if status not in OWNER_TRANSITIONS.get(v.status, set()):
        raise Conflict(f"Transition impossible : {STATUS.get(v.status)} → {STATUS.get(status)}.")
    if status == "published":
        if not subscriptions.holds_slot("vehicle", v.id):
            return publish(user, v)
        v.status, v.availability_status = "published", "available"
        emit("vehicle.status.changed", v.id, vehicle_id=v.id, previous="", status="published")
        return v
    if status == "rented" and v.commercial_mode == "sale":
        raise DomainError("Ce véhicule n'est pas proposé à la location.")
    set_status(v, status, reason, actor=user)
    return v


def record_sale(user, vehicle_id, amount, method, shop_id=None):
    """Vente déclarée par le concessionnaire : statut « vendu » et écriture dans sa comptabilité."""
    v = get_own(user, vehicle_id, lock=True)
    if v.status not in ("published", "reserved"):
        raise Conflict("Seul un véhicule publié ou réservé se vend.")
    from . import business
    business.record(user, "sale", amount, method, f"Vente {v.name}", category="vehicle_sale",
                    scope_id=shop_id or (active_shop_ids(v) or [None])[0], resource=("vehicle", v.id),
                    reference=f"vsale:{v.id}:{v.version}")
    set_status(v, "sold", "Vente enregistrée", actor=user)
    return v


def moderate(actor, vehicle_id, action, reason):
    """Administration (§27.3) : suspension ou réactivation motivée."""
    access.require(access.can_moderate(actor), "Action réservée à la modération.")
    v = Session.scalar(lock_row(select(Vehicle).where(Vehicle.id == (vehicle_id or ""))))
    if not v:
        raise NotFound("Véhicule introuvable.")
    if len((reason or "").strip()) < 5:
        raise DomainError("Motif obligatoire.")
    if action == "suspend":
        if v.status in ("archived", "suspended"):
            raise Conflict("Déjà retiré.")
        set_status(v, "suspended", reason, actor=actor)
    elif action == "restore":
        if v.status != "suspended":
            raise Conflict("Ce véhicule n'est pas suspendu.")
        v.status = "approved" if v.validation_status == "approved" else "incomplete"
        try:
            if v.status == "approved":
                publish(actor, v, system=True)
        except DomainError:
            pass
        audit(actor, "vehicle.restored", "vehicle", v.id, reason=reason)
    else:
        raise DomainError("Action inconnue.")
    notify(v.owner_user_id, "trust", f"Annonce {v.name} : {STATUS[v.status].lower()}", reason, email=True,
           link=f"/pro/vehicules/{v.id}")
    return v


# ------------------------------------------------------------------ validation (§19)
def load(entity_id):
    return Session.get(Vehicle, entity_id)


def owner_link(v):
    return f"/pro/vehicules/{v.id}"


def validation_payload(v):
    snap = snapshot(v)
    cat = referentials.category(v.category)
    return {"owner_type": v.owner.role,
            "data": {**{k: val for k, val in snap.items() if k not in ("images", "description")},
                     "category_label": cat.name if cat else v.category,
                     "usage_unit": (cat.data or {}).get("usage_unit") if cat else "km"},
            "description": v.description, "texts": [v.name, v.description, v.rental_conditions],
            "images": list(v.images or []),
            "publication": {"mode": v.commercial_mode, "shops": [l.shop_id for l in v.shop_links]}}


def local_checks(v):
    findings, year = [], date.today().year
    models = referentials.models_by_brand()
    brand_codes = {e.name.lower(): e.code for e in referentials.entries("brand")}
    code = brand_codes.get((v.brand or "").lower())
    if code and models.get(code) and (v.model or "").lower() not in {m.lower() for m in models[code]}:
        findings.append({"category": "UNKNOWN_MODEL_FOR_BRAND", "severity": "LOW",
                         "description": f"Modèle « {v.model} » absent du référentiel {v.brand}."})
    if v.manufacture_year and v.manufacture_year > year:
        findings.append({"category": "FUTURE_YEAR", "severity": "CRITICAL", "description": "Année de fabrication future."})
    if v.mileage and v.manufacture_year and v.manufacture_year >= year - 1 and v.mileage > 150_000:
        findings.append({"category": "MILEAGE_AGE_MISMATCH", "severity": "MEDIUM",
                         "description": "Kilométrage élevé pour un véhicule récent."})
    if v.general_condition == "neuf" and (v.mileage or 0) > 1000:
        findings.append({"category": "CONDITION_CONTRADICTION", "severity": "HIGH",
                         "description": "Déclaré neuf avec un kilométrage significatif."})
    if v.sale_price and v.sale_price < 50_000:
        findings.append({"category": "IMPLAUSIBLE_PRICE", "severity": "MEDIUM", "description": "Prix de vente anormalement bas."})
    if v.rental_price and v.sale_price and v.rental_price > v.sale_price:
        findings.append({"category": "PRICE_CONTRADICTION", "severity": "HIGH",
                         "description": "Tarif journalier de location supérieur au prix de vente."})
    desc = (v.description or "").lower()
    for other in brand_codes:
        if other != (v.brand or "").lower() and len(other) > 3 and f" {other} " in f" {desc} " and \
                (v.brand or "").lower() not in desc:
            findings.append({"category": "BRAND_DESCRIPTION_MISMATCH", "severity": "MEDIUM",
                             "description": f"La description évoque « {other} » et non {v.brand}."})
            break
    if not v.images:
        findings.append({"category": "MISSING_IMAGES", "severity": "HIGH", "description": "Aucune photo."})
    return findings


def on_decision(v, decision, req):
    if decision == "approved":
        if v.status in ("pending_validation", "approved"):
            v.status = "approved"
            try:
                publish(None, v, system=True)
            except DomainError as exc:
                notify(v.owner_user_id, "validation", f"{v.name} approuvé, publication en attente", str(exc),
                       link=owner_link(v))
        elif v.status in PUBLIC + ("unavailable",):
            old_prices = ((v.public or {}).get("sale_price"), (v.public or {}).get("rental_price"))
            v.public = {**snapshot(v), "version": v.version}  # nouvelle version publiée
            emit("vehicle.republished", v.id, vehicle_id=v.id, version=v.version)
            if v.public.get("version") and old_prices != (v.public["sale_price"], v.public["rental_price"]):
                from . import trust
                price = v.public["sale_price"] or v.public["rental_price"]
                trust.notify_followers("vehicle", v.id, f"{v.name} : nouveau prix {price} FCFA")
    elif v.status == "pending_validation":
        v.status = "validation_failed"
        v.status_reason = req.decision_reason


# ------------------------------------------------------------------ historique (§24)
HISTORY_KINDS = {"mileage": "Kilométrage relevé", "maintenance": "Entretien", "repair": "Réparation",
                 "owner_change": "Changement de propriétaire", "listing": "Annonce antérieure",
                 "document": "Document"}


def add_history(user, vehicle_id, form, files=None):
    v = get_own(user, vehicle_id)
    kind = form.get("kind")
    if kind not in HISTORY_KINDS:
        raise DomainError("Type d'événement invalide.")
    try:
        d = date.fromisoformat(form.get("event_date") or "")
    except ValueError:
        raise DomainError("Date invalide.")
    if d > date.today():
        raise DomainError("Date dans le futur.")
    h = VehicleHistory(vehicle_id=v.id, kind=kind, event_date=d, description=(form.get("description") or "").strip()[:2000],
                       mileage=_int(form.get("mileage"), "Kilométrage", 0, 3_000_000), source="declared",
                       created_by_id=user.id)
    if files and files.get("document") and files["document"].filename:
        from . import media
        h.document_key = media.save(files["document"], user, "history", v.id, kind="document")
    Session.add(h)
    audit(user, "vehicle.history_added", "vehicle", v.id, after={"kind": kind})
    return h


def verify_history(actor, history_id):
    access.require(access.can_moderate(actor), "Vérification réservée à la modération.")
    h = Session.get(VehicleHistory, history_id or "")
    if not h:
        raise NotFound("Événement introuvable.")
    h.source, h.verified_by_id = "verified", actor.id
    audit(actor, "vehicle.history_verified", "vehicle_history", h.id)
    return h


def history(vehicle_id):
    return Session.scalars(select(VehicleHistory).where(VehicleHistory.vehicle_id == vehicle_id)
                           .order_by(VehicleHistory.event_date.desc())).all()


# ------------------------------------------------------------------ lecture publique
def public_vehicle(vehicle_id):
    v = Session.get(Vehicle, vehicle_id or "")
    if not v or v.status not in PUBLIC or not v.public or v.owner.state != "active":
        raise NotFound("Annonce introuvable.")
    return v


def counts_by_status():
    return dict(Session.execute(select(Vehicle.status, func.count()).group_by(Vehicle.status)).all())
