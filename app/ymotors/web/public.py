"""Pages publiques et espace client : recherche (5 domaines), annonces, boutiques, CV publics, comparaison,
favoris, assistant, messagerie, réservations, demandes, devis, évaluations, signalements, médias."""
import secrets

from flask import (Blueprint, abort, current_app, flash, g, redirect, render_template, request, send_file, session,
                   url_for)
from sqlalchemy import select

from ..db import Session
from ..models import MediaFile, Part, Profile, Shop, User, Vehicle
from ..services import (access, assistant, bookings, messaging, parts, profiles, referentials, requests,
                        search, shops, stats, storage, subscriptions, trust, vehicles)
from ..services import media as media_svc
from ..utils import DomainError, NotFound
from .helpers import RateLimiter, client_ip, idem_key, login_required, operational_required, safe_next

bp = Blueprint("public", __name__)
assistant_limiter = RateLimiter("assistant", limit=30, window=300)
view_limiter = RateLimiter("views", limit=1, window=3600)


def _view(owner_id, metric, subject_id, obj=None):
    """Une vue comptée par visiteur et par heure (aucune identité conservée)."""
    key = f"{client_ip()}:{subject_id}"
    if view_limiter.blocked(key) or (g.user and g.user.id == owner_id):
        return
    view_limiter.hit(key)
    stats.bump(owner_id, metric, subject_id)
    if obj is not None:
        obj.views = (obj.views or 0) + 1


def map_link(lat, lng, label=""):
    if lat is None or lng is None:
        return current_app.config["MAP_SEARCH_TEMPLATE"].format(q=label.replace(" ", "+"))
    return current_app.config["MAP_LINK_TEMPLATE"].format(lat=lat, lng=lng, q=label)


@bp.app_context_processor
def _ctx():
    return {"DOMAINS": search.DOMAINS, "map_link": map_link}


# ------------------------------------------------------------------ accueil et recherche (§12)
@bp.route("/")
def home():
    latest = Session.scalars(select(Vehicle).where(Vehicle.status == "published").order_by(
        Vehicle.published_at.desc()).limit(8)).all()
    latest_parts = Session.scalars(select(Part).where(Part.status == "published").order_by(
        Part.published_at.desc()).limit(8)).all()
    return render_template("public/home.html", latest=latest, latest_parts=latest_parts,
                           categories=referentials.entries("vehicle_category"),
                           part_categories=referentials.entries("part_category"),
                           brands=referentials.entries("brand"), suggestions=assistant.SUGGESTIONS)


@bp.route("/recherche")
@bp.route("/recherche/<domain>")
def results(domain=None):
    args = request.args.to_dict()
    wanted = args.pop("domain", None)
    if not domain:
        guess = search.parse_query(args.get("q", "")).get("domain") if args.get("q") else None
        target = wanted if wanted in search.DOMAINS else guess or "buy"
        return redirect(url_for("public.results", domain=target, **args))
    if domain not in search.DOMAINS:
        abort(404)
    res = search.search(domain, args)
    return render_template("public/results.html", res=res, domain=domain, args=args, sorts=search.SORTS,
                           categories=referentials.entries("vehicle_category"), brands=referentials.entries("brand"),
                           part_categories=referentials.entries("part_category"),
                           specializations=referentials.entries("specialization"),
                           licenses=referentials.entries("license"), fuels=referentials.FUEL,
                           gearboxes=referentials.GEARBOX, compare_ids=session.get("compare", []))


# ------------------------------------------------------------------ fiches publiques
@bp.route("/vehicules/<vehicle_id>")
def vehicle(vehicle_id):
    v = vehicles.public_vehicle(vehicle_id)
    _view(v.owner_user_id, "vehicle_view", v.id, v)
    cat = referentials.category(v.category)
    pub = v.public
    tech = [(label, pub["technical"].get(code)) for code, label, _t, _o in
            referentials.category_fields(v.category, "technical") if pub.get("technical", {}).get(code) not in (None, "")]
    cond = [(label, pub["condition"].get(code)) for code, label, _t, _o in
            referentials.category_fields(v.category, "condition") if pub.get("condition", {}).get(code) not in (None, "")]
    shop_list = [l for l in v.shop_links if l.shop.status == "active"]
    return render_template("public/vehicle.html", v=v, pub=pub, cat=cat, tech=tech, cond=cond, shop_links=shop_list,
                           seller=v.owner, rating=trust.summary(v.owner_user_id), history=vehicles.history(v.id),
                           history_kinds=vehicles.HISTORY_KINDS, favorite=trust.is_favorite(g.user, "vehicle", v.id),
                           calendar=bookings.calendar("vehicle", v.id) if v.commercial_mode in ("rent", "both") else None,
                           report_reasons=referentials.entries("report_reason"),
                           in_compare=v.id in session.get("compare", []))


