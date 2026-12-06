"""Demandes de service (§15) et devis / négociations (§25).

Diffusion (§15.2) : une demande n'est visible que des professionnels du rôle concerné (``REQUEST_AUDIENCE``)
dont la zone correspond (même région, ou même ville, ou rayon d'intervention déclaré couvrant la position).
Cycle : published → responses_received → negotiation → accepted → completed ; cancelled, expired, rejected.
Devis : draft → sent → accepted | rejected | expired | cancelled ; une contre-proposition crée une révision liée,
l'historique complet est conservé.
"""
from datetime import timedelta

from sqlalchemy import func, or_, select
from sqlalchemy.exc import IntegrityError

from ..db import Session, lock_row
from ..models import Profile, Quotation, QuotationEvent, ServiceRequest, ServiceResponse, Shop, User
from ..utils import Conflict, DomainError, Forbidden, NotFound, money, utcnow
from . import access, settings as app_settings
from .common import audit, emit, next_number, notify

TYPES = {"vehicle_rent": "Louer un véhicule", "vehicle_buy": "Acheter un véhicule", "part": "Trouver une pièce",
         "driver": "Trouver un chauffeur", "mechanic": "Trouver un mécanicien"}
STATUS = {"created": "Créée", "published": "Publiée", "responses_received": "Réponses reçues",
          "negotiation": "Négociation", "accepted": "Acceptée", "completed": "Terminée", "cancelled": "Annulée",
          "expired": "Expirée", "rejected": "Refusée"}
OPEN = ("published", "responses_received", "negotiation")
RESPONSE_KINDS = {"interested": "Accepte la demande", "declined": "Refuse", "info_requested": "Demande des informations",
                  "quoted": "Propose un tarif"}
QUOTE_STATUS = {"draft": "Brouillon", "sent": "Envoyé", "accepted": "Accepté", "rejected": "Refusé",
                "expired": "Expiré", "cancelled": "Annulé"}


def _cfg():
    return app_settings.current()["requests"]


def _dt(value, field):
    if not value:
        return None
    from .bookings import parse_dt
    return parse_dt(value, field)


def create(customer, form, idempotency_key=None):
    access.require_perm(customer, "requests.create")
    stype = form.get("service_type")
    if stype not in TYPES:
        raise DomainError("Type de demande invalide.")
    if idempotency_key:
        prev = Session.scalar(select(ServiceRequest).where(ServiceRequest.idempotency_key == idempotency_key))
        if prev:
            if prev.customer_id != customer.id:
                raise Conflict("Clé d'idempotence déjà utilisée.")
            return prev
    Session.scalar(lock_row(select(User).where(User.id == customer.id)))
    open_count = Session.scalar(select(func.count()).select_from(ServiceRequest).where(
        ServiceRequest.customer_id == customer.id, ServiceRequest.status.in_(OPEN))) or 0
    if open_count >= int(_cfg()["max_open_per_customer"]):
        raise Conflict("Trop de demandes ouvertes : clôturez-en avant d'en créer une nouvelle.")
    title = (form.get("title") or "").strip()[:160]
    if len(title) < 5:
        raise DomainError("Titre de la demande requis.")
    city, region = (form.get("city") or "").strip()[:80], (form.get("region") or "").strip()[:80]
    if not (city or region):
        raise DomainError("Indiquez au moins la ville ou la région.")
    criteria = {k: (form.get(k) or "").strip()[:80] for k in ("brand", "model", "year", "part_name", "reference",
                                                             "vehicle_type", "license", "specialization")
                if form.get(k)}
    budget_min = money(form.get("budget_min")) if form.get("budget_min") else None
    budget_max = money(form.get("budget_max")) if form.get("budget_max") else None
    if budget_min and budget_max and budget_max < budget_min:
        raise DomainError("Budget maximum inférieur au minimum.")
    start, end = _dt(form.get("start_at"), "Début"), _dt(form.get("end_at"), "Fin")
    if start and end and end <= start:
        raise DomainError("La fin doit suivre le début.")
    from .search import _coord
    r = ServiceRequest(number=next_number("DEM"), customer_id=customer.id, service_type=stype, title=title,
                       description=(form.get("description") or "").strip()[:4000], criteria=criteria, city=city,
                       region=region, lat=_coord(form.get("lat")), lng=_coord(form.get("lng")), start_at=start,
                       end_at=end, budget_min=budget_min, budget_max=budget_max, status="published",
                       expires_at=utcnow() + timedelta(days=int(_cfg()["ttl_days"])), idempotency_key=idempotency_key)
    try:
        with Session.begin_nested():
            Session.add(r)
            Session.flush()
    except IntegrityError:
        raise Conflict("Demande déjà enregistrée.")
    targets = audience_ids(r)
    for uid in targets[:300]:
        notify(uid, "request", f"Nouvelle demande : {title}", f"{TYPES[stype]} — {city or region}",
               link=f"/pro/demandes/{r.id}")
    emit("request.published", r.id, request_id=r.id, service_type=stype, audience=len(targets))
    audit(customer, "request.created", "service_request", r.id)
    return r


