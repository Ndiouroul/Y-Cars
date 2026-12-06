"""Tableaux de bord professionnels (§26) : concessionnaire, vendeur de pièces, chauffeur, mécanicien.

Chaque route vérifie la permission du rôle et l'appartenance de la ressource (services/access.owned) :
un professionnel ne voit et ne modifie que ses propres boutiques, annonces, stocks et réservations.
"""
import secrets

from flask import Blueprint, abort, flash, g, redirect, render_template, request, url_for

from ..db import Session
from ..models import User
from ..services import (access, accounting_client, bookings, business, local, messaging, parts, payments, profiles,
                        referentials, requests, shops, stats, subscriptions, trust, validation, vehicles)
from ..utils import DomainError
from .helpers import base_url, operational_required

bp = Blueprint("pro", __name__, url_prefix="/pro")


@bp.before_request
@operational_required
def _guard():
    if not g.user.is_pro:
        abort(403)


def _back(endpoint, **kw):
    return redirect(url_for(endpoint, **kw))


@bp.app_context_processor
def _ctx():
    return {"PRO_ROLES": access.PRO_ROLES, "can": lambda perm: access.can(getattr(g, "user", None), perm)}


# ------------------------------------------------------------------ vue générale
@bp.route("/")
def dashboard():
    user = g.user
    data = {"usage": subscriptions.usage(user) if subscriptions.plan_type(user) else None,
            "stats": stats.overview(user, 30), "unread": messaging.unread_total(user),
            "bookings": bookings.of_provider(user)[:8] if access.can(user, "bookings.provide") else [],
            "requests": requests.for_provider(user)[:8], "rating": trust.summary(user.id),
            "completion": profiles.completion(user), "missing": profiles.missing(user),
            "profile": profiles.get(user), "validation": validation.latest("profile", profiles.get(user).id)}
    if user.role == "dealer":
        data["vehicles"] = vehicles.mine(user)
    if user.role == "parts_seller":
        data["parts"] = parts.mine(user)
        data["low_stock"] = [(p, l) for p in data["parts"] for l in p.shop_links
                             if l.alert_threshold and l.stock_quantity <= l.alert_threshold]
    if user.role in ("dealer", "parts_seller"):
        data["shops"] = shops.mine(user)
    return render_template("pro/dashboard.html", **data, VSTATUS=vehicles.STATUS, PSTATUS=parts.STATUS,
                           BSTATUS=bookings.STATUS, TYPES=requests.TYPES, AVAILABILITY=profiles.AVAILABILITY)


@bp.route("/disponibilites", methods=["GET", "POST"])
def availability():
    """Disponibilité du chauffeur / mécanicien (§14.4) et périodes bloquées."""
    access.require_perm(g.user, "availability.manage")
    if request.method == "POST":
        action = request.form.get("action")
        if action == "status":
            profiles.set_availability(g.user, request.form.get("status"))
            flash("Disponibilité mise à jour.", "success")
        elif action == "block":
            bookings.block(g.user, request.form.get("resource_type") or "user",
                           request.form.get("resource_id") or g.user.id, request.form.get("start_at"),
                           request.form.get("end_at"), request.form.get("note"))
            flash("Période bloquée.", "success")
        elif action == "unblock":
            bookings.unblock(g.user, request.form.get("slot_id"))
            flash("Période libérée.", "success")
        return _back("pro.availability")
    blocked, busy = bookings.slots("user", g.user.id, 120)
    rentals = [v for v in vehicles.mine(g.user) if v.commercial_mode in ("rent", "both")] \
        if g.user.role == "dealer" else []
    vehicle_slots = {v.id: bookings.slots("vehicle", v.id, 120) for v in rentals}
    return render_template("pro/availability.html", profile=profiles.get(g.user), blocked=blocked, busy=busy,
                           AVAILABILITY=profiles.AVAILABILITY, rentals=rentals, vehicle_slots=vehicle_slots)


# ------------------------------------------------------------------ boutiques (§8)
@bp.route("/boutiques")
def shop_list():
    access.require_perm(g.user, "shops.manage")
    return render_template("pro/shops.html", rows=shops.mine(g.user, include_closed=True), STATUS=shops.STATUS,
                           usage=subscriptions.usage(g.user))


