"""Gestion locale hors connexion (readme_cons §5.1).

Un professionnel (vendeur de pièces au comptoir, concession, chauffeur ou mécanicien sur le terrain) continue
à travailler sur un appareil local (application desktop / mobile avec base SQLite) quand la connexion tombe :
- l'appareil est enregistré par la personne et reçoit un jeton propre (affiché une seule fois, stocké haché,
  révocable), éventuellement rattaché à une de ses boutiques ;
- il télécharge un instantané (boutiques, véhicules, pièces et stocks par boutique, réservations, demandes) ;
- il rejoue ses opérations par lots ; chaque opération porte une clé unique (jamais appliquée deux fois, même
  dans un autre lot) et repasse par les MÊMES services et contrôles que l'interface web.
  Les droits sont réévalués à chaque appel ; une opération refusée n'empêche pas les suivantes.
"""
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from ..db import Session
from ..models import Booking, LocalDevice, LocalOperation, Part, Shop, SyncBatch, User, Vehicle
from ..utils import Conflict, DomainError, Forbidden, NotFound, sha256, token, utcnow
from . import access
from .common import audit

MAX_OPS = 200
OPERATIONS = ("stock.movement", "part.shop_settings", "vehicle.status", "vehicle.sale", "booking.action",
              "availability.status", "availability.block", "business.record", "message.send", "request.respond")
MAX_DEVICES = 10


def register_device(user, name, shop_id=None):
    access.require_perm(user, "devices.manage")
    name = (name or "").strip()[:80]
    if len(name) < 2:
        raise DomainError("Nommez l'appareil.")
    if shop_id:
        shop = Session.get(Shop, shop_id)
        if not shop or shop.owner_user_id != user.id:
            raise NotFound("Boutique introuvable.")
    active = Session.scalars(select(LocalDevice).where(LocalDevice.user_id == user.id,
                                                       LocalDevice.status == "active")).all()
    if len(active) >= MAX_DEVICES:
        raise Conflict(f"{MAX_DEVICES} appareils actifs au plus : révoquez-en un.")
    raw = "ymd_" + token(32)
    dev = LocalDevice(user_id=user.id, shop_id=shop_id or None, name=name, token_hash=sha256(raw))
    Session.add(dev)
    Session.flush()
    audit(user, "device.registered", "local_device", dev.id, after={"name": name})
    return dev, raw  # jeton affiché une seule fois


def revoke_device(user, device_id):
    dev = access.owned(user, Session.get(LocalDevice, device_id or ""), "user_id")
    dev.status = "revoked"
    audit(user, "device.revoked", "local_device", dev.id)
    return dev


def devices(user):
    return Session.scalars(select(LocalDevice).where(LocalDevice.user_id == user.id)
                           .order_by(LocalDevice.created_at.desc())).all()


def authenticate(raw):
    dev = Session.scalar(select(LocalDevice).where(LocalDevice.token_hash == sha256(raw or "")))
    if not dev or dev.status != "active":
        raise Forbidden("Appareil non autorisé.")
    user = Session.get(User, dev.user_id)
    if not user or user.state != "active" or not access.can(user, "devices.manage"):
        raise Forbidden("Compte non opérationnel.")
    if dev.shop_id:
        shop = Session.get(Shop, dev.shop_id)
        if not shop or shop.owner_user_id != user.id or shop.status == "closed":
            raise Forbidden("Boutique de l'appareil indisponible.")
    return dev, user


def snapshot(dev, user):
    shops = [s for s in Session.scalars(select(Shop).where(Shop.owner_user_id == user.id, Shop.status != "closed"))
             if not dev.shop_id or s.id == dev.shop_id]
    shop_ids = {s.id for s in shops}
    out = {"generated_at": utcnow().isoformat(timespec="seconds") + "Z", "user": user.display_name,
           "role": user.role, "operations": list(OPERATIONS),
           "shops": [{"id": s.id, "name": s.name, "status": s.status, "city": s.city} for s in shops]}
    if user.role == "dealer":
        out["vehicles"] = [{"id": v.id, "name": v.name, "status": v.status, "mode": v.commercial_mode,
                            "sale_price": str(v.sale_price or ""), "rental_price": str(v.rental_price or ""),
                            "shops": [l.shop_id for l in v.shop_links]}
                           for v in Session.scalars(select(Vehicle).where(Vehicle.owner_user_id == user.id,
                                                                          Vehicle.status != "archived"))
                           if not dev.shop_id or any(l.shop_id in shop_ids for l in v.shop_links)]
    if user.role == "parts_seller":
        out["parts"] = [{"id": p.id, "name": p.name, "reference": p.manufacturer_reference, "status": p.status,
                         "price": str(p.price),
                         "stock": [{"shop_id": l.shop_id, "quantity": l.stock_quantity, "threshold": l.alert_threshold,
                                    "availability": l.availability_status,
                                    "price": str(l.price_override or p.price)}
                                   for l in p.shop_links if l.shop_id in shop_ids]}
                        for p in Session.scalars(select(Part).where(Part.owner_user_id == user.id,
                                                                    Part.status != "archived"))]
    out["bookings"] = [{"id": b.id, "number": b.number, "status": b.status, "start": b.start_at.isoformat(),
                        "end": b.end_at.isoformat(), "resource_type": b.resource_type, "resource_id": b.resource_id,
                        "amount": str(b.amount)}
                       for b in Session.scalars(select(Booking).where(
                           Booking.provider_id == user.id,
                           Booking.status.in_(("requested", "pending_confirmation", "confirmed", "in_progress"))))]
    if access.can(user, "requests.respond"):
        from . import requests as reqs
        out["requests"] = [{"id": r.id, "number": r.number, "type": r.service_type, "title": r.title,
                            "city": r.city, "region": r.region, "status": r.status} for r in reqs.for_provider(user)]
    if user.profile:
        out["availability"] = user.profile.availability_status
    return out