# ------------------------------------------------------------------ diffusion (§15.2)
def _matches_zone(user, r):
    from .search import haversine, norm
    zones = []
    if user.profile:
        zones.append((user.profile.city, user.profile.region, user.profile.lat, user.profile.lng,
                      user.profile.service_radius_km))
    for s in Session.scalars(select(Shop).where(Shop.owner_user_id == user.id, Shop.status == "active")):
        zones.append((s.city, s.region, s.lat, s.lng, 0))
    for city, region, lat, lng, radius in zones:
        if r.region and region and norm(r.region) == norm(region):
            return True
        if r.city and city and norm(r.city) == norm(city):
            return True
        d = haversine(r.lat, r.lng, lat, lng)
        if d is not None and d <= max(radius or 0, 30):
            return True
    return False


def check_audience(user, r):
    if not user or user.state != "active" or user.role != access.REQUEST_AUDIENCE.get(r.service_type) or \
            not _matches_zone(user, r):
        raise NotFound("Demande introuvable.")


def audience_ids(r):
    role = access.REQUEST_AUDIENCE[r.service_type]
    users = Session.scalars(select(User).join(Profile, Profile.user_id == User.id).where(
        User.role == role, User.state == "active",
        or_(func.lower(Profile.region) == (r.region or "-").lower(), func.lower(Profile.city) == (r.city or "-").lower(),
            User.id.in_(select(Shop.owner_user_id).where(Shop.status == "active",
                                                         or_(func.lower(Shop.region) == (r.region or "-").lower(),
                                                             func.lower(Shop.city) == (r.city or "-").lower())))))).all()
    return [u.id for u in users if u.id != r.customer_id]


def for_provider(user):
    """Demandes ouvertes diffusées à ce professionnel."""
    access.require_perm(user, "requests.respond")
    role_types = [t for t, role in access.REQUEST_AUDIENCE.items() if role == user.role]
    rows = Session.scalars(select(ServiceRequest).where(ServiceRequest.service_type.in_(role_types),
                                                        ServiceRequest.status.in_(OPEN),
                                                        ServiceRequest.customer_id != user.id)
                           .order_by(ServiceRequest.created_at.desc()).limit(300)).all()
    return [r for r in rows if _matches_zone(user, r)]


def get_for_provider(user, request_id):
    r = Session.get(ServiceRequest, request_id or "")
    if not r:
        raise NotFound("Demande introuvable.")
    if r.accepted_provider_id == user.id or Session.scalar(select(ServiceResponse.id).where(
            ServiceResponse.request_id == r.id, ServiceResponse.provider_id == user.id)):
        return r
    check_audience(user, r)
    if r.status not in OPEN:
        raise NotFound("Demande introuvable.")
    return r


def get_own(user, request_id):
    return access.owned(user, Session.get(ServiceRequest, request_id or ""), "customer_id")