@bp.route("/boutiques/nouvelle", methods=["GET", "POST"])
@bp.route("/boutiques/<shop_id>", methods=["GET", "POST"])
def shop_edit(shop_id=None):
    access.require_perm(g.user, "shops.manage")
    shop = shops.get_own(g.user, shop_id) if shop_id else None
    if request.method == "POST":
        if request.form.get("action") == "close":
            shops.close(g.user, shop_id)
            flash("Boutique fermée : ses emplacements de forfait sont libérés.", "success")
            return _back("pro.shop_list")
        shop = shops.save(g.user, request.form, request.files, shop_id)
        flash("Boutique enregistrée et transmise à la validation." if shop.validation_status == "pending"
              else "Boutique enregistrée.", "success")
        return _back("pro.shop_edit", shop_id=shop.id)
    products = shops.products(shop) if shop else ([], [])
    return render_template("pro/shop_edit.html", shop=shop, days=shops.DAYS, fmt=shops.format_hours,
                           STATUS=shops.STATUS, products=products,
                           validation=validation.latest("shop", shop.id) if shop else None)


# ------------------------------------------------------------------ véhicules (§9)
@bp.route("/vehicules")
def vehicle_list():
    access.require_perm(g.user, "vehicles.manage")
    status = request.args.get("statut") or None
    return render_template("pro/vehicles.html", rows=vehicles.mine(g.user, status), STATUS=vehicles.STATUS,
                           status=status, usage=subscriptions.usage(g.user), MODES=vehicles.MODES)


def _vehicle_ctx(v, section):
    cat = referentials.category(v.category) if v else None
    return {"v": v, "section": section, "SECTIONS": vehicles.SECTIONS, "SECTION_STATES": vehicles.SECTION_STATES,
            "STATUS": vehicles.STATUS, "MODES": vehicles.MODES, "categories": referentials.entries("vehicle_category"),
            "brands": referentials.entries("brand"), "models": referentials.models_by_brand(),
            "tech_fields": referentials.category_fields(v.category, "technical") if v else [],
            "cond_fields": referentials.category_fields(v.category, "condition") if v else [],
            "usage_unit": (cat.data or {}).get("usage_unit", "km") if cat else "km",
            "my_shops": shops.mine(g.user), "history": vehicles.history(v.id) if v else [],
            "HISTORY_KINDS": vehicles.HISTORY_KINDS, "transitions": vehicles.OWNER_TRANSITIONS.get(v.status, set())
            if v else set(), "validation": validation.latest("vehicle", v.id) if v else None,
            "results": validation.results_of(validation.latest("vehicle", v.id)) if v and
            validation.latest("vehicle", v.id) else [], "payment_methods": business.METHODS,
            "versions": validation.versions("vehicle", v.id) if v else []}


@bp.route("/vehicules/nouveau", methods=["GET", "POST"])
def vehicle_new():
    access.require_perm(g.user, "vehicles.manage")
    if request.method == "POST":
        v, errors = vehicles.save_section(g.user, "general", request.form)
        flash("Informations générales enregistrées." + (f" À compléter : {', '.join(errors)}." if errors else ""),
              "success" if not errors else "info")
        return _back("pro.vehicle_edit", vehicle_id=v.id, section="technical")
    return render_template("pro/vehicle_edit.html", **_vehicle_ctx(None, "general"))