@bp.route("/pieces/<part_id>")
def part(part_id):
    p = parts.public_part(part_id)
    _view(p.owner_user_id, "part_view", p.id, p)
    links = [l for l in p.shop_links if l.shop.status == "active"]
    return render_template("public/part.html", p=p, pub=p.public, links=links, seller=p.owner,
                           rating=trust.summary(p.owner_user_id), favorite=trust.is_favorite(g.user, "part", p.id),
                           categories=referentials.mapping("part_category"),
                           report_reasons=referentials.entries("report_reason"))


@bp.route("/boutiques/<slug>")
def shop(slug):
    s = shops.public_shop(slug)
    _view(s.owner_user_id, "shop_view", s.id, s)
    vs, ps = shops.products(s)
    return render_template("public/shop.html", s=s, pub=s.public, vehicles=vs, parts=ps, days=shops.DAYS,
                           is_open=shops.is_open(s), rating=trust.summary(s.owner_user_id),
                           favorite=trust.is_favorite(g.user, "shop", s.id),
                           report_reasons=referentials.entries("report_reason"))


@bp.route("/p/<username>")
def pro_profile(username):
    """CV dynamique public (§7.3) : uniquement l'instantané validé, jamais de numéro ni de position exacte."""
    user = profiles.public_profile(username)
    p = user.profile
    _view(user.id, "profile_view", p.id, p)
    shop_list = Session.scalars(select(Shop).where(Shop.owner_user_id == user.id, Shop.status == "active")).all()
    return render_template("public/profile.html", u=user, p=p, pub=p.public, location=profiles.public_location(p),
                           rating=trust.summary(user.id), shops=shop_list, badges=trust.badges(user),
                           criteria=trust.CRITERIA.get(user.role, {}), availability=profiles.AVAILABILITY,
                           favorite=trust.is_favorite(g.user, "profile", user.id),
                           calendar=bookings.calendar("user", user.id) if user.role in ("driver", "mechanic") else None,
                           report_reasons=referentials.entries("report_reason"),
                           specializations=referentials.mapping("specialization"))


@bp.route("/forfaits")
def plans():
    return render_template("public/plans.html", grid={t: referentials.plans(t) for t in referentials.PLAN_TYPES},
                           types=referentials.PLAN_TYPES)


# ------------------------------------------------------------------ comparaison et favoris (§23)
@bp.route("/comparer", methods=["GET", "POST"])
def compare():
    ids = list(session.get("compare", []))
    if request.method == "POST":
        vid = request.form.get("vehicle_id", "")
        if request.form.get("action") == "remove":
            ids = [i for i in ids if i != vid]
        elif request.form.get("action") == "clear":
            ids = []
        elif vid and vid not in ids:
            vehicles.public_vehicle(vid)
            if len(ids) >= 4:
                raise DomainError("Quatre véhicules au plus dans le comparateur.")
            ids.append(vid)
        session["compare"] = ids
        if request.form.get("back"):
            return redirect(safe_next(request.form["back"]) or url_for("public.compare"))
        return redirect(url_for("public.compare"))
    rows = search.compare(ids)
    return render_template("public/compare.html", rows=rows)