def mine(user):
    return Session.scalars(select(ServiceRequest).where(ServiceRequest.customer_id == user.id)
                           .order_by(ServiceRequest.created_at.desc())).all()


def responses(r):
    return Session.scalars(select(ServiceResponse).where(ServiceResponse.request_id == r.id)
                           .order_by(ServiceResponse.created_at)).all()


# ------------------------------------------------------------------ réponses professionnelles
def respond(provider, request_id, kind, text="", price=None):
    access.require_perm(provider, "requests.respond")
    r = Session.scalar(lock_row(select(ServiceRequest).where(ServiceRequest.id == (request_id or ""))))
    if not r:
        raise NotFound("Demande introuvable.")
    check_audience(provider, r)
    if r.status not in OPEN:
        raise Conflict("Cette demande n'accepte plus de réponse.")
    if r.expires_at and r.expires_at < utcnow():
        r.status = "expired"
        raise Conflict("Cette demande a expiré.")
    if kind not in RESPONSE_KINDS:
        raise DomainError("Réponse invalide.")
    if kind in ("info_requested",) and len((text or "").strip()) < 5:
        raise DomainError("Précisez les informations demandées.")
    proposed = money(price) if price not in (None, "") else None
    if kind == "quoted" and not proposed:
        raise DomainError("Indiquez le tarif proposé.")
    resp = Session.scalar(select(ServiceResponse).where(ServiceResponse.request_id == r.id,
                                                        ServiceResponse.provider_id == provider.id))
    if resp is None:
        resp = ServiceResponse(request_id=r.id, provider_id=provider.id)
        Session.add(resp)
    resp.kind, resp.response_text, resp.proposed_price = kind, (text or "").strip()[:3000], proposed
    resp.status, resp.updated_at = "sent", utcnow()
    Session.flush()
    if kind != "declined":
        if r.status == "published":
            r.status = "responses_received"
        if kind == "quoted":
            q = create_quote(provider, {"subject": r.title, "description": resp.response_text, "amount": proposed,
                                        "conditions": ""}, customer_id=r.customer_id, request=r, send_now=True)
            r.status = "negotiation"
            emit("request.quoted", r.id, request_id=r.id, quotation_id=q.id)
        if resp.response_text:
            from . import messaging
            conv = messaging.start(provider, "request", r.id, resp.response_text)
            resp.conversation_id = resp.conversation_id or conv.id
        notify(r.customer_id, "request", f"Réponse à votre demande {r.number}",
               f"{provider.display_name} : {RESPONSE_KINDS[kind]}", link=f"/demandes/{r.id}", email=True)
    emit("request.responded", r.id, request_id=r.id, provider_id=provider.id, kind=kind)
    return resp


def accept_response(customer, request_id, response_id):
    r = Session.scalar(lock_row(select(ServiceRequest).where(ServiceRequest.id == (request_id or ""))))
    get_own(customer, request_id)
    if r.status not in OPEN:
        raise Conflict("Cette demande est close.")
    resp = Session.get(ServiceResponse, response_id or "")
    if not resp or resp.request_id != r.id or resp.kind == "declined":
        raise NotFound("Réponse introuvable.")
    resp.status = "accepted"
    for other in responses(r):
        if other.id != resp.id and other.status == "sent":
            other.status = "rejected"
            notify(other.provider_id, "request", f"Demande {r.number} attribuée à un autre professionnel")
    for q in Session.scalars(select(Quotation).where(Quotation.request_id == r.id, Quotation.status == "sent")):
        if q.provider_id != resp.provider_id:
            _quote_transition(q, "rejected", customer, "Autre proposition retenue")
    r.status, r.accepted_provider_id = "accepted", resp.provider_id
    notify(resp.provider_id, "request", f"Votre réponse à la demande {r.number} est acceptée",
           link=f"/pro/demandes/{r.id}", email=True)
    emit("request.accepted", r.id, request_id=r.id, provider_id=resp.provider_id)
    audit(customer, "request.accepted", "service_request", r.id)
    return r


