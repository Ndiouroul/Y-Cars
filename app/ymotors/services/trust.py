"""Confiance (§18) : vérifications, évaluations par activité, notes, signalements, favoris et suivis (§23).

- une évaluation n'est possible qu'après une interaction réelle terminée (réservation terminée, devis accepté,
  demande acceptée) — une seule par contexte et par auteur (ADR-004) ;
- les notes ne sont calculées que sur les évaluations publiées ;
- la vérification humaine d'un document est distincte de l'analyse de cohérence par l'IA (§18.1).
"""
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError

from ..db import Session
from ..models import (Booking, Favorite, Message, Part, Profile, Quotation, Report, Review, ServiceRequest, Shop,
                      User, Vehicle, VerificationRecord)
from ..utils import Conflict, DomainError, NotFound, sha256, utcnow
from . import access, referentials
from .common import audit, emit, notify, notify_many

CRITERIA = {
    "dealer": {"reliability": "Fiabilité", "listing_quality": "Qualité des annonces", "communication": "Communication",
               "commitments": "Respect des engagements"},
    "parts_seller": {"conformity": "Conformité", "availability": "Disponibilité", "service": "Qualité du service",
                     "commitments": "Respect des engagements"},
    "driver": {"punctuality": "Ponctualité", "behavior": "Comportement", "driving": "Conduite",
               "professionalism": "Professionnalisme"},
    "mechanic": {"work_quality": "Qualité du travail", "competence": "Compétence perçue", "delays": "Délais",
                 "satisfaction": "Satisfaction"},
}
VERIFICATIONS = {"phone": "Téléphone vérifié", "identity": "Identité vérifiée",
                 "professional_documents": "Documents professionnels vérifiés", "shop": "Boutique vérifiée"}
REPORT_TARGETS = {"vehicle": "Annonce de véhicule", "part": "Annonce de pièce", "shop": "Boutique",
                  "profile": "Profil", "message": "Message", "review": "Évaluation", "behavior": "Comportement"}


# ------------------------------------------------------------------ évaluations
def _context(author, context_type, context_id):
    """Renvoie (prestataire, type d'activité) si l'auteur a une interaction terminée avec lui."""
    if context_type == "booking":
        b = Session.get(Booking, context_id or "")
        if not b or b.customer_id != author.id or b.status != "completed":
            raise NotFound("Réservation terminée introuvable.")
        return b.provider_id
    if context_type == "quotation":
        q = Session.get(Quotation, context_id or "")
        if not q or q.customer_id != author.id or q.status != "accepted":
            raise NotFound("Devis accepté introuvable.")
        return q.provider_id
    if context_type == "request":
        r = Session.get(ServiceRequest, context_id or "")
        if not r or r.customer_id != author.id or r.status not in ("accepted", "completed") or \
                not r.accepted_provider_id:
            raise NotFound("Demande acceptée introuvable.")
        return r.accepted_provider_id
    raise DomainError("Contexte d'évaluation invalide.")


def review(author, context_type, context_id, form):
    access.require_perm(author, "reviews.write")
    provider_id = _context(author, context_type, context_id)
    provider = Session.get(User, provider_id)
    if not provider or not provider.is_pro:
        raise NotFound("Professionnel introuvable.")
    if provider.id == author.id:
        raise DomainError("Vous ne pouvez pas vous évaluer.")
    crit = {}
    for code in CRITERIA[provider.role]:
        try:
            v = int(form.get(f"c_{code}") or 0)
        except ValueError:
            v = 0
        if not 1 <= v <= 5:
            raise DomainError(f"Note de 1 à 5 attendue : {CRITERIA[provider.role][code]}.")
        crit[code] = v
    rating = round(sum(crit.values()) / len(crit))
    comment = (form.get("comment") or "").strip()[:2000]
    r = Review(author_id=author.id, target_user_id=provider.id, service_type=provider.role, context_type=context_type,
               context_id=context_id, criteria=crit, rating=rating, comment=comment)
    try:
        with Session.begin_nested():
            Session.add(r)
            Session.flush()
    except IntegrityError:
        raise Conflict("Vous avez déjà évalué cette prestation.")
    refresh_rating(provider.id)
    notify(provider.id, "review", f"Nouvelle évaluation : {rating}/5", comment[:200], link="/pro/evaluations")
    emit("review.created", r.id, target_user_id=provider.id, rating=rating)
    return r