@bp.route("/favoris", methods=["GET", "POST"])
@login_required
def favorites():
    if request.method == "POST":
        added = trust.toggle_favorite(g.user, request.form.get("target_type"), request.form.get("target_id"))
        if added:
            owner = {"vehicle": Vehicle, "part": Part, "shop": Shop}.get(request.form.get("target_type"))
            obj = Session.get(owner, request.form.get("target_id")) if owner else None
            if obj:
                stats.bump(obj.owner_user_id, "favorite", obj.id)
        flash("Ajouté à vos favoris : vous serez prévenu des changements." if added else "Retiré de vos favoris.",
              "success")
        back = request.form.get("back") or ""
        return redirect(safe_next(back) or url_for("public.favorites"))
    return render_template("public/favorites.html", rows=trust.favorites(g.user))


# ------------------------------------------------------------------ assistant (§20)
def _assistant_ref():
    if g.user:
        return None
    ref = session.get("ai_ref")
    if not ref:
        ref = session["ai_ref"] = secrets.token_urlsafe(24)
    return ref


@bp.route("/assistant", methods=["GET", "POST"])
@bp.route("/assistant/<conv_id>", methods=["GET", "POST"])
def assistant_page(conv_id=None):
    ref = _assistant_ref()
    conv = assistant.get(conv_id, g.user, ref) if conv_id else None
    if request.method == "POST":
        assistant_limiter.check(g.user.id if g.user else client_ip())
        if request.form.get("action") == "new" or conv is None:
            conv = assistant.start(g.user, ref)
        if request.form.get("message"):
            assistant.send(conv, request.form.get("message"), g.user)
        return redirect(url_for("public.assistant_page", conv_id=conv.id))
    return render_template("public/assistant.html", conv=conv, msgs=assistant.messages(conv) if conv else [],
                           history=assistant.conversations(g.user, ref), suggestions=assistant.SUGGESTIONS)


# ------------------------------------------------------------------ messagerie (§16)
@bp.route("/contacter/<context_type>/<context_id>", methods=["POST"])
@operational_required
def contact(context_type, context_id):
    conv = messaging.start(g.user, context_type, context_id, request.form.get("content"),
                           recipient_id=request.form.get("recipient_id"))
    owner_model = {"vehicle": Vehicle, "part": Part, "shop": Shop}.get(context_type)
    if owner_model:
        obj = Session.get(owner_model, context_id)
        stats.bump(obj.owner_user_id, "contact", obj.id)
    elif context_type == "profile":
        stats.bump(context_id, "contact", "")
    flash("Message envoyé.", "success")
    return redirect(url_for("public.conversation", conv_id=conv.id))


@bp.route("/messages")
@operational_required
def inbox():
    archived = request.args.get("archives") == "1"
    return render_template("public/inbox.html", rows=messaging.inbox(g.user, archived), archived=archived)


@bp.route("/messages/<conv_id>", methods=["GET", "POST"])
@operational_required
def conversation(conv_id):
    if request.method == "POST":
        action = request.form.get("action", "send")
        if action == "send":
            messaging.send(g.user, conv_id, request.form.get("content"))
        elif action in ("archive", "unarchive"):
            messaging.set_archived(g.user, conv_id, action == "archive")
        elif action in ("block", "unblock"):
            messaging.set_blocked(g.user, conv_id, action == "block")
        elif action == "delete":
            messaging.delete_message(g.user, request.form.get("message_id"))
        return redirect(url_for("public.conversation", conv_id=conv_id))
    conv, msgs, read_by_other, part, others = messaging.thread(g.user, conv_id)
    return render_template("public/conversation.html", conv=conv, msgs=msgs, read_by_other=read_by_other, part=part,
                           others=others, contexts=messaging.CONTEXTS,
                           report_reasons=referentials.entries("report_reason"))


# ------------------------------------------------------------------ réservations (§22)
@bp.route("/reserver/<resource_type>/<resource_id>", methods=["POST"])
@operational_required
def book(resource_type, resource_id):
    b = bookings.request(g.user, resource_type, resource_id, request.form, idem_key())
    stats.bump(b.provider_id, "booking_request", resource_id)
    flash(f"Demande de réservation {b.number} envoyée.", "success")
    return redirect(url_for("public.booking", booking_id=b.id))


@bp.route("/reservations")
@operational_required
def my_bookings():
    return render_template("public/bookings.html", mine=bookings.of_customer(g.user),
                           received=bookings.of_provider(g.user) if access.can(g.user, "bookings.provide") else [],
                           STATUS=bookings.STATUS)


