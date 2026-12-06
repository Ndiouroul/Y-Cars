"""Pièces détachées (§10) : fiche indépendante des boutiques, compatibilités, 5 photos, stock par boutique.

Statuts (§10.6) : draft → pending_validation → approved → published ; out_of_stock (automatique quand aucune
boutique liée n'a de stock), unavailable (propriétaire), validation_failed, suspended (administration), archived.
Le stock n'est jamais globalisé : chaque lien pièce-boutique porte sa quantité, son seuil, sa disponibilité,
son prix éventuel et l'historique de ses mouvements (§8.5, §10.5, §14.3).
"""
from datetime import date

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError

from ..db import Session, lock_row
from ..models import Part, PartCompatibility, PartShop, Shop, StockMovement
from ..utils import Conflict, DomainError, NotFound, money, utcnow
from . import access, referentials, settings as app_settings, subscriptions, validation
from .common import audit, emit, notify

STATUS = {"draft": "Brouillon", "pending_validation": "En validation", "validation_failed": "Validation refusée",
          "approved": "Approuvée (à publier)", "published": "Publiée", "out_of_stock": "Rupture de stock",
          "unavailable": "Indisponible", "suspended": "Suspendue", "archived": "Archivée"}
CONDITIONS = {"new": "Neuf", "used": "Occasion"}
PUBLIC = ("published", "out_of_stock")
MOVEMENTS = {"in": "Entrée", "sale": "Vente", "adjustment": "Ajustement d'inventaire", "loss": "Perte / casse",
             "return": "Retour client"}
OWNER_TRANSITIONS = {"published": {"unavailable", "archived"}, "out_of_stock": {"unavailable", "archived"},
                     "unavailable": {"published", "archived"}, "approved": {"archived"}, "draft": {"archived"},
                     "validation_failed": {"archived"}, "pending_validation": {"archived"}}


def get_own(user, part_id, lock=False):
    q = select(Part).where(Part.id == (part_id or ""))
    return access.owned(user, Session.scalar(lock_row(q) if lock else q))


def mine(user, status=None):
    q = select(Part).where(Part.owner_user_id == user.id)
    if status:
        q = q.where(Part.status == status)
    return Session.scalars(q.order_by(Part.updated_at.desc())).all()


def _year(value, field):
    if value in (None, ""):
        return None
    try:
        y = int(value)
    except ValueError:
        raise DomainError(f"{field} invalide.")
    if not 1900 <= y <= date.today().year + 1:
        raise DomainError(f"{field} hors limites.")
    return y


def snapshot(p):
    return {"name": p.name, "category": p.category, "part_type": p.part_type, "brand": p.brand,
            "manufacturer_reference": p.manufacturer_reference, "description": p.description,
            "condition": p.condition, "price": str(p.price), "images": list(p.images or []),
            "compatibilities": [{"vehicle_type": c.vehicle_type, "brand": c.vehicle_brand, "model": c.vehicle_model,
                                 "year_from": c.year_from, "year_to": c.year_to, "engine": c.engine,
                                 "reference": c.reference} for c in p.compatibilities]}


