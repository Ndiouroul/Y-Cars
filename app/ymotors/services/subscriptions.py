"""Forfaits, quotas et frais de publication (§11). Les règles de consommation sont centralisées ici (§11.4).

Grilles : celles du cahier des charges (services/referentials.PLAN_GRID). Les règles laissées ouvertes (§39.2)
suivent les paramètres versionnés « subscriptions » (docs/decisions/ADR-002, à approuver) :
- un emplacement est consommé à la publication, pas à la création ni pendant la validation ;
- concessionnaire : quota de véhicules par boutique (un véhicule lié à deux boutiques occupe un emplacement
  dans chacune) ; vendeur de pièces : quota total de pièces publiées ; boutiques : quota commun aux deux grilles ;
- l'emplacement est libéré aux transitions listées dans ``release_quota_on`` ;
- le « tarif par véhicule / par pièce » est dû pour chaque article publié et chaque période de forfait ;
- un frais impayé après le délai de grâce bloque les nouvelles publications (et, si activé, retire les annonces).
"""
from datetime import timedelta
from decimal import Decimal

from sqlalchemy import func, select

from ..db import Session, lock_row
from ..models import (Part, Plan, PublicationCharge, Shop, Subscription, SubscriptionUsage, User, Vehicle,
                      VehicleShop)
from ..utils import Conflict, DomainError, NotFound, money, utcnow
from . import access, settings as app_settings
from .common import audit, emit, next_number, notify

PLAN_ORDER = ["elite", "diamond", "premium", "superieur", "extra", "classic"]


class QuotaExceeded(Conflict):
    pass


def plan_type(user):
    return user.role if user and user.role in ("dealer", "parts_seller") else None


def _cfg():
    return app_settings.current()["subscriptions"]


def _plan(ptype, code):
    plan = Session.scalar(select(Plan).where(Plan.professional_type == ptype, Plan.code == code))
    if not plan:
        raise NotFound("Forfait introuvable.")
    return plan


def current(user):
    """Forfait actif ; un professionnel concerné reçoit automatiquement le forfait Classic."""
    ptype = plan_type(user)
    if not ptype:
        return None
    sub = Session.scalar(select(Subscription).where(Subscription.user_id == user.id, Subscription.status == "active")
                         .order_by(Subscription.start_date.desc()).limit(1))
    if sub is None:
        now = utcnow()
        sub = Subscription(user_id=user.id, plan_id=_plan(ptype, "classic").id, start_date=now,
                           end_date=now + timedelta(days=int(_cfg()["period_days"])), change_reason="Forfait initial")
        Session.add(sub)
        Session.flush()
        emit("subscription.started", sub.id, user_id=user.id, plan="classic")
    return sub


def rank_of(user_id):
    """Priorité commerciale (6 Elite … 1 Classic, 0 sans forfait) — utilisée par le classement (§11.6)."""
    return Session.scalar(select(Plan.rank).join(Subscription, Subscription.plan_id == Plan.id)
                          .where(Subscription.user_id == user_id, Subscription.status == "active")
                          .order_by(Subscription.start_date.desc()).limit(1)) or 0


def ranks(user_ids):
    rows = Session.execute(select(Subscription.user_id, Plan.rank, Plan.code).join(Plan, Subscription.plan_id == Plan.id)
                           .where(Subscription.user_id.in_(list(set(user_ids)) or [""]),
                                  Subscription.status == "active")).all()
    return {uid: (rank, code) for uid, rank, code in rows}


# ------------------------------------------------------------------ usage (§11.4)
def _active_usage(user_id, rtype, shop_id=None):
    q = select(func.count()).select_from(SubscriptionUsage).where(
        SubscriptionUsage.user_id == user_id, SubscriptionUsage.resource_type == rtype,
        SubscriptionUsage.usage_status == "active")
    if shop_id is not None:
        q = q.where(SubscriptionUsage.shop_id == shop_id)
    return Session.scalar(q) or 0


def shop_count(user_id):
    return Session.scalar(select(func.count()).select_from(Shop).where(Shop.owner_user_id == user_id,
                                                                       Shop.status != "closed")) or 0