def refresh_rating(user_id):
    avg, count = Session.execute(select(func.avg(Review.rating), func.count()).where(
        Review.target_user_id == user_id, Review.status == "published")).one()
    p = Session.scalar(select(Profile).where(Profile.user_id == user_id))
    if p:
        p.rating_avg, p.rating_count = round(float(avg or 0), 2), int(count or 0)


def summary(user_id):
    rows = Session.scalars(select(Review).where(Review.target_user_id == user_id, Review.status == "published")
                           .order_by(Review.created_at.desc())).all()
    dist = {i: 0 for i in range(5, 0, -1)}
    per = {}
    for r in rows:
        dist[r.rating] = dist.get(r.rating, 0) + 1
        for k, v in (r.criteria or {}).items():
            per.setdefault(k, []).append(v)
    avg = round(sum(r.rating for r in rows) / len(rows), 2) if rows else 0
    return {"avg": avg, "count": len(rows), "distribution": dist, "reviews": rows[:50],
            "criteria": {k: round(sum(v) / len(v), 1) for k, v in per.items()}}


def ratings_for(user_ids):
    ids = list(set(user_ids))
    if not ids:
        return {}
    rows = Session.execute(select(Profile.user_id, Profile.rating_avg, Profile.rating_count)
                           .where(Profile.user_id.in_(ids))).all()
    return {uid: (avg or 0, n or 0) for uid, avg, n in rows}


def reviewable(user):
    """Interactions terminées que la personne peut encore évaluer."""
    done = {(r.context_type, r.context_id) for r in Session.scalars(select(Review).where(Review.author_id == user.id))}
    out = []
    for b in Session.scalars(select(Booking).where(Booking.customer_id == user.id, Booking.status == "completed")):
        if ("booking", b.id) not in done:
            out.append(("booking", b.id, b.number, b.provider_id))
    for q in Session.scalars(select(Quotation).where(Quotation.customer_id == user.id, Quotation.status == "accepted")):
        if ("quotation", q.id) not in done:
            out.append(("quotation", q.id, q.number, q.provider_id))
    for r in Session.scalars(select(ServiceRequest).where(ServiceRequest.customer_id == user.id,
                                                          ServiceRequest.status.in_(("accepted", "completed")),
                                                          ServiceRequest.accepted_provider_id.is_not(None))):
        if ("request", r.id) not in done:
            out.append(("request", r.id, r.number, r.accepted_provider_id))
    return out


def moderate_review(actor, review_id, action, note):
    access.require(access.can_moderate(actor), "Action réservée à la modération.")
    r = Session.get(Review, review_id or "")
    if not r:
        raise NotFound("Évaluation introuvable.")
    if action not in ("hide", "publish"):
        raise DomainError("Action inconnue.")
    if len((note or "").strip()) < 5:
        raise DomainError("Motif obligatoire.")
    r.status, r.moderation_note = ("hidden" if action == "hide" else "published"), note.strip()[:255]
    refresh_rating(r.target_user_id)
    audit(actor, f"review.{action}", "review", r.id, reason=note)
    return r


# ------------------------------------------------------------------ signalements (§18.4)
def moderators():
    from ..models import RoleAssignment
    return list(Session.scalars(select(RoleAssignment.user_id).where(
        RoleAssignment.role.in_(("admin", "moderator")), RoleAssignment.active.is_(True))).unique())


def _target_exists(target_type, target_id):
    model = {"vehicle": Vehicle, "part": Part, "shop": Shop, "profile": User, "behavior": User, "message": Message,
             "review": Review}.get(target_type)
    return bool(model and Session.get(model, target_id or ""))