@bp.route("/reservations/<booking_id>", methods=["GET", "POST"])
@operational_required
def booking(booking_id):
    if request.method == "POST":
        bookings.act(g.user, booking_id, request.form.get("to"), request.form.get("reason", ""))
        flash("Réservation mise à jour.", "success")
        return redirect(url_for("public.booking", booking_id=booking_id))
    b = bookings.get_for(g.user, booking_id)
    target = Session.get(Vehicle, b.resource_id) if b.resource_type == "vehicle" else Session.get(User, b.resource_id)
    is_provider = g.user.id == b.provider_id
    return render_template("public/booking.html", b=b, target=target, events=bookings.events(b), STATUS=bookings.STATUS,
                           is_provider=is_provider,
                           allowed=(bookings.PROVIDER_TRANSITIONS if is_provider else bookings.CUSTOMER_TRANSITIONS)
                           .get(b.status, set()), customer=Session.get(User, b.customer_id),
                           provider=Session.get(User, b.provider_id),
                           can_review=(not is_provider and b.status == "completed"))


# ------------------------------------------------------------------ demandes et devis (§15, §25)
@bp.route("/demandes")
@operational_required
def my_requests():
    return render_template("public/requests.html", rows=requests.mine(g.user), STATUS=requests.STATUS,
                           TYPES=requests.TYPES)


@bp.route("/demandes/nouvelle", methods=["GET", "POST"])
@operational_required
def new_request():
    if request.method == "POST":
        r = requests.create(g.user, request.form, idem_key())
        flash(f"Demande {r.number} publiée auprès des professionnels de votre zone.", "success")
        return redirect(url_for("public.request_detail", request_id=r.id))
    return render_template("public/request_new.html", TYPES=requests.TYPES, stype=request.args.get("type", ""),
                           brands=referentials.entries("brand"), licenses=referentials.entries("license"),
                           specializations=referentials.entries("specialization"),
                           categories=referentials.entries("vehicle_category"), idem=secrets.token_hex(16))


@bp.route("/demandes/<request_id>", methods=["GET", "POST"])
@operational_required
def request_detail(request_id):
    r = requests.get_own(g.user, request_id)
    if request.method == "POST":
        action = request.form.get("action")
        if action == "accept":
            requests.accept_response(g.user, r.id, request.form.get("response_id"))
            flash("Réponse acceptée : le professionnel est prévenu.", "success")
        elif action in ("completed", "cancelled", "rejected"):
            requests.close(g.user, r.id, action)
            flash("Demande mise à jour.", "success")
        return redirect(url_for("public.request_detail", request_id=r.id))
    resp = requests.responses(r)
    providers = {x.provider_id: Session.get(User, x.provider_id) for x in resp}
    quotes = [q for q in requests.quotes_for(g.user) if q.request_id == r.id]
    return render_template("public/request.html", r=r, responses=resp, providers=providers, quotes=quotes,
                           STATUS=requests.STATUS, TYPES=requests.TYPES, KINDS=requests.RESPONSE_KINDS,
                           QSTATUS=requests.QUOTE_STATUS, can_review=r.status in ("accepted", "completed"))


@bp.route("/devis")
@operational_required
def quotes():
    return render_template("public/quotes.html", rows=requests.quotes_for(g.user), QSTATUS=requests.QUOTE_STATUS)


@bp.route("/devis/<quote_id>", methods=["GET", "POST"])
@operational_required
def quote(quote_id):
    q = requests.get_quote(g.user, quote_id)
    if request.method == "POST":
        action = request.form.get("action")
        if g.user.id == q.customer_id:
            requests.answer_quote(g.user, q.id, action, request.form.get("note", ""))
            flash("Réponse enregistrée.", "success")
        elif action == "revise":
            new = requests.revise_quote(g.user, q.id, request.form)
            flash(f"Nouvelle proposition {new.number} envoyée.", "success")
            return redirect(url_for("public.quote", quote_id=new.id))
        elif action == "send":
            requests.send_quote(g.user, q.id)
            flash("Devis envoyé.", "success")
        elif action == "cancel":
            requests.cancel_quote(g.user, q.id, request.form.get("note", ""))
            flash("Devis annulé.", "success")
        return redirect(url_for("public.quote", quote_id=q.id))
    return render_template("public/quote.html", q=q, chain=requests.quote_chain(q), events=requests.quote_events(q),
                           QSTATUS=requests.QUOTE_STATUS, provider=Session.get(User, q.provider_id),
                           customer=Session.get(User, q.customer_id), is_customer=g.user.id == q.customer_id)