@bp.route("/vehicules/<vehicle_id>", methods=["GET", "POST"])
def vehicle_edit(vehicle_id):
    access.require_perm(g.user, "vehicles.manage")
    section = request.values.get("section") or "general"
    if request.method == "POST":
        action = request.form.get("action", "section")
        if action == "section":
            v, errors = vehicles.save_section(g.user, section, request.form, request.files, vehicle_id)
            flash(f"{vehicles.SECTIONS[section]} : " + ("validé." if not errors else f"à compléter — {', '.join(errors)}."),
                  "success" if not errors else "info")
            order = list(vehicles.SECTIONS)
            if not errors and order.index(section) < len(order) - 1:
                section = order[order.index(section) + 1]
        elif action == "submit":
            vehicles.submit(g.user, vehicle_id)
            flash("Annonce soumise à la validation intelligente.", "success")
        elif action == "shops":
            overrides = {sid: request.form.get(f"price_{sid}", "") for sid in request.form.getlist("shop_ids")}
            vehicles.set_shops(g.user, vehicle_id, request.form.getlist("shop_ids"), overrides)
            flash("Boutiques mises à jour.", "success")
            section = "shops"
        elif action == "shop_availability":
            vehicles.set_shop_availability(g.user, vehicle_id, request.form.get("shop_id"), request.form.get("status"))
            section = "shops"
        elif action == "publish":
            vehicles.publish_by_owner(g.user, vehicle_id)
            flash("Annonce publiée.", "success")
        elif action == "status":
            vehicles.change_status(g.user, vehicle_id, request.form.get("status"), request.form.get("reason", ""))
            flash("Statut mis à jour.", "success")
        elif action == "sale":
            vehicles.record_sale(g.user, vehicle_id, request.form.get("amount"), request.form.get("method"),
                                 request.form.get("shop_id") or None)
            flash("Vente enregistrée dans votre comptabilité.", "success")
        elif action == "history":
            vehicles.add_history(g.user, vehicle_id, request.form, request.files)
            flash("Événement ajouté à l'historique.", "success")
            section = "history"
        return _back("pro.vehicle_edit", vehicle_id=vehicle_id, section=section)
    v = vehicles.get_own(g.user, vehicle_id)
    return render_template("pro/vehicle_edit.html", **_vehicle_ctx(v, section))


# ------------------------------------------------------------------ pièces (§10)
@bp.route("/pieces")
def part_list():
    access.require_perm(g.user, "parts.manage")
    status = request.args.get("statut") or None
    return render_template("pro/parts.html", rows=parts.mine(g.user, status), STATUS=parts.STATUS, status=status,
                           usage=subscriptions.usage(g.user), total=parts.total_stock)


def _part_ctx(p):
    latest = validation.latest("part", p.id) if p else None
    return {"p": p, "STATUS": parts.STATUS, "CONDITIONS": parts.CONDITIONS, "MOVEMENTS": parts.MOVEMENTS,
            "categories": referentials.entries("part_category"), "brands": referentials.entries("brand"),
            "vehicle_categories": referentials.entries("vehicle_category"), "my_shops": shops.mine(g.user),
            "movements": parts.movements(p) if p else [], "validation": latest,
            "results": validation.results_of(latest) if latest else [],
            "transitions": parts.OWNER_TRANSITIONS.get(p.status, set()) if p else set(),
            "payment_methods": business.METHODS, "missing": parts._missing(p) if p else []}


@bp.route("/pieces/nouvelle", methods=["GET", "POST"])
@bp.route("/pieces/<part_id>", methods=["GET", "POST"])
def part_edit(part_id=None):
    access.require_perm(g.user, "parts.manage")
    if request.method == "POST":
        action = request.form.get("action", "save")
        if action == "save":
            p, missing = parts.save(g.user, request.form, request.files, part_id)
            flash("Fiche enregistrée." + (f" À compléter : {', '.join(missing)}." if missing else ""),
                  "success" if not missing else "info")
            return _back("pro.part_edit", part_id=p.id)
        if action == "submit":
            parts.submit(g.user, part_id)
            flash("Pièce soumise à la validation intelligente.", "success")
        elif action == "shops":
            parts.set_shops(g.user, part_id, request.form.getlist("shop_ids"))
            flash("Boutiques mises à jour.", "success")
        elif action == "link":
            parts.update_link(g.user, part_id, request.form.get("shop_id"), request.form)
            flash("Réglages de la boutique enregistrés.", "success")
        elif action == "stock":
            parts.move_stock(g.user, part_id, request.form.get("shop_id"), request.form.get("kind"),
                             request.form.get("quantity"), request.form.get("reason", ""),
                             request.form.get("unit_amount") or None, request.form.get("method") or "cash",
                             reference=f"web:{request.form.get('idem')}" if request.form.get("idem") else None)
            flash("Mouvement de stock enregistré.", "success")
        elif action == "publish":
            parts.publish_by_owner(g.user, part_id)
            flash("Pièce publiée.", "success")
        elif action == "status":
            parts.change_status(g.user, part_id, request.form.get("status"), request.form.get("reason", ""))
            flash("Statut mis à jour.", "success")
        return _back("pro.part_edit", part_id=part_id)
    p = parts.get_own(g.user, part_id) if part_id else None
    return render_template("pro/part_edit.html", **_part_ctx(p), idem=secrets.token_hex(12))