def save(user, form, files=None, part_id=None):
    """Fiche, compatibilités et photos (une seule page). Renvoie (pièce, champs manquants)."""
    access.require_perm(user, "parts.manage")
    cfg = app_settings.current()["listings"]
    if part_id:
        p = get_own(user, part_id, lock=True)
        if p.status in ("suspended", "archived"):
            raise Conflict(f"Pièce {STATUS[p.status].lower()} : modification impossible.")
        before = snapshot(p)
    else:
        p = Part(owner_user_id=user.id, name="", status="draft")
        Session.add(p)
        before = None
    p.name = (form.get("name") or "").strip()[:160]
    p.category = form.get("category") or ""
    p.part_type = (form.get("part_type") or "").strip()[:80]
    p.brand = (form.get("brand") or "").strip()[:60]
    p.manufacturer_reference = (form.get("manufacturer_reference") or "").strip()[:80]
    p.description = (form.get("description") or "").strip()[:4000]
    p.condition = form.get("condition") if form.get("condition") in CONDITIONS else "new"
    price = (form.get("price") or "").replace(" ", "")
    p.price = money(price) if price else money(0)
    if p.price < 0:
        raise DomainError("Prix invalide.")
    Session.flush()
    # Compatibilités : lignes compat_<n>_*
    getlist = getattr(form, "getlist", None)
    if form.get("compat_rows") is not None:
        rows = []
        for n in range(int(form.get("compat_rows") or 0)):
            brand = (form.get(f"compat_{n}_brand") or "").strip()[:60]
            model = (form.get(f"compat_{n}_model") or "").strip()[:80]
            if not brand and not model:
                continue
            yf, yt = _year(form.get(f"compat_{n}_year_from"), "Année de début"), _year(form.get(f"compat_{n}_year_to"), "Année de fin")
            if yf and yt and yt < yf:
                raise DomainError(f"Compatibilité {brand} {model} : plage d'années inversée.")
            rows.append(PartCompatibility(part_id=p.id, vehicle_type=(form.get(f"compat_{n}_type") or "")[:30],
                                          vehicle_brand=brand, vehicle_model=model, year_from=yf, year_to=yt,
                                          engine=(form.get(f"compat_{n}_engine") or "").strip()[:60],
                                          reference=(form.get(f"compat_{n}_reference") or "").strip()[:80]))
        if len(rows) > 50:
            raise DomainError("Cinquante compatibilités au plus.")
        p.compatibilities.clear()
        Session.flush()
        p.compatibilities.extend(rows)
    # Photos (§10.3) : chargement, suppression, remplacement, principale — cinq au plus.
    images = [k for k in (p.images or []) if not (getlist and k in getlist("remove_image"))]
    from . import media
    size = (cfg["min_image_width"], cfg["min_image_height"])
    replace_key = form.get("replace_key")
    if files and replace_key in images and files.get("replacement") and files["replacement"].filename:
        images[images.index(replace_key)] = media.save(files["replacement"], user, "parts", p.id, min_size=size)
    for f in (files.getlist("images") if files and hasattr(files, "getlist") else []):
        if f and f.filename:
            if len(images) >= int(cfg["max_part_images"]):
                raise DomainError(f"{cfg['max_part_images']} photos au plus par pièce.")
            images.append(media.save(f, user, "parts", p.id, min_size=size))
    if form.get("primary") in images:
        images.remove(form["primary"])
        images.insert(0, form["primary"])
    p.images = images
    missing = []
    if len(p.name) < 3:
        missing.append("Nom de la pièce")
    if not referentials.mapping("part_category").get(p.category):
        missing.append("Catégorie")
    if not p.part_type:
        missing.append("Type de pièce")
    if len(p.description) < 20:
        missing.append("Description (20 caractères au moins)")
    if p.price <= 0:
        missing.append("Prix")
    if not p.images:
        missing.append("Au moins une photo")
    after = snapshot(p)
    if before is None:
        validation.record_version("part", p, user, after, operation="CREATE")
        audit(user, "part.created", "part", p.id)
        emit("part.created", p.id, part_id=p.id, owner_id=user.id)
    elif after != before:
        changed = [k for k in after if after[k] != before.get(k)]
        sensitive = validation.record_version("part", p, user, after, changed=changed)
        audit(user, "part.updated", "part", p.id, after={"version": p.version})
        if sensitive and not missing and p.status in ("approved", "validation_failed", "pending_validation",
                                                      "unavailable") + PUBLIC:
            if p.status in ("approved", "validation_failed"):
                p.status = "pending_validation"
            validation.submit("part", p, user.id, "UPDATE")
    return p, missing


def submit(user, part_id):
    p = get_own(user, part_id, lock=True)
    if p.status not in ("draft", "validation_failed"):
        raise Conflict("Cette pièce est déjà soumise.")
    if user.state != "active":
        raise DomainError("Complétez votre profil avant de soumettre une annonce.")
    _, missing = p, _missing(p)
    if missing:
        raise DomainError("Fiche incomplète : " + ", ".join(missing) + ".")
    p.status, p.status_reason = "pending_validation", ""
    req = validation.submit("part", p, user.id, "CREATE" if not p.validated_version else "UPDATE")
    audit(user, "part.submitted", "part", p.id, after={"version": p.version})
    return req


def _missing(p):
    out = []
    if len(p.name or "") < 3:
        out.append("Nom")
    if not p.category:
        out.append("Catégorie")
    if not p.part_type:
        out.append("Type")
    if len(p.description or "") < 20:
        out.append("Description")
    if (p.price or 0) <= 0:
        out.append("Prix")
    if not p.images:
        out.append("Photo")
    return out