def close(customer, request_id, status):
    r = get_own(customer, request_id)
    if status == "completed" and r.status != "accepted":
        raise Conflict("Seule une demande acceptée peut être terminée.")
    if status == "cancelled" and r.status not in OPEN + ("accepted",):
        raise Conflict("Cette demande est déjà close.")
    if status == "rejected" and r.status not in OPEN:
        raise Conflict("Cette demande est déjà close.")
    if status not in ("completed", "cancelled", "rejected"):
        raise DomainError("Statut invalide.")
    r.status = status
    for q in Session.scalars(select(Quotation).where(Quotation.request_id == r.id, Quotation.status == "sent")):
        _quote_transition(q, "cancelled", customer, "Demande close")
    emit("request.closed", r.id, request_id=r.id, status=status)
    return r


def expire_stale():
    n = 0
    for r in Session.scalars(select(ServiceRequest).where(ServiceRequest.status.in_(OPEN),
                                                          ServiceRequest.expires_at < utcnow())).all():
        r.status = "expired"
        notify(r.customer_id, "request", f"Demande {r.number} expirée", link=f"/demandes/{r.id}")
        n += 1
    for q in Session.scalars(select(Quotation).where(Quotation.status == "sent",
                                                     Quotation.valid_until < utcnow())).all():
        _quote_transition(q, "expired", None, "Durée de validité dépassée")
        n += 1
    return n


# ------------------------------------------------------------------ devis (§25)
def _quote_transition(q, to, actor, note=""):
    Session.add(QuotationEvent(quotation_id=q.id, from_status=q.status, to_status=to,
                               actor_id=getattr(actor, "id", None), note=(note or "")[:255]))
    q.status = to
    emit("quotation.status.changed", q.id, quotation_id=q.id, status=to)


def create_quote(provider, form, customer_id, request=None, send_now=False, previous=None):
    access.require_perm(provider, "requests.respond")
    customer = Session.get(User, customer_id or "")
    if not customer or customer.id == provider.id or customer.state != "active":
        raise NotFound("Destinataire introuvable.")
    amount = money(form.get("amount") or 0)
    if amount <= 0:
        raise DomainError("Montant positif attendu.")
    subject = (form.get("subject") or "").strip()[:160]
    if len(subject) < 3:
        raise DomainError("Objet requis.")
    try:
        days = int(form.get("valid_days") or _cfg()["quotation_default_days"])
    except ValueError:
        raise DomainError("Durée de validité invalide.")
    if not 1 <= days <= 90:
        raise DomainError("Durée de validité : 1 à 90 jours.")
    q = Quotation(number=next_number("DEV"), request_id=getattr(request, "id", None), provider_id=provider.id,
                  customer_id=customer.id, subject=subject, description=(form.get("description") or "").strip()[:4000],
                  amount=amount, valid_until=utcnow() + timedelta(days=days),
                  conditions=(form.get("conditions") or "").strip()[:3000],
                  revision=(previous.revision + 1) if previous else 1, previous_id=getattr(previous, "id", None))
    Session.add(q)
    Session.flush()
    Session.add(QuotationEvent(quotation_id=q.id, to_status="draft", actor_id=provider.id))
    if send_now:
        send_quote(provider, q.id)
    return q


def send_quote(provider, quote_id):
    q = access.owned(provider, Session.get(Quotation, quote_id or ""), "provider_id")
    if q.status != "draft":
        raise Conflict("Seul un brouillon s'envoie.")
    _quote_transition(q, "sent", provider)
    notify(q.customer_id, "quotation", f"Proposition {q.number} : {q.amount} FCFA", q.subject,
           link=f"/devis/{q.id}", email=True)
    return q


def get_quote(user, quote_id):
    q = Session.get(Quotation, quote_id or "")
    if not q or user is None or user.id not in (q.provider_id, q.customer_id) or \
            (user.id == q.customer_id and q.status == "draft"):
        raise NotFound("Devis introuvable.")
    return q


