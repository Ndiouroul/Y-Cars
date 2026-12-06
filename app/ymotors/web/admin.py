"""Administration Y-Motors /admin (§27) : validations Y-GPU, annonces, boutiques, comptes, vérifications,
signalements, évaluations, référentiels et forfaits, paramètres versionnés, paiements et frais, retraits GPU,
comptabilité, équipe, audit, observabilité."""
import json
from datetime import timedelta

from flask import Blueprint, abort, flash, g, redirect, render_template, request, url_for
from sqlalchemy import func, or_, select

from ..db import Session
from ..models import (ApiRequestLog, AuditLog, JobRun, OutboxEvent, Part, PublicationCharge, Review, RoleAssignment,
                      Shop, User, ValidationRequest, Vehicle, VerificationRecord)
from ..services import (access, accounting_client, gpu, identity, parts, payments, referentials, search, settings,
                        shops, stats, subscriptions, trust, validation, vehicles)
from ..utils import DomainError, utcnow
from .helpers import base_url

bp = Blueprint("admin", __name__, url_prefix="/admin")


@bp.before_request
def _staff_only():
    user = g.get("user")
    if not user:
        return redirect(url_for("auth.login", next=request.full_path))
    if user.state != "active" or not access.is_staff(user):
        abort(404)
    return None


def need(*roles):
    if not access.has_role(g.user, *roles):
        abort(403)


def render(template, **ctx):
    return render_template(template, roles=access.ROLES, **ctx)


def _like(q):
    return "%" + q.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"


@bp.route("/")
def home():
    return render("admin/home.html", s=stats.platform_overview(), to_review=len(validation.queue()),
                  late=len(validation.overdue_reviews()), pending_payments=len(payments.pending()),
                  withdrawals=len(gpu.withdrawals(status="requested")),
                  verifications=Session.scalar(select(func.count()).select_from(VerificationRecord)
                                               .where(VerificationRecord.status == "pending")) or 0,
                  top=search.top_terms(), zero=search.zero_result_terms())


# ------------------------------------------------------------------ validations Y-GPU (§19, §27.2)
@bp.route("/validations", methods=["GET", "POST"])
def validations():
    need("admin", "moderator")
    if request.method == "POST":
        f = request.form
        if f.get("action") == "retry":
            validation.retry(g.user, f.get("req_id"))
            flash("Demande relancée.", "success")
        else:
            validation.review(g.user, f.get("req_id"), f.get("decision"), f.get("note"))
            flash("Décision enregistrée.", "success")
        return redirect(url_for("admin.validations"))
    queue = validation.queue()
    entities = {r.id: validation.handler(r.entity_type).load(r.entity_id) for r in queue}
    recent = Session.scalars(select(ValidationRequest).where(ValidationRequest.status == "decided")
                             .order_by(ValidationRequest.decided_at.desc()).limit(40)).all()
    return render("admin/validations.html", queue=queue, entities=entities,
                  results={r.id: validation.results_of(r) for r in queue}, recent=recent,
                  late={r.id for r in validation.overdue_reviews()})


@bp.route("/validations/<req_id>")
def validation_detail(req_id):
    need("admin", "moderator")
    req = Session.get(ValidationRequest, req_id) or abort(404)
    h = validation.handler(req.entity_type)
    entity = h.load(req.entity_id)
    return render("admin/validation.html", req=req, entity=entity, results=validation.results_of(req),
                  versions=validation.versions(req.entity_type, req.entity_id),
                  payload=h.validation_payload(entity) if entity else {},
                  owner=Session.get(User, req.owner_id))