# ------------------------------------------------------------------ boutiques et stock (§10.4, §10.5)
def set_shops(user, part_id, shop_ids):
    access.require_perm(user, "parts.manage")
    p = get_own(user, part_id, lock=True)
    wanted = []
    for sid in dict.fromkeys(shop_ids or []):
        shop = Session.get(Shop, sid)
        if not shop or shop.owner_user_id != user.id:
            raise NotFound("Boutique introuvable.")
        if shop.status in ("closed", "suspended"):
            raise Conflict(f"La boutique « {shop.name} » n'accepte pas de produit.")
        wanted.append(shop.id)
    current = {l.shop_id: l for l in p.shop_links}
    for sid, link in list(current.items()):
        if sid not in wanted:
            if link.stock_quantity:
                raise Conflict(f"Stock restant dans « {link.shop.name} » : sortez-le avant de retirer la boutique.")
            p.shop_links.remove(link)
    for sid in wanted:
        if sid not in current:
            p.shop_links.append(PartShop(part_id=p.id, shop_id=sid))
    Session.flush()
    _refresh_stock_status(p)
    audit(user, "part.shops", "part", p.id, after={"shops": ",".join(wanted)})
    return p


def update_link(user, part_id, shop_id, form):
    access.require_perm(user, "stock.manage")
    p = get_own(user, part_id)
    link = next((l for l in p.shop_links if l.shop_id == shop_id), None)
    if not link:
        raise NotFound("Lien boutique introuvable.")
    if form.get("price_override") is not None:
        po = (form.get("price_override") or "").replace(" ", "")
        link.price_override = money(po) if po else None
        if link.price_override is not None and link.price_override <= 0:
            raise DomainError("Prix en boutique invalide.")
    if form.get("alert_threshold") not in (None, ""):
        try:
            link.alert_threshold = max(0, int(form.get("alert_threshold")))
        except ValueError:
            raise DomainError("Seuil invalide.")
    if form.get("availability_status") in ("available", "unavailable"):
        link.availability_status = form["availability_status"]
    link.updated_at = utcnow()
    _refresh_stock_status(p)
    return link


def move_stock(user, part_id, shop_id, kind, quantity, reason="", unit_amount=None, method="cash", reference=None):
    """Mouvement de stock tracé et idempotent (référence). Une vente alimente la comptabilité du vendeur."""
    access.require_perm(user, "stock.manage")
    if kind not in MOVEMENTS:
        raise DomainError("Type de mouvement invalide.")
    try:
        qty = int(quantity)
    except (TypeError, ValueError):
        raise DomainError("Quantité entière attendue.")
    if qty == 0 or (kind != "adjustment" and qty < 0):
        raise DomainError("Quantité invalide.")
    if kind in ("loss", "adjustment") and len((reason or "").strip()) < 3:
        raise DomainError("Motif obligatoire pour une perte ou un ajustement.")
    p = get_own(user, part_id)
    link = Session.scalar(lock_row(select(PartShop).where(PartShop.part_id == p.id, PartShop.shop_id == shop_id)))
    if not link:
        raise NotFound("Cette pièce n'est pas liée à cette boutique.")
    delta = qty if kind in ("in", "return", "adjustment") else -qty
    if link.stock_quantity + delta < 0:
        raise Conflict(f"Stock insuffisant dans « {link.shop.name} » ({link.stock_quantity}).")
    if reference and Session.scalar(select(StockMovement.id).where(StockMovement.reference == reference)):
        return None  # rejeu
    link.stock_quantity += delta
    link.updated_at = utcnow()
    amount = money(unit_amount) if unit_amount not in (None, "") else None
    mv = StockMovement(part_shop_id=link.id, kind=kind, quantity=delta, balance_after=link.stock_quantity,
                       unit_amount=amount, reason=(reason or "")[:255], reference=reference, actor_id=user.id)
    try:
        with Session.begin_nested():
            Session.add(mv)
            Session.flush()
    except IntegrityError:
        return None
    if kind == "sale":
        from . import business
        price = amount if amount is not None else (link.price_override or p.price)
        business.record(user, "sale", money(price * qty), method, f"Vente {qty} × {p.name}", category="part_sale",
                        scope_id=shop_id, resource=("part", p.id), reference=f"psale:{mv.id}")
    elif kind == "in" and amount is not None:
        from . import business
        business.record(user, "purchase", money(amount * qty), method, f"Achat {qty} × {p.name}",
                        category="stock_purchase", scope_id=shop_id, resource=("part", p.id),
                        reference=f"pbuy:{mv.id}")
    if link.alert_threshold and link.stock_quantity <= link.alert_threshold:
        notify(user.id, "stock", f"Stock bas : {p.name}", f"{link.stock_quantity} restant(s) dans {link.shop.name}",
               link=f"/pro/pieces/{p.id}", dedup_key=f"lowstock:{link.id}:{link.stock_quantity}")
    _refresh_stock_status(p)
    emit("part.stock.moved", mv.id, part_id=p.id, shop_id=shop_id, kind=kind, quantity=delta,
         balance=link.stock_quantity)
    return mv