@bp.route("/stocks")
def stock():
    access.require_perm(g.user, "stock.manage")
    rows = [(p, l) for p in parts.mine(g.user) if p.status != "archived" for l in p.shop_links]
    shop_id = request.args.get("boutique")
    if shop_id:
        rows = [(p, l) for p, l in rows if l.shop_id == shop_id]
    return render_template("pro/stock.html", rows=rows, my_shops=shops.mine(g.user), shop_id=shop_id,
                           MOVEMENTS=parts.MOVEMENTS, STATUS=parts.STATUS, idem=secrets.token_hex(12))


# ------------------------------------------------------------------ demandes reçues (§15)
@bp.route("/demandes")
def request_list():
    access.require_perm(g.user, "requests.respond")
    return render_template("pro/requests.html", rows=requests.for_provider(g.user), TYPES=requests.TYPES,
                           STATUS=requests.STATUS)


@bp.route("/demandes/<request_id>", methods=["GET", "POST"])
def request_detail(request_id):
    access.require_perm(g.user, "requests.respond")
    r = requests.get_for_provider(g.user, request_id)
    if request.method == "POST":
        requests.respond(g.user, r.id, request.form.get("kind"), request.form.get("text"), request.form.get("price"))
        flash("Réponse envoyée au client.", "success")
        return _back("pro.request_detail", request_id=r.id)
    from sqlalchemy import select
    from ..models import ServiceResponse
    mine = Session.scalar(select(ServiceResponse).where(ServiceResponse.request_id == r.id,
                                                        ServiceResponse.provider_id == g.user.id))
    my_quotes = [q for q in requests.quotes_for(g.user) if q.request_id == r.id]
    return render_template("pro/request.html", r=r, mine=mine, quotes=my_quotes, TYPES=requests.TYPES,
                           STATUS=requests.STATUS, KINDS=requests.RESPONSE_KINDS, QSTATUS=requests.QUOTE_STATUS,
                           customer=Session.get(User, r.customer_id))


@bp.route("/devis/nouveau", methods=["POST"])
def quote_new():
    """Devis rattaché à une demande diffusée au professionnel, ou à une conversation dont il est participant."""
    access.require_perm(g.user, "requests.respond")
    send_now = request.form.get("send_now") == "1"
    if request.form.get("request_id"):
        r = requests.get_for_provider(g.user, request.form.get("request_id"))
        q = requests.create_quote(g.user, request.form, r.customer_id, request=r, send_now=send_now)
    else:
        conv_id = request.form.get("conversation_id")
        messaging.check_participant(g.user, conv_id)
        from ..models import Conversation
        conv = Session.get(Conversation, conv_id)
        other = next((p.user_id for p in conv.participants if p.user_id != g.user.id), None)
        q = requests.create_quote(g.user, request.form, other, send_now=send_now)
    flash(f"Devis {q.number} {'envoyé' if q.status == 'sent' else 'enregistré en brouillon'}.", "success")
    return redirect(url_for("public.quote", quote_id=q.id))