# ------------------------------------------------------------------ annonces et boutiques (§27.3, §27.4)
@bp.route("/annonces", methods=["GET", "POST"])
def listings():
    need("admin", "moderator", "support")
    if request.method == "POST":
        need("admin", "moderator")
        f = request.form
        if f.get("kind") == "vehicle":
            vehicles.moderate(g.user, f.get("id"), f.get("action"), f.get("reason"))
        elif f.get("kind") == "part":
            parts.moderate(g.user, f.get("id"), f.get("action"), f.get("reason"))
        elif f.get("kind") == "history":
            vehicles.verify_history(g.user, f.get("id"))
        else:
            abort(400)
        flash("Annonce mise à jour.", "success")
        return redirect(url_for("admin.listings", type=f.get("kind"), q=f.get("q", "")))
    kind = request.args.get("type", "vehicle")
    q = (request.args.get("q") or "").strip()[:60]
    status = request.args.get("statut") or None
    if kind == "part":
        query = select(Part).order_by(Part.updated_at.desc()).limit(200)
        if q:
            query = query.where(or_(Part.name.ilike(_like(q), escape="\\"), Part.manufacturer_reference.ilike(
                _like(q), escape="\\")))
        if status:
            query = query.where(Part.status == status)
        labels = parts.STATUS
    else:
        query = select(Vehicle).order_by(Vehicle.updated_at.desc()).limit(200)
        if q:
            query = query.where(or_(Vehicle.brand.ilike(_like(q), escape="\\"), Vehicle.model.ilike(_like(q), escape="\\")))
        if status:
            query = query.where(Vehicle.status == status)
        labels = vehicles.STATUS
    return render("admin/listings.html", rows=Session.scalars(query).all(), kind=kind, q=q, status=status or "",
                  labels=labels, counts=(parts if kind == "part" else vehicles).counts_by_status())


@bp.route("/boutiques", methods=["GET", "POST"])
def shop_list():
    need("admin", "moderator", "support")
    if request.method == "POST":
        need("admin", "moderator")
        shops.moderate(g.user, request.form.get("shop_id"), request.form.get("status"), request.form.get("reason"))
        flash("Boutique mise à jour.", "success")
        return redirect(url_for("admin.shop_list", q=request.form.get("q", "")))
    q = (request.args.get("q") or "").strip()[:60]
    query = select(Shop).order_by(Shop.created_at.desc()).limit(200)
    if q:
        query = query.where(or_(Shop.name.ilike(_like(q), escape="\\"), Shop.city.ilike(_like(q), escape="\\")))
    return render("admin/shops.html", rows=Session.scalars(query).all(), q=q, STATUS=shops.STATUS)


# ------------------------------------------------------------------ confiance (§18)
@bp.route("/signalements", methods=["GET", "POST"])
def reports():
    need("admin", "moderator")
    if request.method == "POST":
        trust.handle_report(g.user, request.form.get("report_id"), request.form.get("status"),
                            request.form.get("resolution"))
        flash("Signalement mis à jour.", "success")
        return redirect(url_for("admin.reports"))
    status = request.args.get("statut") or None
    rows = trust.reports(status)
    return render("admin/reports.html", rows=rows, status=status or "", targets=trust.REPORT_TARGETS,
                  reasons=referentials.mapping("report_reason"),
                  reporters={u.id: u for u in Session.scalars(select(User).where(
                      User.id.in_({r.reporter_id for r in rows} or {""})))})


@bp.route("/evaluations", methods=["GET", "POST"])
def reviews():
    need("admin", "moderator")
    if request.method == "POST":
        trust.moderate_review(g.user, request.form.get("review_id"), request.form.get("action"),
                              request.form.get("note"))
        flash("Évaluation modérée.", "success")
        return redirect(url_for("admin.reviews"))
    rows = Session.scalars(select(Review).order_by(Review.created_at.desc()).limit(200)).all()
    ids = {r.author_id for r in rows} | {r.target_user_id for r in rows}
    return render("admin/reviews.html", rows=rows,
                  users={u.id: u for u in Session.scalars(select(User).where(User.id.in_(ids or {""})))})


@bp.route("/verifications", methods=["GET", "POST"])
def verifications():
    need("admin", "moderator")
    if request.method == "POST":
        trust.review_verification(g.user, request.form.get("rec_id"), request.form.get("status"),
                                  request.form.get("note"))
        flash("Vérification traitée.", "success")
        return redirect(url_for("admin.verifications"))
    rows = Session.scalars(select(VerificationRecord).order_by(VerificationRecord.status != "pending",
                                                               VerificationRecord.created_at.desc()).limit(200)).all()
    return render("admin/verifications.html", rows=rows, types=trust.VERIFICATIONS,
                  users={u.id: u for u in Session.scalars(select(User).where(
                      User.id.in_({r.user_id for r in rows} or {""})))})