def movements(part):
    ids = [l.id for l in part.shop_links]
    return Session.scalars(select(StockMovement).where(StockMovement.part_shop_id.in_(ids or [""]))
                           .order_by(StockMovement.created_at.desc()).limit(200)).all()


def total_stock(p):
    return sum(l.stock_quantity for l in p.shop_links if l.availability_status == "available")


def _refresh_stock_status(p):
    if p.status == "published" and total_stock(p) <= 0:
        p.status = "out_of_stock"
        emit("part.status.changed", p.id, part_id=p.id, status="out_of_stock")
        from . import trust
        trust.notify_followers("part", p.id, f"{p.name} : rupture de stock")
    elif p.status == "out_of_stock" and total_stock(p) > 0:
        p.status = "published"
        emit("part.status.changed", p.id, part_id=p.id, status="published")
        from . import trust
        trust.notify_followers("part", p.id, f"{p.name} : de nouveau disponible")


# ------------------------------------------------------------------ publication et statuts
def active_shop_ids(p):
    return [l.shop_id for l in p.shop_links if l.shop.status == "active"]


def publish(user, p, system=False):
    if p.validated_version != p.version or p.validation_status != "approved":
        raise Conflict("La version actuelle n'est pas approuvée.")
    if not active_shop_ids(p):
        p.status, p.status_reason = "approved", "Associez une boutique active pour publier"
        raise DomainError(p.status_reason)
    try:
        subscriptions.consume(p.owner, "part", p.id, None, p.name)
    except subscriptions.QuotaExceeded as exc:
        p.status, p.status_reason = "approved", str(exc)
        raise
    p.public = {**snapshot(p), "version": p.version}
    p.status, p.status_reason = "published", ""
    p.published_at = p.published_at or utcnow()
    _refresh_stock_status(p)
    emit("part.published", p.id, part_id=p.id, owner_id=p.owner_user_id)
    if not system:
        audit(user, "part.published", "part", p.id)
    return p


def publish_by_owner(user, part_id):
    p = get_own(user, part_id, lock=True)
    if p.status not in ("approved", "unavailable"):
        raise Conflict("Seule une pièce approuvée ou indisponible se publie.")
    if p.status == "unavailable" and subscriptions.holds_slot("part", p.id):
        p.status = "published"
        _refresh_stock_status(p)
        return p
    return publish(user, p)


def set_status(p, status, reason="", system=False, actor=None):
    previous = p.status
    p.status, p.status_reason = status, (reason or "")[:255]
    reason_key = {"archived": "archived", "unavailable": "suspended_by_owner", "suspended": "suspended"}.get(status)
    if reason_key:
        subscriptions.release("part", p.id, reason_key)
    emit("part.status.changed", p.id, part_id=p.id, previous=previous, status=status)
    if not system:
        audit(actor, f"part.{status}", "part", p.id, before={"status": previous}, after={"status": status},
              reason=reason)
    return p


def change_status(user, part_id, status, reason=""):
    p = get_own(user, part_id, lock=True)
    if status not in OWNER_TRANSITIONS.get(p.status, set()):
        raise Conflict(f"Transition impossible : {STATUS.get(p.status)} → {STATUS.get(status)}.")
    if status == "published":
        return publish_by_owner(user, part_id)
    return set_status(p, status, reason, actor=user)


