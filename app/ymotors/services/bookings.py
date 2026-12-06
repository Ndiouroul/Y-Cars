"""Disponibilités (§14) et réservations (§22) : véhicules à louer, chauffeurs, mécaniciens.

- aucun chevauchement incompatible : contrôle côté serveur sous verrou de la ressource (§22.2) ;
- les créneaux bloqués par le prestataire et les réservations actives (demandée, en attente, confirmée, en cours)
  occupent la ressource ;
- confirmation manuelle par défaut, ou automatique selon le paramètre ``bookings.confirmation`` (§39.4) ;
- une demande sans réponse expire (``request_ttl_hours``) ;
- les conditions et le tarif sont figés dans la réservation au moment de la demande ;
- aucun paiement n'est encaissé par la plateforme (§22.4) : à la fin d'une location, le montant est inscrit dans
  la comptabilité du professionnel.
"""
from datetime import datetime, timedelta
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from ..db import Session, lock_row
from ..models import AvailabilitySlot, Booking, BookingEvent, Profile, User, Vehicle
from ..utils import Conflict, DomainError, Forbidden, NotFound, money, utcnow
from . import access, settings as app_settings
from .common import audit, emit, next_number, notify

STATUS = {"requested": "Demandée", "pending_confirmation": "En attente de confirmation", "confirmed": "Confirmée",
          "in_progress": "En cours", "completed": "Terminée", "cancelled": "Annulée", "rejected": "Refusée",
          "expired": "Expirée"}
ACTIVE = ("requested", "pending_confirmation", "confirmed", "in_progress")
PROVIDER_TRANSITIONS = {"requested": {"confirmed", "rejected"}, "pending_confirmation": {"confirmed", "rejected"},
                        "confirmed": {"in_progress", "cancelled"}, "in_progress": {"completed"}}
CUSTOMER_TRANSITIONS = {"requested": {"cancelled"}, "pending_confirmation": {"cancelled"}, "confirmed": {"cancelled"}}


def _cfg():
    return app_settings.current()["bookings"]


def parse_dt(value, field):
    try:
        dt = datetime.fromisoformat(str(value or "").strip())
    except ValueError:
        raise DomainError(f"{field} invalide.")
    return dt.replace(tzinfo=None, second=0, microsecond=0)


def _resource(resource_type, resource_id):
    """Renvoie (prestataire, boutique, tarif/jour, conditions, libellé) — refuse les ressources non réservables."""
    if resource_type == "vehicle":
        v = Session.scalar(lock_row(select(Vehicle).where(Vehicle.id == (resource_id or ""))))
        if not v or v.status not in ("published", "rented") or v.commercial_mode not in ("rent", "both") or \
                v.owner.state != "active":
            raise NotFound("Véhicule à louer introuvable.")
        shop = next((l.shop for l in v.shop_links if l.shop.status == "active"), None)
        return v.owner, shop, v.rental_price or Decimal("0"), v.rental_conditions, v.name, v.rental_min_days or 1
    user = Session.scalar(lock_row(select(User).where(User.id == (resource_id or ""))))
    if not user or user.role not in ("driver", "mechanic") or user.state != "active" or not user.profile or \
            not user.profile.public:
        raise NotFound("Professionnel introuvable.")
    if user.profile.availability_status == "unavailable":
        raise Conflict("Ce professionnel est indisponible.")
    return user, None, Decimal("0"), "", user.display_name, 0


def overlaps(resource_type, resource_id, start, end, exclude_booking=None):
    q = select(Booking.id).where(Booking.resource_type == resource_type, Booking.resource_id == resource_id,
                                 Booking.status.in_(ACTIVE), Booking.start_at < end, Booking.end_at > start)
    if exclude_booking:
        q = q.where(Booking.id != exclude_booking)
    if Session.scalar(q.limit(1)):
        return "booking"
    if Session.scalar(select(AvailabilitySlot.id).where(
            AvailabilitySlot.resource_type == resource_type, AvailabilitySlot.resource_id == resource_id,
            AvailabilitySlot.status == "blocked", AvailabilitySlot.start_at < end,
            AvailabilitySlot.end_at > start).limit(1)):
        return "blocked"
    return None