# ------------------------------------------------------------------ évaluations et signalements (§18)
@bp.route("/evaluer/<context_type>/<context_id>", methods=["GET", "POST"])
@operational_required
def review(context_type, context_id):
    provider_id = trust._context(g.user, context_type, context_id)
    provider = Session.get(User, provider_id)
    if request.method == "POST":
        trust.review(g.user, context_type, context_id, request.form)
        flash("Merci pour votre évaluation.", "success")
        return redirect(url_for("public.home"))
    return render_template("public/review.html", provider=provider, criteria=trust.CRITERIA.get(provider.role, {}),
                           context_type=context_type, context_id=context_id)


@bp.route("/a-evaluer")
@operational_required
def to_review():
    rows = [(ctype, cid, number, Session.get(User, pid)) for ctype, cid, number, pid in trust.reviewable(g.user)]
    return render_template("public/to_review.html", rows=rows)


@bp.route("/signaler", methods=["POST"])
@login_required
def report():
    trust.report(g.user, request.form.get("target_type"), request.form.get("target_id"), request.form.get("reason"),
                 request.form.get("description"))
    flash("Signalement transmis à l'équipe de modération.", "success")
    back = request.form.get("back") or ""
    return redirect(safe_next(back) or url_for("public.home"))


# ------------------------------------------------------------------ médias (§29.14, §32.4)
def _media_allowed(key, user):
    bits = key.split("/")
    if ".." in key or len(bits) != 3:
        return False
    folder, entity_id, _name = bits
    mf = Session.scalar(select(MediaFile).where(MediaFile.storage_key == key))
    if not mf:
        return False
    if user and (mf.owner_id == user.id or access.can_moderate(user)):
        return True
    if mf.visibility == "private":
        return False
    if folder == "vehicles":
        v = Session.get(Vehicle, entity_id)
        return bool(v and v.status in vehicles.PUBLIC and key in (v.public or {}).get("images", []))
    if folder == "parts":
        p = Session.get(Part, entity_id)
        return bool(p and p.status in parts.PUBLIC and key in (p.public or {}).get("images", []))
    if folder == "shops":
        s = Session.get(Shop, entity_id)
        return bool(s and s.status == "active" and key in (s.public or {}).get("images", []))
    if folder == "profiles":
        p = Session.scalar(select(Profile).where(Profile.user_id == entity_id))
        return bool(p and (p.public or {}).get("photo_key") == key)
    return False


def _send(key, private):
    try:
        stream, mimetype = storage.open_stream(key)
    except (DomainError, FileNotFoundError):
        abort(404)
    if stream is None:
        abort(404)
    resp = send_file(stream, mimetype=mimetype)
    resp.headers["Cache-Control"] = "private, no-store" if private else "public, max-age=86400"
    resp.headers["Content-Security-Policy"] = "default-src 'none'; img-src 'self'; style-src 'unsafe-inline'"
    return resp


@bp.route("/media/<path:key>")
def media(key):
    """Images publiques validées ; brouillons et pièces justificatives réservés au propriétaire et à la modération."""
    if not _media_allowed(key, g.get("user")):
        abort(404)
    mf = Session.scalar(select(MediaFile).where(MediaFile.storage_key == key))
    return _send(key, private=mf.visibility == "private" or not _public_now(key))


def _public_now(key):
    return _media_allowed(key, None)


@bp.route("/media/t/<path:key>")
def media_signed(key):
    """Lien temporaire signé transmis à Y-GPU (§31.4) : aucun accès permanent aux fichiers."""
    if ".." in key or not media_svc.check_signature(key, request.args.get("exp"), request.args.get("sig")):
        abort(404)
    return _send(key, private=True)


@bp.route("/sante")
def health():
    Session.execute(select(1))
    return {"status": "ok"}


__all__ = ["NotFound", "subscriptions"]