def usage(user):
    sub = current(user)
    if sub is None:
        return None
    plan = sub.plan
    shops = Session.scalars(select(Shop).where(Shop.owner_user_id == user.id, Shop.status != "closed")
                            .order_by(Shop.created_at)).all()
    model = Vehicle if user.role == "dealer" else Part
    counts = dict(Session.execute(select(model.status, func.count()).where(model.owner_user_id == user.id)
                                  .group_by(model.status)).all())
    out = {"plan": plan, "subscription": sub, "shops_used": len(shops), "shop_limit": plan.shop_limit,
           "shops_remaining": None if plan.shop_limit is None else max(0, plan.shop_limit - len(shops)),
           "published": counts.get("published", 0) + counts.get("reserved", 0) + counts.get("rented", 0)
           + counts.get("out_of_stock", 0),
           "pending": counts.get("pending_validation", 0) + counts.get("approved", 0),
           "suspended": counts.get("suspended", 0), "by_status": counts, "per_shop": []}
    if user.role == "dealer":
        for s in shops:
            used = _active_usage(user.id, "vehicle", s.id)
            out["per_shop"].append({"shop": s, "used": used, "limit": plan.vehicle_limit_per_shop,
                                    "remaining": max(0, (plan.vehicle_limit_per_shop or 0) - used)})
        out["quota_max"] = (plan.vehicle_limit_per_shop or 0) * len(shops)
        out["quota_used"] = _active_usage(user.id, "vehicle")
    else:
        out["quota_max"] = plan.product_limit
        out["quota_used"] = _active_usage(user.id, "part")
    out["quota_remaining"] = None if out["quota_max"] is None else max(0, out["quota_max"] - out["quota_used"])
    out["due"] = money(Session.scalar(select(func.coalesce(func.sum(PublicationCharge.amount), 0)).where(
        PublicationCharge.user_id == user.id, PublicationCharge.status == "due")) or 0)
    out["overdue"] = has_overdue(user.id)
    return out


def check_shop_creation(user):
    sub = current(user)
    limit = sub.plan.shop_limit if sub else 1
    if limit is not None and shop_count(user.id) >= limit:
        raise QuotaExceeded(f"Votre forfait {sub.plan.name} autorise {limit} boutique(s). Changez de forfait pour en "
                            "ouvrir davantage.")


def has_overdue(user_id):
    return bool(Session.scalar(select(PublicationCharge.id).where(
        PublicationCharge.user_id == user_id, PublicationCharge.status == "due",
        PublicationCharge.due_at < utcnow()).limit(1)))


def consume(user, rtype, resource_id, shop_ids, label):
    """Contrôle et consommation du quota avant toute publication (§11.1). Sérialisé par compte."""
    Session.scalar(lock_row(select(User).where(User.id == user.id)))
    sub = current(user)
    if sub is None:
        raise DomainError("Aucun forfait pour ce type de compte.")
    if _cfg().get("block_new_publications_when_overdue") and has_overdue(user.id):
        raise QuotaExceeded("Des frais de publication sont impayés : réglez-les pour publier à nouveau.")
    plan = sub.plan
    if rtype == "vehicle":
        if not shop_ids:
            raise DomainError("Associez le véhicule à au moins une boutique active.")
        for sid in shop_ids:
            if Session.scalar(select(SubscriptionUsage.id).where(
                    SubscriptionUsage.resource_type == "vehicle", SubscriptionUsage.resource_id == resource_id,
                    SubscriptionUsage.shop_id == sid, SubscriptionUsage.usage_status == "active")):
                continue
            if plan.vehicle_limit_per_shop is not None and \
                    _active_usage(user.id, "vehicle", sid) >= plan.vehicle_limit_per_shop:
                shop = Session.get(Shop, sid)
                raise QuotaExceeded(f"Quota atteint pour « {shop.name} » : {plan.vehicle_limit_per_shop} véhicule(s) "
                                    f"par boutique avec le forfait {plan.name}.")
            Session.add(SubscriptionUsage(user_id=user.id, subscription_id=sub.id, resource_type="vehicle",
                                          resource_id=resource_id, shop_id=sid))
    else:
        if not Session.scalar(select(SubscriptionUsage.id).where(
                SubscriptionUsage.resource_type == "part", SubscriptionUsage.resource_id == resource_id,
                SubscriptionUsage.usage_status == "active")):
            if plan.product_limit is not None and _active_usage(user.id, "part") >= plan.product_limit:
                raise QuotaExceeded(f"Quota atteint : {plan.product_limit} pièce(s) publiée(s) avec le forfait "
                                    f"{plan.name}.")
            Session.add(SubscriptionUsage(user_id=user.id, subscription_id=sub.id, resource_type="part",
                                          resource_id=resource_id))
    Session.flush()
    charge(user, sub, rtype, resource_id, label)
    return sub


def release(rtype, resource_id, reason, shop_id=None, force=False):
    """Libère les emplacements si la transition figure dans la règle paramétrée (ou si ``force``)."""
    if not force and reason not in (_cfg().get("release_quota_on") or []):
        return 0
    q = select(SubscriptionUsage).where(SubscriptionUsage.resource_type == rtype,
                                        SubscriptionUsage.resource_id == resource_id,
                                        SubscriptionUsage.usage_status == "active")
    if shop_id:
        q = q.where(SubscriptionUsage.shop_id == shop_id)
    n = 0
    for u in Session.scalars(q):
        u.usage_status, u.released_reason, u.released_at = "released", reason[:40], utcnow()
        n += 1
    return n