def sync(dev, user, batch_key, operations):
    if not batch_key or len(str(batch_key)) > 60:
        raise DomainError("Clé de lot invalide.")
    key = f"{dev.id}:{batch_key}"
    prev = Session.scalar(select(SyncBatch).where(SyncBatch.batch_key == key))
    if prev:
        return prev
    if not isinstance(operations, list) or len(operations) > MAX_OPS:
        raise DomainError(f"Un lot contient au plus {MAX_OPS} opérations.")
    applied, rejected = 0, []
    for i, op in enumerate(operations):
        op = op if isinstance(op, dict) else {}
        op_key = str(op.get("key") or "")[:40]
        if not op_key:
            rejected.append({"index": i, "error": "Clé d'opération manquante."})
            continue
        try:
            with Session.begin_nested():
                done = _apply(dev, user, op, f"{dev.id}:{op_key}")
            applied += int(done)
        except (DomainError, ValueError, TypeError) as exc:
            rejected.append({"index": i, "key": op_key, "error": str(exc)[:200]})
    batch = SyncBatch(device_id=dev.id, batch_key=key, received=len(operations), applied=applied, rejected=rejected)
    Session.add(batch)
    dev.last_sync_at = utcnow()
    return batch


def _shop_allowed(dev, shop_id):
    if dev.shop_id and shop_id and shop_id != dev.shop_id:
        raise Forbidden("Cet appareil est rattaché à une autre boutique.")


def _apply(dev, user, op, idem):
    """Rejoue une opération locale via les services métier. Une opération déjà appliquée est ignorée."""
    kind = op.get("op")
    if kind not in OPERATIONS:
        raise DomainError("Opération inconnue.")
    try:
        with Session.begin_nested():
            Session.add(LocalOperation(key=idem[:100], device_id=dev.id, operation=kind))
            Session.flush()
    except IntegrityError:
        return False
    ref = f"local:{idem}"[:100]
    if kind == "stock.movement":
        from . import parts
        _shop_allowed(dev, op.get("shop_id"))
        parts.move_stock(user, op.get("part_id"), op.get("shop_id"), op.get("kind"), op.get("quantity"),
                         op.get("reason", ""), op.get("unit_amount"), op.get("method") or "cash", reference=ref)
    elif kind == "part.shop_settings":
        from . import parts
        _shop_allowed(dev, op.get("shop_id"))
        parts.update_link(user, op.get("part_id"), op.get("shop_id"), {
            k: op.get(k) for k in ("price_override", "alert_threshold", "availability_status") if k in op})
    elif kind == "vehicle.status":
        from . import vehicles
        vehicles.change_status(user, op.get("vehicle_id"), op.get("status"), op.get("reason", ""))
    elif kind == "vehicle.sale":
        from . import vehicles
        _shop_allowed(dev, op.get("shop_id"))
        vehicles.record_sale(user, op.get("vehicle_id"), op.get("amount"), op.get("method") or "cash",
                             op.get("shop_id"))
    elif kind == "booking.action":
        from . import bookings
        b = Session.get(Booking, op.get("booking_id") or "")
        if b and op.get("expected_status") and b.status != op["expected_status"]:
            raise Conflict(f"La réservation est déjà « {bookings.STATUS.get(b.status)} » sur le serveur.")
        bookings.act(user, op.get("booking_id"), op.get("to"), op.get("reason", ""))
    elif kind == "availability.status":
        from . import profiles
        profiles.set_availability(user, op.get("status"))
    elif kind == "availability.block":
        from . import bookings
        bookings.block(user, op.get("resource_type"), op.get("resource_id"), op.get("start_at"), op.get("end_at"),
                       op.get("note", ""))
    elif kind == "business.record":
        from . import business
        _shop_allowed(dev, op.get("scope_id") if not str(op.get("scope_id") or "").startswith("user:") else None)
        business.record(user, op.get("kind"), op.get("amount"), op.get("method"), op.get("label"),
                        op.get("category") or "", op.get("scope_id") or dev.shop_id, reference=ref)
    elif kind == "message.send":
        from . import messaging
        messaging.send(user, op.get("conversation_id"), op.get("content"))
    elif kind == "request.respond":
        from . import requests as reqs
        reqs.respond(user, op.get("request_id"), op.get("kind"), op.get("text", ""), op.get("price"))
    return True