def answer_quote(customer, quote_id, action, note=""):
    q = Session.scalar(lock_row(select(Quotation).where(Quotation.id == (quote_id or ""))))
    if not q or q.customer_id != customer.id or q.status == "draft":
        raise NotFound("Devis introuvable.")
    if q.status != "sent":
        raise Conflict(f"Devis {QUOTE_STATUS[q.status].lower()}.")
    if q.valid_until < utcnow():
        _quote_transition(q, "expired", None, "Durée de validité dépassée")
        raise Conflict("Ce devis a expiré.")
    if action == "accept":
        _quote_transition(q, "accepted", customer, note)
        if q.request_id:
            r = Session.get(ServiceRequest, q.request_id)
            if r.status in OPEN:
                resp = Session.scalar(select(ServiceResponse).where(ServiceResponse.request_id == r.id,
                                                                    ServiceResponse.provider_id == q.provider_id))
                if resp:
                    accept_response(customer, r.id, resp.id)
    elif action == "reject":
        _quote_transition(q, "rejected", customer, note)
    elif action == "counter":
        # Contre-proposition du client : consignée dans l'historique, le professionnel peut réviser son devis.
        try:
            wanted = money(note)
        except Exception:  # noqa: BLE001
            raise DomainError("Montant de contre-proposition invalide.")
        if wanted <= 0:
            raise DomainError("Montant de contre-proposition invalide.")
        Session.add(QuotationEvent(quotation_id=q.id, from_status="sent", to_status="sent", actor_id=customer.id,
                                   note=f"Contre-proposition du client : {wanted} FCFA"))
        notify(q.provider_id, "quotation", f"Contre-proposition sur {q.number}", f"{wanted} FCFA",
               link=f"/devis/{q.id}")
        return q
    else:
        raise DomainError("Action inconnue.")
    notify(q.provider_id, "quotation", f"Devis {q.number} : {QUOTE_STATUS[q.status].lower()}", note,
           link=f"/devis/{q.id}", email=True)
    return q


def revise_quote(provider, quote_id, form):
    """Nouvelle révision (négociation) : l'ancienne est annulée, la nouvelle envoyée, l'historique conservé."""
    old = Session.scalar(lock_row(select(Quotation).where(Quotation.id == (quote_id or ""))))
    access.owned(provider, old, "provider_id")
    if old.status not in ("sent", "rejected", "expired"):
        raise Conflict("Ce devis ne se révise pas.")
    request = Session.get(ServiceRequest, old.request_id) if old.request_id else None
    if request and request.status not in OPEN:
        raise Conflict("La demande est close.")
    data = {"subject": form.get("subject") or old.subject, "description": form.get("description") or old.description,
            "amount": form.get("amount"), "conditions": form.get("conditions") or old.conditions,
            "valid_days": form.get("valid_days")}
    new = create_quote(provider, data, old.customer_id, request=request, previous=old)
    if old.status == "sent":
        _quote_transition(old, "cancelled", provider, f"Remplacé par {new.number}")
    send_quote(provider, new.id)
    if request:
        request.status = "negotiation"
    return new


def cancel_quote(provider, quote_id, note=""):
    q = access.owned(provider, Session.get(Quotation, quote_id or ""), "provider_id")
    if q.status not in ("draft", "sent"):
        raise Conflict("Ce devis ne s'annule plus.")
    _quote_transition(q, "cancelled", provider, note)
    return q


def quote_chain(q):
    chain, cur = [], q
    while cur is not None and len(chain) < 30:
        chain.append(cur)
        cur = Session.get(Quotation, cur.previous_id) if cur.previous_id else None
    return chain


def quote_events(q):
    ids = [x.id for x in quote_chain(q)]
    return Session.scalars(select(QuotationEvent).where(QuotationEvent.quotation_id.in_(ids))
                           .order_by(QuotationEvent.created_at)).all()


def quotes_for(user):
    return Session.scalars(select(Quotation).where(
        or_(Quotation.provider_id == user.id, (Quotation.customer_id == user.id) & (Quotation.status != "draft")))
        .order_by(Quotation.created_at.desc()).limit(300)).all()


__all__ = ["Forbidden"]