def report(reporter, target_type, target_id, reason, description=""):
    if not reporter:
        raise DomainError("Connectez-vous pour signaler un contenu.")
    if target_type not in REPORT_TARGETS or not _target_exists(target_type, target_id):
        raise NotFound("Élément introuvable.")
    reasons = referentials.mapping("report_reason")
    if reason not in reasons:
        raise DomainError("Motif invalide.")
    if target_type == "message":
        from . import messaging
        messaging.check_participant(reporter, Session.get(Message, target_id).conversation_id)
    if Session.scalar(select(Report.id).where(Report.reporter_id == reporter.id, Report.target_type == target_type,
                                              Report.target_id == target_id, Report.status.in_(("open", "in_review")))):
        raise Conflict("Vous avez déjà signalé cet élément ; il est en cours de traitement.")
    r = Report(reporter_id=reporter.id, target_type=target_type, target_id=target_id, reason=reason,
               description=(description or "").strip()[:2000])
    Session.add(r)
    Session.flush()
    staff = moderators()
    notify_many(staff, "moderation", f"Nouveau signalement : {REPORT_TARGETS[target_type]}", reasons[reason],
                link="/admin/signalements")
    emit("report.created", r.id, target_type=target_type)
    return r


def handle_report(actor, report_id, status, resolution):
    access.require(access.can_moderate(actor), "Action réservée à la modération.")
    r = Session.get(Report, report_id or "")
    if not r:
        raise NotFound("Signalement introuvable.")
    if status not in ("in_review", "resolved", "rejected"):
        raise DomainError("Statut invalide.")
    if r.status in ("resolved", "rejected"):
        raise Conflict("Signalement déjà clos.")
    if status != "in_review" and len((resolution or "").strip()) < 5:
        raise DomainError("Décision motivée obligatoire.")
    r.status, r.resolution, r.handled_by_id, r.handled_at = status, (resolution or "").strip()[:2000], actor.id, utcnow()
    audit(actor, f"report.{status}", "report", r.id, reason=resolution)
    if status != "in_review":
        notify(r.reporter_id, "moderation", "Votre signalement a été traité", r.resolution[:200])
    return r


def reports(status=None):
    q = select(Report)
    if status:
        q = q.where(Report.status == status)
    return Session.scalars(q.order_by(Report.created_at.desc()).limit(300)).all()


# ------------------------------------------------------------------ vérifications (§18.1)
def request_verification(user, vtype, files=None, note="", shop_id=None):
    if vtype not in VERIFICATIONS:
        raise DomainError("Type de vérification invalide.")
    if shop_id:
        shop = Session.get(Shop, shop_id)
        if not shop or shop.owner_user_id != user.id:
            raise NotFound("Boutique introuvable.")
    if Session.scalar(select(VerificationRecord.id).where(VerificationRecord.user_id == user.id,
                                                          VerificationRecord.verification_type == vtype,
                                                          VerificationRecord.shop_id == shop_id,
                                                          VerificationRecord.status == "pending")):
        raise Conflict("Une demande est déjà en cours.")
    rec = VerificationRecord(user_id=user.id, verification_type=vtype, shop_id=shop_id, note=(note or "")[:255])
    if files and files.get("document") and files["document"].filename:
        from . import media
        rec.document_key = media.save(files["document"], user, "documents", user.id, kind="document")
    elif vtype in ("identity", "professional_documents"):
        raise DomainError("Joignez le document justificatif.")
    Session.add(rec)
    audit(user, "verification.requested", "verification", rec.id, after={"type": vtype})
    return rec