def holds_slot(rtype, resource_id):
    return bool(Session.scalar(select(SubscriptionUsage.id).where(
        SubscriptionUsage.resource_type == rtype, SubscriptionUsage.resource_id == resource_id,
        SubscriptionUsage.usage_status == "active").limit(1)))


# ------------------------------------------------------------------ frais de publication
def charge(user, sub, rtype, resource_id, label):
    price = money(sub.plan.price_per_item)
    if price <= 0:
        return None
    if Session.scalar(select(PublicationCharge.id).where(
            PublicationCharge.resource_type == rtype, PublicationCharge.resource_id == resource_id,
            PublicationCharge.period_key == sub.id)):
        return None  # déjà facturé pour cette période
    c = PublicationCharge(number=next_number("FRA"), user_id=user.id, subscription_id=sub.id, resource_type=rtype,
                          resource_id=resource_id, label=label[:160], period_key=sub.id, amount=price,
                          due_at=utcnow() + timedelta(days=int(_cfg()["charge_grace_days"])))
    Session.add(c)
    Session.flush()
    emit("publication.charged", c.id, amount=price, number=c.number,
         dims={"scope_id": "platform", "party_id": user.id, "item_id": resource_id, "category": rtype})
    return c


def charges(user, status=None):
    q = select(PublicationCharge).where(PublicationCharge.user_id == user.id)
    if status:
        q = q.where(PublicationCharge.status == status)
    return Session.scalars(q.order_by(PublicationCharge.created_at.desc()).limit(300)).all()


def waive(actor, charge_id, reason):
    """Exception autorisée (§27.5) : annulation motivée d'un frais par l'administration."""
    access.require(access.has_role(actor, "admin"), "Réservé à l'administration.")
    c = Session.scalar(lock_row(select(PublicationCharge).where(PublicationCharge.id == (charge_id or ""))))
    if not c or c.status != "due":
        raise Conflict("Seul un frais dû peut être annulé.")
    if len((reason or "").strip()) < 5:
        raise DomainError("Motif obligatoire.")
    c.status, c.waived_by_id, c.waive_reason = "waived", actor.id, reason.strip()[:255]
    emit("publication.charge.waived", c.id, amount=c.amount,
         dims={"scope_id": "platform", "party_id": c.user_id, "item_id": c.resource_id, "category": c.resource_type})
    audit(actor, "charge.waived", "publication_charge", c.id, reason=reason)
    return c


# ------------------------------------------------------------------ souscription, changement, renouvellement
def change_plan(user, code, reason=""):
    access.require_perm(user, "subscription.manage")
    ptype = plan_type(user)
    plan = _plan(ptype, code)
    if not plan.active:
        raise DomainError("Ce forfait n'est pas proposé actuellement.")
    sub = current(user)
    if sub.plan_id == plan.id:
        raise Conflict("C'est déjà votre forfait.")
    Session.scalar(lock_row(select(User).where(User.id == user.id)))
    if _cfg().get("downgrade_requires_fit"):
        if plan.shop_limit is not None and shop_count(user.id) > plan.shop_limit:
            raise QuotaExceeded(f"Le forfait {plan.name} autorise {plan.shop_limit} boutique(s) : fermez des boutiques "
                                "avant de changer.")
        if ptype == "dealer" and plan.vehicle_limit_per_shop is not None:
            for s in Session.scalars(select(Shop).where(Shop.owner_user_id == user.id, Shop.status != "closed")):
                if _active_usage(user.id, "vehicle", s.id) > plan.vehicle_limit_per_shop:
                    raise QuotaExceeded(f"« {s.name} » dépasse {plan.vehicle_limit_per_shop} véhicule(s) publiés.")
        if ptype == "parts_seller" and plan.product_limit is not None and \
                _active_usage(user.id, "part") > plan.product_limit:
            raise QuotaExceeded(f"Le forfait {plan.name} autorise {plan.product_limit} pièce(s) publiée(s).")
    new = _start(user, plan, sub, reason or "Changement de forfait")
    audit(user, "subscription.changed", "subscription", new.id, before={"plan": sub.plan.code},
          after={"plan": plan.code})
    return new


def _start(user, plan, previous, reason):
    now = utcnow()
    if previous is not None:
        previous.status, previous.end_date = "ended", now
    sub = Subscription(user_id=user.id, plan_id=plan.id, start_date=now, previous_id=getattr(previous, "id", None),
                       end_date=now + timedelta(days=int(_cfg()["period_days"])), change_reason=reason[:160])
    Session.add(sub)
    Session.flush()
    # Les emplacements suivent le forfait courant.
    for u in Session.scalars(select(SubscriptionUsage).where(SubscriptionUsage.user_id == user.id,
                                                             SubscriptionUsage.usage_status == "active")):
        u.subscription_id = sub.id
    emit("subscription.started", sub.id, user_id=user.id, plan=plan.code, previous=getattr(previous, "id", ""))
    notify(user.id, "subscription", f"Forfait {plan.name} actif", f"Jusqu'au {sub.end_date:%d/%m/%Y}.",
           link="/pro/forfait")
    return sub