# ------------------------------------------------------------------ référentiels, forfaits, paramètres (§27.5)
@bp.route("/referentiels", methods=["GET", "POST"])
def referentials_page():
    need("admin", "moderator")
    kind = request.values.get("kind") or "vehicle_category"
    if kind not in referentials.KINDS:
        abort(404)
    if request.method == "POST":
        f = request.form
        if f.get("ref") == "plan":
            need("admin")
            referentials.save_plan(g.user, f.get("id"), f)
        else:
            referentials.save_entry(g.user, kind, f, f.get("id") or None)
        flash("Référentiel mis à jour.", "success")
        return redirect(url_for("admin.referentials_page", kind=kind))
    return render("admin/referentials.html", kind=kind, kinds=referentials.KINDS,
                  rows=referentials.entries(kind, active_only=False), plans=referentials.plans(active_only=False),
                  types=referentials.PLAN_TYPES, brands=referentials.entries("brand", active_only=False))


@bp.route("/parametres", methods=["GET", "POST"])
def settings_page():
    need("admin", "moderator", "accountant")
    if request.method == "POST":
        need("admin")
        try:
            data = json.loads(request.form.get("data") or "")
        except ValueError:
            raise DomainError("JSON invalide.")
        settings.publish(g.user, data, request.form.get("note"))
        flash("Nouvelle version des paramètres publiée.", "success")
        return redirect(url_for("admin.settings_page"))
    return render("admin/settings.html", current=json.dumps(settings.current(), indent=2, ensure_ascii=False),
                  versions=settings.versions())


# ------------------------------------------------------------------ paiements, frais, retraits GPU (§27.5)
@bp.route("/paiements", methods=["GET", "POST"])
def payments_page():
    need("admin", "accountant")
    if request.method == "POST":
        f = request.form
        if f.get("action") == "confirm":
            payments.confirm_by_staff(g.user, f.get("payment_id"), f.get("reference"))
            flash("Paiement confirmé.", "success")
        elif f.get("action") == "waive":
            subscriptions.waive(g.user, f.get("charge_id"), f.get("reason"))
            flash("Frais annulé.", "success")
        elif f.get("action") == "withdrawal":
            gpu.process_withdrawal(g.user, f.get("withdrawal_id"), f.get("outcome"), f.get("receipt", ""),
                                   f.get("note", ""))
            flash("Retrait traité.", "success")
        return redirect(url_for("admin.payments_page"))
    pending, wds = payments.pending(), gpu.withdrawals()
    due = Session.scalars(select(PublicationCharge).where(PublicationCharge.status == "due")
                          .order_by(PublicationCharge.due_at).limit(200)).all()
    ids = {p.payer_user_id for p in pending} | {w.user_id for w in wds} | {c.user_id for c in due}
    return render("admin/payments.html", pending=pending, methods=payments.METHODS, withdrawals=wds, due=due,
                  recent=payments.all_payments(100), now=utcnow(),
                  users={u.id: u for u in Session.scalars(select(User).where(User.id.in_(ids or {""})))})


# ------------------------------------------------------------------ comptabilité (plateforme et professionnels)
@bp.route("/comptabilite", methods=["GET", "POST"])
def accounting():
    need("admin", "accountant")
    if request.method == "POST":
        f = request.form
        op = f.get("op")
        params = {"close": {"day": f.get("day")}, "integrity": {},
                  "reverse": {"seq": f.get("seq"), "reason": f.get("reason")},
                  "resolve": {"id": f.get("id"), "status": f.get("status"), "resolution": f.get("resolution")},
                  "declare": {"day": f.get("day"), "account": f.get("account"), "amount": f.get("amount")}}.get(op)
        if params is None:
            abort(400)
        accounting_client.call(op, params, g.user)
        flash("Opération comptable effectuée.", "success")
        return redirect(url_for("admin.accounting", scope_id=f.get("scope_id", "")))
    filters = accounting_client.scope_filters(g.user, {"scope_id": request.args.get("scope_id")})
    params = {"start": request.args.get("start"), "end": request.args.get("end"), **filters}
    names = {s.id: s.name for s in Session.scalars(select(Shop))}
    names.update({f"user:{u.id}": u.display_name for u in Session.scalars(select(User).where(User.role.in_(
        tuple(access.PRO_ROLES))))})
    names["platform"] = "Plateforme Y-Motors"
    return render("admin/accounting.html", data=accounting_client.call("dashboard", params, g.user),
                  report=accounting_client.call("report", {**params, "group_by": "scope_id"}, g.user),
                  journal=accounting_client.call("journal", {"limit": 100, **filters}, g.user),
                  anomalies=accounting_client.call("anomalies", {}, g.user),
                  closures=accounting_client.call("closures", {}, g.user), names=names, params=params,
                  status=accounting_client.call("status", {}, g.user))