# ------------------------------------------------------------------ forfait, frais, paiements (§11)
@bp.route("/forfait", methods=["GET", "POST"])
def plan():
    access.require_perm(g.user, "subscription.manage")
    if request.method == "POST":
        action = request.form.get("action")
        if action == "change":
            subscriptions.change_plan(g.user, request.form.get("code"), request.form.get("reason", ""))
            flash("Forfait modifié.", "success")
        elif action == "pay":
            pay = payments.pay_charges(g.user, request.form.getlist("charge_ids"), request.form.get("method"),
                                       request.form.get("note", ""))
            if pay.status == "confirmed":
                flash(f"Paiement confirmé — reçu {pay.receipt_number}.", "success")
            elif pay.method in payments.MOBILE:
                flash(f"Paiement {pay.reference} en attente : réglez {pay.amount} FCFA avec "
                      f"{payments.METHODS[pay.method]} en indiquant la référence {pay.reference}.", "info")
            else:
                flash(f"Paiement {pay.reference} enregistré : il sera confirmé par la comptabilité Y-Motors.", "info")
        elif action == "cancel_payment":
            payments.cancel(g.user, request.form.get("payment_id"))
            flash("Paiement annulé.", "success")
        return _back("pro.plan")
    usage = subscriptions.usage(g.user)
    from ..services import gpu
    return render_template("pro/plan.html", usage=usage, plans=referentials.plans(subscriptions.plan_type(g.user)),
                           charges=subscriptions.charges(g.user), payments_list=payments.of_user(g.user),
                           history=subscriptions.history(g.user), METHODS=payments.METHODS,
                           gpu_balance=gpu.balance(g.user.id))


# ------------------------------------------------------------------ comptabilité et gestion (readme_cons §5.1)
@bp.route("/comptabilite", methods=["GET", "POST"])
def accounting():
    access.require_perm(g.user, "accounting.view")
    if request.method == "POST":
        business.record(g.user, request.form.get("kind"), request.form.get("amount"), request.form.get("method"),
                        request.form.get("label"), request.form.get("category") or "",
                        request.form.get("scope_id") or None,
                        reference=f"web:{request.form.get('idem')}" if request.form.get("idem") else None)
        flash("Opération enregistrée et comptabilisée.", "success")
        return _back("pro.accounting", scope_id=request.form.get("scope_id") or "")
    requested = {"scope_id": request.args.get("scope_id"), "start": request.args.get("start"),
                 "end": request.args.get("end")}
    filters = accounting_client.pro_filters(g.user, requested)
    data = accounting_client.call("dashboard", {"start": requested["start"], "end": requested["end"], **filters},
                                  g.user)
    journal = accounting_client.call("journal", {"limit": 100, **filters}, g.user)
    return render_template("pro/accounting.html", data=data, journal=journal, params=requested,
                           scopes=business.scopes(g.user), KINDS=business.KINDS, METHODS=business.METHODS,
                           CATEGORIES=business.CATEGORIES, entries=business.entries(g.user, requested["scope_id"]),
                           idem=secrets.token_hex(12))


@bp.route("/statistiques")
def statistics():
    try:
        days = int(request.args.get("jours", 30))
    except ValueError:
        days = 30
    return render_template("pro/stats.html", s=stats.overview(g.user, days), metrics=stats.METRICS,
                           BSTATUS=bookings.STATUS, QSTATUS=requests.QUOTE_STATUS)


@bp.route("/evaluations")
def reviews():
    return render_template("pro/reviews.html", rating=trust.summary(g.user.id),
                           criteria=trust.CRITERIA.get(g.user.role, {}))


# ------------------------------------------------------------------ appareils locaux (hors connexion)
@bp.route("/appareils", methods=["GET", "POST"])
def devices():
    access.require_perm(g.user, "devices.manage")
    token = None
    if request.method == "POST":
        if request.form.get("action") == "register":
            _, token = local.register_device(g.user, request.form.get("name"), request.form.get("shop_id") or None)
            flash("Appareil enregistré : copiez le jeton maintenant, il ne sera plus affiché.", "success")
        elif request.form.get("action") == "revoke":
            local.revoke_device(g.user, request.form.get("device_id"))
            flash("Appareil révoqué.", "success")
            return _back("pro.devices")
    return render_template("pro/devices.html", devices=local.devices(g.user), token=token, api_base=base_url(),
                           operations=local.OPERATIONS,
                           my_shops=shops.mine(g.user) if g.user.role in ("dealer", "parts_seller") else [])


__all__ = ["DomainError"]
