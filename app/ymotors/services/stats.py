"""Statistiques (§26, §28) : par professionnel (vues, contacts, réservations, demandes, ventes) et plateforme.

Les compteurs quotidiens sont incrémentés atomiquement (aucune perte en concurrence). Les identités des
visiteurs ne sont jamais conservées dans les statistiques.
"""
from collections import defaultdict
from datetime import timedelta

from sqlalchemy import func, select, update
from sqlalchemy.exc import IntegrityError

from ..db import Session
from ..models import (Booking, BusinessEntry, DailyStat, Part, Payment, PublicationCharge, Quotation, Report,
                      ServiceRequest, ServiceResponse, Shop, Subscription, User, ValidationRequest, Vehicle)
from ..utils import money, utcnow

METRICS = {"vehicle_view": "Vues des véhicules", "part_view": "Vues des pièces", "shop_view": "Vues des boutiques",
           "profile_view": "Vues du profil", "contact": "Prises de contact", "favorite": "Ajouts en favori",
           "booking_request": "Demandes de réservation"}


def bump(owner_id, metric, subject_id="", n=1):
    day = utcnow().date()
    cond = (DailyStat.owner_id == owner_id, DailyStat.subject_id == subject_id, DailyStat.day == day,
            DailyStat.metric == metric)
    if Session.execute(update(DailyStat).where(*cond).values(value=DailyStat.value + n)).rowcount:
        return
    try:
        with Session.begin_nested():
            Session.add(DailyStat(owner_id=owner_id, subject_id=subject_id, day=day, metric=metric, value=n))
            Session.flush()
    except IntegrityError:
        Session.execute(update(DailyStat).where(*cond).values(value=DailyStat.value + n))


def overview(user, days=30):
    days = max(1, min(366, int(days)))
    since_day = utcnow().date() - timedelta(days=days - 1)
    since = utcnow() - timedelta(days=days)
    series = defaultdict(lambda: defaultdict(int))
    by_subject = defaultdict(lambda: defaultdict(int))
    for row in Session.scalars(select(DailyStat).where(DailyStat.owner_id == user.id, DailyStat.day >= since_day)):
        series[row.metric][row.day.isoformat()] += row.value
        if row.subject_id:
            by_subject[row.subject_id][row.metric] += row.value
    totals = {m: sum(series[m].values()) for m in METRICS}
    bookings = Session.execute(select(Booking.status, func.count()).where(
        Booking.provider_id == user.id, Booking.created_at >= since).group_by(Booking.status)).all()
    responses = Session.scalar(select(func.count()).select_from(ServiceResponse).where(
        ServiceResponse.provider_id == user.id, ServiceResponse.created_at >= since)) or 0
    won = Session.scalar(select(func.count()).select_from(ServiceRequest).where(
        ServiceRequest.accepted_provider_id == user.id, ServiceRequest.updated_at >= since)) or 0
    quotes = dict(Session.execute(select(Quotation.status, func.count()).where(
        Quotation.provider_id == user.id, Quotation.created_at >= since).group_by(Quotation.status)).all())
    sales = Session.scalar(select(func.coalesce(func.sum(BusinessEntry.amount), 0)).where(
        BusinessEntry.user_id == user.id, BusinessEntry.kind == "sale", BusinessEntry.created_at >= since)) or 0
    top = []
    if user.role in ("dealer", "parts_seller"):
        model = Vehicle if user.role == "dealer" else Part
        names = {o.id: o.name for o in Session.scalars(select(model).where(model.owner_user_id == user.id))}
        metric = "vehicle_view" if user.role == "dealer" else "part_view"
        top = sorted(((names[s], m.get(metric, 0), m.get("contact", 0)) for s, m in by_subject.items() if s in names),
                     key=lambda x: -x[1])[:10]
    views = totals["vehicle_view"] + totals["part_view"] + totals["profile_view"] + totals["shop_view"]
    return {"days": days, "series": {m: dict(series[m]) for m in METRICS}, "totals": totals, "views": views,
            "bookings": dict(bookings), "responses": responses, "won": won, "quotes": quotes,
            "sales": money(sales), "top": top,
            "contact_rate": round(100 * totals["contact"] / views, 1) if views else None,
            "win_rate": round(100 * won / responses, 1) if responses else None}


def platform_overview(days=30):
    since = utcnow() - timedelta(days=days)
    count = lambda model, *where: Session.scalar(select(func.count()).select_from(model).where(*where)) or 0  # noqa: E731
    users_by_role = dict(Session.execute(select(User.role, func.count()).where(User.state == "active")
                                         .group_by(User.role)).all())
    plans = Session.execute(select(Subscription.plan_id, func.count()).where(Subscription.status == "active")
                            .group_by(Subscription.plan_id)).all()
    from ..models import Plan
    plan_names = {p.id: f"{p.name} ({'VTR' if p.professional_type == 'dealer' else 'Pièces'})"
                  for p in Session.scalars(select(Plan))}
    return {
        "users_by_role": users_by_role,
        "new_users": count(User, User.created_at >= since),
        "vehicles_published": count(Vehicle, Vehicle.status.in_(("published", "reserved", "rented"))),
        "parts_published": count(Part, Part.status.in_(("published", "out_of_stock"))),
        "shops_active": count(Shop, Shop.status == "active"),
        "validation_pending": count(ValidationRequest, ValidationRequest.status.notin_(("decided", "stale"))),
        "reports_open": count(Report, Report.status.in_(("open", "in_review"))),
        "requests": count(ServiceRequest, ServiceRequest.created_at >= since),
        "requests_accepted": count(ServiceRequest, ServiceRequest.created_at >= since,
                                   ServiceRequest.status.in_(("accepted", "completed"))),
        "bookings": count(Booking, Booking.created_at >= since),
        "bookings_completed": count(Booking, Booking.created_at >= since, Booking.status == "completed"),
        "charges_due": money(Session.scalar(select(func.coalesce(func.sum(PublicationCharge.amount), 0)).where(
            PublicationCharge.status == "due")) or 0),
        "revenue": money(Session.scalar(select(func.coalesce(func.sum(Payment.amount), 0)).where(
            Payment.status == "confirmed", Payment.confirmed_at >= since)) or 0),
        "plans": [(plan_names.get(pid, pid), n) for pid, n in plans],
    }