def moderate(actor, part_id, action, reason):
    access.require(access.can_moderate(actor), "Action réservée à la modération.")
    p = Session.scalar(lock_row(select(Part).where(Part.id == (part_id or ""))))
    if not p:
        raise NotFound("Pièce introuvable.")
    if len((reason or "").strip()) < 5:
        raise DomainError("Motif obligatoire.")
    if action == "suspend":
        if p.status in ("archived", "suspended"):
            raise Conflict("Déjà retirée.")
        set_status(p, "suspended", reason, actor=actor)
    elif action == "restore":
        if p.status != "suspended":
            raise Conflict("Cette pièce n'est pas suspendue.")
        p.status = "approved" if p.validation_status == "approved" else "draft"
        try:
            if p.status == "approved":
                publish(actor, p, system=True)
        except DomainError:
            pass
        audit(actor, "part.restored", "part", p.id, reason=reason)
    else:
        raise DomainError("Action inconnue.")
    notify(p.owner_user_id, "trust", f"Pièce {p.name} : {STATUS[p.status].lower()}", reason, email=True,
           link=f"/pro/pieces/{p.id}")
    return p


# ------------------------------------------------------------------ validation (§19)
def load(entity_id):
    return Session.get(Part, entity_id)


def owner_link(p):
    return f"/pro/pieces/{p.id}"


def validation_payload(p):
    snap = snapshot(p)
    cats = referentials.mapping("part_category")
    return {"owner_type": p.owner.role,
            "data": {**{k: v for k, v in snap.items() if k not in ("images", "description")},
                     "category_label": cats.get(p.category, p.category)},
            "description": p.description, "texts": [p.name, p.part_type, p.description],
            "images": list(p.images or []), "publication": {"shops": [l.shop_id for l in p.shop_links]}}


def local_checks(p):
    findings = []
    cats = referentials.mapping("part_category")
    label = cats.get(p.category, "").lower()
    words = set((p.name + " " + p.part_type + " " + p.description).lower().split())
    if label and not any(w[:5] in (p.name + p.part_type + p.description).lower() for w in label.split() if len(w) > 4) \
            and p.category not in ("interieur", "agricole", "poids_lourd", "moto"):
        findings.append({"category": "CATEGORY_NAME_MISMATCH", "severity": "LOW",
                         "description": f"Le nom et la description n'évoquent pas la catégorie « {cats[p.category]} »."})
    for c in p.compatibilities:
        if c.year_from and c.year_to and c.year_to < c.year_from:
            findings.append({"category": "INVALID_COMPATIBILITY", "severity": "HIGH",
                             "description": f"{c.vehicle_brand} {c.vehicle_model} : années inversées."})
    if p.condition == "new" and {"occasion", "usagé", "usage", "récupération"} & words:
        findings.append({"category": "CONDITION_CONTRADICTION", "severity": "HIGH",
                         "description": "Déclarée neuve mais décrite comme d'occasion."})
    if not p.compatibilities:
        findings.append({"category": "NO_COMPATIBILITY", "severity": "LOW",
                         "description": "Aucune compatibilité déclarée."})
    return findings


def on_decision(p, decision, req):
    if decision == "approved":
        if p.status in ("pending_validation", "approved"):
            p.status = "approved"
            try:
                publish(None, p, system=True)
            except DomainError as exc:
                notify(p.owner_user_id, "validation", f"{p.name} approuvée, publication en attente", str(exc),
                       link=owner_link(p))
        elif p.status in PUBLIC + ("unavailable",):
            old_price = (p.public or {}).get("price")
            p.public = {**snapshot(p), "version": p.version}
            emit("part.republished", p.id, part_id=p.id, version=p.version)
            if old_price is not None and old_price != p.public["price"]:
                # Alerte uniquement sur le prix validé et désormais public (§23).
                from . import trust
                trust.notify_followers("part", p.id, f"{p.public['name']} : nouveau prix {p.public['price']} FCFA")
    elif p.status == "pending_validation":
        p.status, p.status_reason = "validation_failed", req.decision_reason


# ------------------------------------------------------------------ lecture publique
def public_part(part_id):
    p = Session.get(Part, part_id or "")
    if not p or p.status not in PUBLIC or not p.public or p.owner.state != "active":
        raise NotFound("Pièce introuvable.")
    return p


def counts_by_status():
    return dict(Session.execute(select(Part.status, func.count()).group_by(Part.status)).all())