def renew(user, sub=None, reason="Renouvellement"):
    """Nouvelle période du même forfait : les articles encore publiés sont facturés pour la période."""
    sub = sub or current(user)
    new = _start(user, sub.plan, sub, reason)
    for u in Session.scalars(select(SubscriptionUsage).where(SubscriptionUsage.user_id == user.id,
                                                             SubscriptionUsage.usage_status == "active")):
        if u.resource_type in ("vehicle", "part"):
            obj = Session.get(Vehicle if u.resource_type == "vehicle" else Part, u.resource_id)
            label = (f"{obj.brand} {obj.model}" if u.resource_type == "vehicle" else obj.name) if obj else u.resource_id
            charge(user, new, u.resource_type, u.resource_id, f"Renouvellement — {label}")
    audit(user, "subscription.renewed", "subscription", new.id)
    return new


def process_due():
    """Échéances (tâche planifiée) : renouvellement automatique ou retour au forfait Classic."""
    n = 0
    for sub in Session.scalars(select(Subscription).where(Subscription.status == "active",
                                                          Subscription.end_date <= utcnow())).all():
        user = Session.get(User, sub.user_id)
        if _cfg().get("auto_renew"):
            renew(user, sub, "Renouvellement automatique")
        else:
            classic = _plan(sub.plan.professional_type, "classic")
            _start(user, classic, sub, "Expiration du forfait")
            enforce_quota(user)
            notify(user.id, "subscription", "Votre forfait a expiré",
                   "Vous êtes revenu au forfait Classic ; les annonces au-delà du quota ont été mises en pause.",
                   link="/pro/forfait", email=True)
        n += 1
    return n


def enforce_quota(user):
    """Après une baisse de quota : met en pause les publications les plus récentes au-delà du quota."""
    from . import parts as parts_svc, vehicles as vehicles_svc
    sub = current(user)
    plan, paused = sub.plan, 0
    if user.role == "parts_seller" and plan.product_limit is not None:
        extra = _active_usage(user.id, "part") - plan.product_limit
        if extra > 0:
            for p in Session.scalars(select(Part).where(Part.owner_user_id == user.id, Part.status.in_(
                    ("published", "out_of_stock"))).order_by(Part.published_at.desc()).limit(extra)).all():
                parts_svc.set_status(p, "unavailable", "Quota du forfait dépassé", system=True)
                release("part", p.id, "quota", force=True)
                paused += 1
    if user.role == "dealer" and plan.vehicle_limit_per_shop is not None:
        for s in Session.scalars(select(Shop).where(Shop.owner_user_id == user.id)):
            extra = _active_usage(user.id, "vehicle", s.id) - plan.vehicle_limit_per_shop
            if extra > 0:
                for v in Session.scalars(select(Vehicle).where(
                        Vehicle.owner_user_id == user.id, Vehicle.status == "published",
                        Vehicle.shop_links.any(VehicleShop.shop_id == s.id))
                        .order_by(Vehicle.published_at.desc()).limit(extra)).all():
                    vehicles_svc.set_status(v, "unavailable", "Quota du forfait dépassé", system=True)
                    release("vehicle", v.id, "quota", force=True)
                    paused += 1
    return paused


def process_overdue():
    """Frais impayés après le délai : alerte, et retrait des annonces si le paramètre l'impose."""
    n = 0
    for c in Session.scalars(select(PublicationCharge).where(PublicationCharge.status == "due",
                                                             PublicationCharge.due_at < utcnow())).all():
        notify(c.user_id, "billing", f"Frais de publication impayé : {c.number}", f"{c.amount} FCFA — {c.label}",
               link="/pro/forfait", dedup_key=f"overdue:{c.id}")
        if _cfg().get("unpublish_when_overdue"):
            model = Vehicle if c.resource_type == "vehicle" else Part
            obj = Session.get(model, c.resource_id)
            if obj and obj.status == "published":
                from . import parts, vehicles
                (vehicles if c.resource_type == "vehicle" else parts).set_status(
                    obj, "unavailable", "Frais de publication impayé", system=True)
        n += 1
    return n


def history(user):
    return Session.scalars(select(Subscription).where(Subscription.user_id == user.id)
                           .order_by(Subscription.start_date.desc())).all()


__all__ = ["Decimal", "PLAN_ORDER"]