# ------------------------------------------------------------------ équipe, comptes, audit, observabilité
@bp.route("/equipe", methods=["GET", "POST"])
def team():
    need("admin")
    if request.method == "POST":
        f = request.form
        if f.get("action") == "invite":
            expires = None
            if f.get("expires_on"):
                from datetime import datetime
                try:
                    expires = datetime.strptime(f["expires_on"], "%Y-%m-%d")
                except ValueError:
                    raise DomainError("Date d'expiration invalide.")
            identity.invite_staff(g.user, f.get("email"), f.get("role"), "global", None, base_url(), expires)
            flash("Rôle attribué.", "success")
        elif f.get("action") == "revoke":
            identity.revoke_role(g.user, f.get("assignment_id"))
            flash("Rôle retiré.", "success")
        return redirect(url_for("admin.team"))
    rows = Session.scalars(select(RoleAssignment).where(RoleAssignment.active.is_(True))
                           .order_by(RoleAssignment.created_at)).all()
    return render("admin/team.html", rows=rows, users={r.user_id: Session.get(User, r.user_id) for r in rows})


@bp.route("/comptes", methods=["GET", "POST"])
def users():
    need("admin", "support", "moderator")
    if request.method == "POST":
        need("admin", "moderator")
        identity.set_account_state(g.user, request.form.get("user_id"), request.form.get("state"),
                                   request.form.get("reason"))
        flash("Compte mis à jour.", "success")
        return redirect(url_for("admin.users", q=request.form.get("q", "")))
    q = (request.args.get("q") or "").strip()[:80].lower()
    role = request.args.get("role") or None
    query = select(User).order_by(User.created_at.desc()).limit(150)
    if q:
        query = query.where(or_(func.lower(User.email).like(_like(q), escape="\\"),
                                func.lower(User.pseudo).like(_like(q), escape="\\")))
    if role:
        query = query.where(User.role == role)
    return render("admin/users.html", rows=Session.scalars(query).all(), q=q, role=role or "",
                  states=identity.STATES, account_roles=access.ACCOUNT_ROLES)


@bp.route("/audit")
def audit_log():
    need("admin", "accountant")
    return render("admin/audit.html", rows=Session.scalars(select(AuditLog).order_by(AuditLog.created_at.desc())
                                                          .limit(300)).all())


@bp.route("/observabilite", methods=["GET", "POST"])
def observability():
    need("admin", "support")
    from ..services import platform
    if request.method == "POST":
        if not access.has_role(g.user, "admin"):
            abort(403)
        platform.request_action(g.user, request.form.get("action", ""), request.form.get("name", ""))
        flash("Demande transmise au worker de sauvegarde.", "success")
        return redirect(url_for("admin.observability"))
    since = utcnow() - timedelta(hours=24)
    api = Session.execute(select(ApiRequestLog.status_code, func.count(), func.avg(ApiRequestLog.duration_ms))
                          .where(ApiRequestLog.created_at >= since).group_by(ApiRequestLog.status_code)).all()
    vstats = Session.execute(select(ValidationRequest.status, func.count()).group_by(ValidationRequest.status)).all()
    return render("admin/observability.html", backups=platform.overview(), can_run_backups=access.has_role(g.user, "admin"), acc_backups=_safe_backups() if access.has_role(g.user, "admin") else None, api=api, validation_stats=vstats,
                  jobs=Session.scalars(select(JobRun).order_by(JobRun.started_at.desc()).limit(20)).all(),
                  outbox=Session.scalar(select(func.count()).select_from(OutboxEvent)) or 0,
                  last_events=Session.scalars(select(OutboxEvent).order_by(OutboxEvent.seq.desc()).limit(30)).all(),
                  accounting=accounting_client.call("status", {}, g.user) if access.has_role(g.user, "admin")
                  else None)


def _safe_backups():
    try:
        return accounting_client.call("backups", {}, g.user)
    except Exception:
        return None