def review_verification(actor, rec_id, status, note):
    access.require(access.can_moderate(actor), "Action réservée à la modération.")
    rec = Session.get(VerificationRecord, rec_id or "")
    if not rec or rec.status != "pending":
        raise NotFound("Demande introuvable.")
    if status not in ("verified", "rejected"):
        raise DomainError("Décision invalide.")
    if rec.user_id == actor.id:
        raise DomainError("Vous ne pouvez pas valider votre propre vérification.")
    rec.status, rec.reviewed_by_id, rec.reviewed_at, rec.review_note = status, actor.id, utcnow(), (note or "")[:255]
    if status == "verified":
        if rec.verification_type == "phone":
            Session.get(User, rec.user_id).phone_verified_at = utcnow()
        if rec.verification_type == "shop" and rec.shop_id:
            Session.get(Shop, rec.shop_id).verified_at = utcnow()
    audit(actor, f"verification.{status}", "verification", rec.id, reason=note)
    notify(rec.user_id, "trust", f"{VERIFICATIONS[rec.verification_type]} : "
           f"{'acceptée' if status == 'verified' else 'refusée'}", note or "")
    return rec


def badges(user):
    out = []
    if user.email_verified_at:
        out.append("E-mail vérifié")
    if user.phone_verified_at:
        out.append("Téléphone vérifié")
    for vtype in Session.scalars(select(VerificationRecord.verification_type).where(
            VerificationRecord.user_id == user.id, VerificationRecord.status == "verified",
            VerificationRecord.verification_type.in_(("identity", "professional_documents")))).unique():
        out.append(VERIFICATIONS[vtype])
    return out


# ------------------------------------------------------------------ favoris et suivis (§23)
def _fav_snapshot(target_type, target_id):
    """Instantané suivi : uniquement la version publique validée (jamais une modification en attente)."""
    if target_type == "vehicle":
        v = Session.get(Vehicle, target_id)
        if not v or not v.public:
            return None
        pub = v.public
        return {"title": " ".join(x for x in (pub.get("brand"), pub.get("model")) if x),
                "price": str(pub.get("sale_price") or pub.get("rental_price") or ""), "status": v.status}
    if target_type == "part":
        p = Session.get(Part, target_id)
        if not p or not p.public:
            return None
        return {"title": p.public.get("name"), "price": str(p.public.get("price") or ""), "status": p.status}
    if target_type == "shop":
        s = Session.get(Shop, target_id)
        if not s or not s.public:
            return None
        return {"title": s.public.get("name"), "slug": s.slug, "status": s.status}
    if target_type == "profile":
        u = Session.get(User, target_id)
        if not u or not u.is_pro or not u.profile or not u.profile.public:
            return None
        return {"title": u.display_name, "slug": u.pseudo, "status": u.profile.availability_status}
    return None


def toggle_favorite(user, target_type, target_id):
    fav = Session.scalar(select(Favorite).where(Favorite.user_id == user.id, Favorite.target_type == target_type,
                                                Favorite.target_id == (target_id or "")))
    if fav:  # retrait toujours possible, même si l'élément n'est plus public
        Session.delete(fav)
        return False
    snap = _fav_snapshot(target_type, target_id or "")
    if snap is None:
        raise NotFound("Élément introuvable.")
    Session.add(Favorite(user_id=user.id, target_type=target_type, target_id=target_id, snapshot=snap))
    return True


def favorites(user):
    return Session.scalars(select(Favorite).where(Favorite.user_id == user.id)
                           .order_by(Favorite.created_at.desc())).all()


def is_favorite(user, target_type, target_id):
    return bool(user and Session.scalar(select(Favorite.id).where(
        Favorite.user_id == user.id, Favorite.target_type == target_type, Favorite.target_id == target_id)))


def notify_followers(target_type, target_id, message):
    """Alerte les personnes qui suivent l'élément (changement de prix, de disponibilité, de statut)."""
    rows = Session.scalars(select(Favorite).where(Favorite.target_type == target_type,
                                                  Favorite.target_id == target_id)).all()
    link = {"vehicle": f"/vehicules/{target_id}", "part": f"/pieces/{target_id}"}.get(target_type, "/favoris")
    for f in rows:
        snap = _fav_snapshot(target_type, target_id) or {}
        f.snapshot = snap
        notify(f.user_id, "follow", message, link=link, dedup_key=f"follow:{f.id}:{sha256(message)[:40]}")
    return len(rows)