def request(customer, resource_type, resource_id, form, idempotency_key=None):
    access.require_perm(customer, "bookings.request")
    if resource_type not in ("vehicle", "user"):
        raise DomainError("Type de réservation invalide.")
    if idempotency_key:
        prev = Session.scalar(select(Booking).where(Booking.idempotency_key == idempotency_key))
        if prev:
            if prev.customer_id != customer.id:
                raise Conflict("Clé d'idempotence déjà utilisée.")
            return prev
    start, end = parse_dt(form.get("start_at"), "Début"), parse_dt(form.get("end_at"), "Fin")
    if start < utcnow() - timedelta(minutes=5):
        raise DomainError("Le début est dans le passé.")
    if end <= start:
        raise DomainError("La fin doit suivre le début.")
    if (end - start).days > int(_cfg()["max_days"]):
        raise DomainError(f"Durée maximale : {_cfg()['max_days']} jours.")
    provider, shop, daily, conditions, label, min_days = _resource(resource_type, resource_id)
    if provider.id == customer.id:
        raise DomainError("Vous ne pouvez pas réserver votre propre offre.")
    days = max(1, -(-int((end - start).total_seconds()) // 86400))
    if min_days and days < min_days:
        raise DomainError(f"Durée minimale de location : {min_days} jour(s).")
    clash = overlaps(resource_type, resource_id, start, end)
    if clash:
        raise Conflict("Cette période n'est pas disponible." if clash == "blocked"
                       else "Une autre réservation occupe déjà cette période.")
    proposed = form.get("amount")
    amount = money(daily * days) if daily else (money(proposed) if proposed not in (None, "") else Decimal("0"))
    b = Booking(number=next_number("RES"), customer_id=customer.id, provider_id=provider.id,
                resource_type=resource_type, resource_id=resource_id, shop_id=getattr(shop, "id", None),
                start_at=start, end_at=end, amount=amount, conditions=conditions or "",
                message=(form.get("message") or "").strip()[:2000], idempotency_key=idempotency_key,
                expires_at=utcnow() + timedelta(hours=int(_cfg()["request_ttl_hours"])))
    try:
        with Session.begin_nested():
            Session.add(b)
            Session.flush()
    except IntegrityError:
        raise Conflict("Réservation déjà enregistrée.")
    _event(b, "", "requested", customer)
    if _cfg().get("confirmation") == "automatic":
        _transition(b, "confirmed", None, "Confirmation automatique")
    else:
        _transition(b, "pending_confirmation", None, "")
        notify(provider.id, "booking", f"Nouvelle demande de réservation {b.number}",
               f"{label} — du {start:%d/%m/%Y %H:%M} au {end:%d/%m/%Y %H:%M}", link=f"/reservations/{b.id}", email=True)
    emit("booking.requested", b.id, booking_id=b.id, resource_type=resource_type, resource_id=resource_id)
    return b


def _event(b, frm, to, actor, reason=""):
    Session.add(BookingEvent(booking_id=b.id, from_status=frm, to_status=to, actor_id=getattr(actor, "id", None),
                             reason=(reason or "")[:255]))


def _transition(b, to, actor, reason=""):
    frm = b.status
    b.status, b.status_reason = to, (reason or "")[:255]
    _event(b, frm, to, actor, reason)
    emit("booking.status.changed", b.id, booking_id=b.id, previous=frm, status=to)
    if b.resource_type == "vehicle" and to in ("in_progress", "completed", "cancelled"):
        v = Session.get(Vehicle, b.resource_id)
        if v and to == "in_progress" and v.status == "published":
            v.status = "rented"
        elif v and to in ("completed", "cancelled") and v.status == "rented" and not Session.scalar(
                select(Booking.id).where(Booking.resource_id == v.id, Booking.status == "in_progress",
                                         Booking.id != b.id)):
            v.status = "published"


def get_for(user, booking_id, lock=False):
    q = select(Booking).where(Booking.id == (booking_id or ""))
    b = Session.scalar(lock_row(q) if lock else q)
    if not b or user is None or user.id not in (b.customer_id, b.provider_id):
        raise NotFound("Réservation introuvable.")
    return b


def act(user, booking_id, to, reason=""):
    b = get_for(user, booking_id, lock=True)
    if b.expires_at and b.status in ("requested", "pending_confirmation") and b.expires_at < utcnow():
        _transition(b, "expired", None, "Sans réponse dans le délai")
        raise Conflict("Cette demande a expiré.")
    if user.id == b.provider_id:
        allowed = PROVIDER_TRANSITIONS.get(b.status, set())
    else:
        allowed = CUSTOMER_TRANSITIONS.get(b.status, set())
    if to not in allowed:
        raise Forbidden(f"Action impossible : {STATUS.get(b.status)} → {STATUS.get(to, to)}.")
    if to in ("rejected", "cancelled") and len((reason or "").strip()) < 3:
        raise DomainError("Motif obligatoire.")
    if to == "confirmed":
        # Re-vérification sous verrou : une autre demande a pu être confirmée entre-temps.
        if overlaps(b.resource_type, b.resource_id, b.start_at, b.end_at, exclude_booking=b.id) == "blocked":
            raise Conflict("La période a été bloquée entre-temps.")
        clash = Session.scalar(select(Booking.id).where(
            Booking.resource_type == b.resource_type, Booking.resource_id == b.resource_id, Booking.id != b.id,
            Booking.status.in_(("confirmed", "in_progress")), Booking.start_at < b.end_at, Booking.end_at > b.start_at))
        if clash:
            raise Conflict("Une réservation confirmée occupe déjà cette période.")
        b.expires_at = None
    _transition(b, to, user, reason)
    if to == "confirmed":
        # Les autres demandes en concurrence sur la même période sont refusées.
        for other in Session.scalars(select(Booking).where(
                Booking.resource_type == b.resource_type, Booking.resource_id == b.resource_id, Booking.id != b.id,
                Booking.status.in_(("requested", "pending_confirmation")), Booking.start_at < b.end_at,
                Booking.end_at > b.start_at)):
            _transition(other, "rejected", None, "Période attribuée à une autre réservation")
            notify(other.customer_id, "booking", f"Réservation {other.number} refusée", other.status_reason,
                   link=f"/reservations/{other.id}")
    if to == "completed" and b.amount > 0:
        from . import business
        provider = Session.get(User, b.provider_id)
        category = {"vehicle": "vehicle_rental"}.get(b.resource_type,
                                                    "driving_service" if provider.role == "driver" else "repair_service")
        business.record(provider, "sale", b.amount, "credit", f"Réservation {b.number}", category=category,
                        scope_id=b.shop_id, resource=("booking", b.id), reference=f"booking:{b.id}")
    other_party = b.customer_id if user.id == b.provider_id else b.provider_id
    notify(other_party, "booking", f"Réservation {b.number} : {STATUS[to].lower()}", reason,
           link=f"/reservations/{b.id}", email=to in ("confirmed", "rejected", "cancelled"))
    audit(user, f"booking.{to}", "booking", b.id, reason=reason)
    return b


def events(booking):
    return Session.scalars(select(BookingEvent).where(BookingEvent.booking_id == booking.id)
                           .order_by(BookingEvent.created_at)).all()


def of_customer(user):
    return Session.scalars(select(Booking).where(Booking.customer_id == user.id)
                           .order_by(Booking.start_at.desc()).limit(200)).all()


def of_provider(user, status=None):
    q = select(Booking).where(Booking.provider_id == user.id)
    if status:
        q = q.where(Booking.status == status)
    return Session.scalars(q.order_by(Booking.start_at.desc()).limit(300)).all()


def expire_stale():
    n = 0
    for b in Session.scalars(select(Booking).where(Booking.status.in_(("requested", "pending_confirmation")),
                                                   Booking.expires_at < utcnow())).all():
        _transition(b, "expired", None, "Sans réponse dans le délai")
        notify(b.customer_id, "booking", f"Réservation {b.number} expirée", "Le professionnel n'a pas répondu.",
               link=f"/reservations/{b.id}")
        n += 1
    return n


# ------------------------------------------------------------------ disponibilités (§14)
def _own_resource(user, resource_type, resource_id):
    if resource_type == "vehicle":
        v = Session.get(Vehicle, resource_id or "")
        access.owned(user, v)
        return v
    if resource_id != user.id or user.role not in ("driver", "mechanic"):
        raise NotFound("Ressource introuvable.")
    return user


def block(user, resource_type, resource_id, start_at, end_at, note=""):
    access.require_perm(user, "availability.manage" if resource_type == "user" else "vehicles.manage")
    _own_resource(user, resource_type, resource_id)
    start, end = parse_dt(start_at, "Début"), parse_dt(end_at, "Fin")
    if end <= start:
        raise DomainError("La fin doit suivre le début.")
    if Session.scalar(select(Booking.id).where(Booking.resource_type == resource_type,
                                               Booking.resource_id == resource_id,
                                               Booking.status.in_(("confirmed", "in_progress")),
                                               Booking.start_at < end, Booking.end_at > start)):
        raise Conflict("Une réservation confirmée existe sur cette période.")
    s = AvailabilitySlot(owner_user_id=user.id, resource_type=resource_type, resource_id=resource_id, start_at=start,
                         end_at=end, note=(note or "")[:160])
    Session.add(s)
    emit("availability.blocked", resource_id, resource_type=resource_type, start=start.isoformat(), end=end.isoformat())
    return s


def unblock(user, slot_id):
    s = access.owned(user, Session.get(AvailabilitySlot, slot_id or ""))
    Session.delete(s)


def slots(resource_type, resource_id, days=60):
    now = utcnow()
    blocked = Session.scalars(select(AvailabilitySlot).where(
        AvailabilitySlot.resource_type == resource_type, AvailabilitySlot.resource_id == resource_id,
        AvailabilitySlot.end_at > now, AvailabilitySlot.start_at < now + timedelta(days=days))
        .order_by(AvailabilitySlot.start_at)).all()
    busy = Session.scalars(select(Booking).where(
        Booking.resource_type == resource_type, Booking.resource_id == resource_id,
        Booking.status.in_(("confirmed", "in_progress")), Booking.end_at > now)
        .order_by(Booking.start_at)).all()
    return blocked, busy


def calendar(resource_type, resource_id, days=30):
    """Jours occupés (pour l'affichage public — sans identité des clients)."""
    blocked, busy = slots(resource_type, resource_id, days)
    out, start = [], utcnow().date()
    for i in range(days):
        d = start + timedelta(days=i)
        day_start = datetime.combine(d, datetime.min.time())
        day_end = day_start + timedelta(days=1)
        taken = any(x.start_at < day_end and x.end_at > day_start for x in list(blocked) + list(busy))
        out.append((d, taken))
    return out


def provider_profile(user_id):
    return Session.scalar(select(Profile).where(Profile.user_id == user_id))
