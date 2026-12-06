"""API REST versionnée /api/v1 (§30). Aucun cookie de session : CSRF exempté, chaque route a sa propre
authentification (jeton d'API « ymt_… » obtenu par /auth/login, jeton d'appareil local, jeton de service,
ou signature HMAC pour les webhooks et rappels Y-GPU).

Les routes appellent les MÊMES services que l'interface web (mêmes permissions, mêmes contrôles d'appartenance).
Enveloppe unique : {success, code, message, data, error, request_id}. Contrat détaillé : docs/api/openapi.yaml.
"""
import hashlib
import hmac
import json
import time
import uuid

from flask import Blueprint, Response, current_app, g, jsonify, request
from sqlalchemy import func, select

from ..db import Session
from ..models import (ApiRequestLog, Conversation, GpuAllocation, Notification, OutboxEvent, Part, Plan, Profile,
                      Report, Shop, Subscription, User, ValidationRequest, Vehicle)
from ..services import (access, assistant, bookings, gpu, identity, local, messaging, parts, payments, profiles,
                        referentials, search, shops, stats, subscriptions, trust, validation, vehicles)
from ..services import requests as service_requests
from ..utils import DomainError, Forbidden, NotFound, utcnow
from .helpers import RateLimiter, auth_limiter, base_url, client_ip, login_account_limiter, login_ip_limiter

bp = Blueprint("api", __name__, url_prefix="/api/v1")
anon_limiter = RateLimiter("api_anon", limit=240, window=60)
device_limiter = RateLimiter("api_device", limit=600, window=60)
ai_limiter = RateLimiter("api_ai", limit=30, window=300)


class JForm(dict):
    """Corps JSON présenté comme un formulaire (``get`` / ``getlist``) pour réutiliser les services."""

    def get(self, key, default=None):
        value = super().get(key, default)
        if isinstance(value, (list, dict)):
            return value
        return default if value is None else str(value) if not isinstance(value, str) else value

    def getlist(self, key):
        value = super().get(key)
        if value is None:
            return []
        return [str(v) for v in value] if isinstance(value, list) else [str(value)]


def _rid():
    if not getattr(g, "request_id", None):
        g.request_id = "req_" + uuid.uuid4().hex[:20]
    return g.request_id


def envelope(data=None, code="ok", message="", status=200):
    return jsonify({"success": status < 400, "code": code, "message": message, "data": data, "error": None,
                    "request_id": _rid()}), status


def envelope_error(status, code, message, details=None):
    return jsonify({"success": False, "code": code, "message": message, "data": None,
                    "error": {"code": code, "message": message, "details": details or {}},
                    "request_id": _rid()}), status


@bp.before_request
def _start():
    g.t0 = time.monotonic()
    g.api_client = ""
    g.api_user = None
    if anon_limiter.blocked(client_ip()):
        return envelope_error(429, "rate_limited", "Trop de requêtes.")
    anon_limiter.hit(client_ip())
    return None


@bp.after_request
def _log(resp):
    resp.headers["X-Request-ID"] = _rid()
    resp.headers["Cache-Control"] = "no-store"
    try:
        if resp.status_code < 400:
            Session.commit()
        else:
            Session.rollback()
        Session.add(ApiRequestLog(request_id=_rid(), client=g.get("api_client", "")[:40], method=request.method,
                                  path=request.path[:160], status_code=resp.status_code,
                                  duration_ms=int((time.monotonic() - g.get("t0", time.monotonic())) * 1000)))
        Session.commit()
    except Exception:
        Session.rollback()
    return resp


def _bearer():
    auth = request.headers.get("Authorization", "")
    return auth[7:].strip() if auth.startswith("Bearer ") else ""


def _service():
    expected = current_app.config.get("SERVICE_TOKEN") or ""
    if not expected or not hmac.compare_digest(_bearer().encode(), expected.encode()):
        raise Forbidden("Jeton de service invalide.")
    g.api_client = "service"


def _user(optional=False):
    tok, user = identity.api_user(_bearer())
    if not user:
        if optional:
            return None
        raise Forbidden("Jeton d'accès manquant, expiré ou révoqué.")
    g.api_client, g.api_user, g.api_token = f"user:{user.id}", user, tok
    return user


def _active():
    user = _user()
    if user.state != "active":
        raise DomainError("Complétez d'abord votre profil.")
    return user


def _staff(*roles):
    user = _active()
    if not access.has_role(user, *roles):
        raise Forbidden("Action réservée à l'administration.")
    return user


def _body():
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        raise DomainError("Corps JSON (objet) attendu.")
    return JForm(data)


def _form():
    """JSON ou multipart (téléversement d'images)."""
    return _body() if request.is_json else request.form


def _page():
    try:
        return max(1, int(request.args.get("page", 1)))
    except ValueError:
        return 1


# ------------------------------------------------------------------ sérialisation (données publiques seulement)
def ser_vehicle(v, owner_view=False):
    pub = v.public if not owner_view else vehicles.snapshot(v)
    out = {"id": v.id, "status": v.status, "category": pub.get("category"), "brand": pub.get("brand"),
           "model": pub.get("model"), "version": pub.get("version_name"), "year": pub.get("manufacture_year"),
           "mode": pub.get("commercial_mode"), "sale_price": pub.get("sale_price"),
           "rental_price": pub.get("rental_price"), "fuel": pub.get("fuel"), "gearbox": pub.get("transmission"),
           "mileage": pub.get("mileage"), "operating_hours": pub.get("operating_hours"),
           "condition": pub.get("general_condition"), "description": pub.get("description"),
           "technical": pub.get("technical"), "condition_details": pub.get("condition"),
           "images": [f"/media/{k}" for k in pub.get("images") or []],
           "shops": [{"id": l.shop_id, "name": l.shop.name, "city": l.shop.city,
                      "price": str(l.price_override) if l.price_override else None,
                      "availability": l.availability_status} for l in v.shop_links if l.shop.status == "active"],
           "published_at": v.published_at.isoformat() if v.published_at else None}
    if owner_view:
        out.update({"sections": v.sections, "version_number": v.version, "validated_version": v.validated_version,
                    "validation_status": v.validation_status, "status_reason": v.status_reason})
    return out


def ser_part(p, owner_view=False):
    pub = p.public if not owner_view else parts.snapshot(p)
    out = {"id": p.id, "status": p.status, "name": pub.get("name"), "category": pub.get("category"),
           "type": pub.get("part_type"), "brand": pub.get("brand"), "reference": pub.get("manufacturer_reference"),
           "condition": pub.get("condition"), "price": pub.get("price"), "description": pub.get("description"),
           "compatibilities": pub.get("compatibilities"), "images": [f"/media/{k}" for k in pub.get("images") or []],
           "shops": [{"id": l.shop_id, "name": l.shop.name, "city": l.shop.city,
                      "in_stock": l.stock_quantity > 0 and l.availability_status == "available",
                      "price": str(l.price_override or p.price)} for l in p.shop_links if l.shop.status == "active"]}
    if owner_view:
        out.update({"stock": [{"shop_id": l.shop_id, "quantity": l.stock_quantity, "threshold": l.alert_threshold,
                               "availability": l.availability_status} for l in p.shop_links],
                    "version_number": p.version, "validation_status": p.validation_status})
    return out


def ser_shop(s, owner_view=False):
    pub = s.public if not owner_view else shops.snapshot(s)
    return {"id": s.id, "slug": s.slug, "status": s.status, "name": pub.get("name"), "kind": s.kind,
            "description": pub.get("description"), "address": pub.get("address"), "city": pub.get("city"),
            "region": pub.get("region"), "lat": pub.get("lat"), "lng": pub.get("lng"), "phone": pub.get("phone"),
            "opening_hours": pub.get("opening_hours"), "verified": bool(s.verified_at),
            "images": [f"/media/{k}" for k in pub.get("images") or []]}


def ser_profile(user, owner_view=False):
    p = user.profile
    if owner_view:
        snap = profiles.snapshot(user)
        return {**snap, "id": p.id, "username": user.pseudo, "role": user.role, "state": user.state,
                "email": user.email, "phone": user.phone, "address": p.address, "lat": p.lat, "lng": p.lng,
                "location_visibility": p.location_visibility, "availability": p.availability_status,
                "completion": profiles.completion(user), "missing": profiles.missing(user),
                "validation_status": p.validation_status}
    pub = dict(p.public or {})
    pub.pop("photo_key", None)
    for e in pub.get("experiences", []):
        e.pop("phone", None)
    return {"username": user.pseudo, "role": user.role, **pub, "location": profiles.public_location(p),
            "availability": p.availability_status, "rating": p.rating_avg, "rating_count": p.rating_count,
            "badges": trust.badges(user)}


def ser_booking(b):
    return {"id": b.id, "number": b.number, "status": b.status, "resource_type": b.resource_type,
            "resource_id": b.resource_id, "customer_id": b.customer_id, "provider_id": b.provider_id,
            "start_at": b.start_at.isoformat(), "end_at": b.end_at.isoformat(), "amount": str(b.amount),
            "conditions": b.conditions, "message": b.message, "status_reason": b.status_reason}


def ser_search(res):
    items = []
    for it in res["items"]:
        if it["kind"] == "vehicle":
            data = ser_vehicle(it["obj"])
        elif it["kind"] == "part":
            data = ser_part(it["obj"])
        else:
            data = ser_profile(it["user"])
        items.append({"kind": it["kind"], "plan": it["plan"], "score": it["score"], "distance_km": it["distance"],
                      "item": data})
    return {"items": items, "total": res["total"], "page": res["page"], "pages": res["pages"],
            "criteria": {k: v for k, v in res["criteria"].items() if v not in (None, "", [], False)}}


# ------------------------------------------------------------------ santé
@bp.route("/health")
def health():
    Session.execute(select(1))
    from ..services import ygpu
    return envelope({"status": "ok", "ygpu": ygpu.enabled()})


# ------------------------------------------------------------------ authentification (§30.1)
@bp.route("/auth/register", methods=["POST"])
def register():
    auth_limiter.check(f"signup:{client_ip()}")
    f = _body()
    identity.register(f.get("email"), f.get("username"), f.get("password"), f.get("password2"), f.get("role"),
                      base_url())
    return envelope(None, "verification_sent", "Si l'adresse est valide, un lien de vérification a été envoyé.", 202)


@bp.route("/auth/verify-email", methods=["POST"])
def verify_email():
    auth_limiter.check(f"verify:{client_ip()}")
    user = identity.verify_email(_body().get("token"))
    _, raw = identity.issue_api_token(user, "Vérification")
    return envelope({"token": raw, "state": user.state}, "verified")


@bp.route("/auth/resend-verification", methods=["POST"])
def resend_verification():
    auth_limiter.check(f"resend:{client_ip()}")
    identity.resend_verification(_body().get("identifier"), base_url())
    return envelope(None, "sent", "Si un compte attend une vérification, un nouveau lien a été envoyé.", 202)


@bp.route("/auth/login", methods=["POST"])
def login():
    f = _body()
    ip = client_ip()
    key = f"{ip}:{(f.get('identifier') or '').strip().lower()[:120]}"
    if login_ip_limiter.blocked(ip) or login_account_limiter.blocked(key):
        return envelope_error(429, "rate_limited", "Trop de tentatives.")
    try:
        user = identity.authenticate(f.get("identifier"), f.get("password"))
    except DomainError:
        login_ip_limiter.hit(ip)
        login_account_limiter.hit(key)
        raise
    login_account_limiter.reset(key)
    tok, raw = identity.issue_api_token(user, (f.get("device") or "Application")[:80])
    return envelope({"token": raw, "expires_at": tok.expires_at.isoformat(), "state": user.state}, "logged_in")


@bp.route("/auth/logout", methods=["POST"])
def logout():
    user = _user()
    identity.revoke_api_token(user, g.api_token.id)
    return envelope(None, "logged_out")


@bp.route("/auth/refresh", methods=["POST"])
def refresh():
    user = _user()
    identity.revoke_api_token(user, g.api_token.id)
    tok, raw = identity.issue_api_token(user, g.api_token.name)
    return envelope({"token": raw, "expires_at": tok.expires_at.isoformat()}, "refreshed")


@bp.route("/auth/forgot-password", methods=["POST"])
def forgot_password():
    auth_limiter.check(f"reset:{client_ip()}")
    identity.request_password_reset(_body().get("identifier"), base_url())
    return envelope(None, "sent", "Si le compte existe, un lien a été envoyé.", 202)


@bp.route("/auth/reset-password", methods=["POST"])
def reset_password():
    auth_limiter.check(f"reset-do:{client_ip()}")
    f = _body()
    identity.reset_password(f.get("token"), f.get("password"), f.get("password2"))
    return envelope(None, "password_reset")


@bp.route("/auth/me")
def me():
    user = _user()
    return envelope({"id": user.id, "username": user.pseudo, "email": user.email, "role": user.role,
                     "state": user.state, "staff_roles": sorted(access.role_names(user)),
                     "permissions": sorted(p for p in access.PERMISSIONS if access.can(user, p))})


# ------------------------------------------------------------------ profils, expériences, formations (§30.2–30.4)
@bp.route("/profiles/me", methods=["GET", "PUT"])
def profile_me():
    user = _user()
    if request.method == "PUT":
        profiles.update(user, _body())
    return envelope(ser_profile(user, owner_view=True))


@bp.route("/profiles/<username>")
def profile_public(username):
    return envelope(ser_profile(profiles.public_profile(username)))


@bp.route("/profiles/me/experiences", methods=["GET", "POST"])
def experiences():
    user = _user()
    if request.method == "POST":
        e = profiles.save_experience(user, _body())
        return envelope({"id": e.id}, "created", status=201)
    return envelope([{"id": e.id, "employer": e.employer_name, "position": e.position,
                      "start": e.start_date.isoformat(), "end": e.end_date.isoformat() if e.end_date else None,
                      "responsible": e.responsible, "departure_reason": e.departure_reason,
                      "description": e.description} for e in profiles.experiences(user.id)])


@bp.route("/experiences/<exp_id>", methods=["PUT", "DELETE"])
def experience(exp_id):
    user = _user()
    if request.method == "DELETE":
        profiles.delete_experience(user, exp_id)
        return envelope(None, "deleted")
    profiles.save_experience(user, _body(), exp_id)
    return envelope({"id": exp_id}, "updated")


@bp.route("/profiles/me/trainings", methods=["GET", "POST"])
def trainings():
    user = _user()
    if request.method == "POST":
        t = profiles.save_training(user, _body())
        return envelope({"id": t.id}, "created", status=201)
    return envelope([{"id": t.id, "title": t.title, "level": t.level, "start": t.start_date.isoformat(),
                      "end": t.end_date.isoformat() if t.end_date else None, "description": t.description}
                     for t in profiles.trainings(user.id)])


@bp.route("/trainings/<trn_id>", methods=["PUT", "DELETE"])
def training(trn_id):
    user = _user()
    if request.method == "DELETE":
        profiles.delete_training(user, trn_id)
        return envelope(None, "deleted")
    profiles.save_training(user, _body(), trn_id)
    return envelope({"id": trn_id}, "updated")


# ------------------------------------------------------------------ boutiques (§30.5)
@bp.route("/shops", methods=["GET", "POST"])
def shop_list():
    if request.method == "POST":
        user = _active()
        s = shops.save(user, _form(), request.files)
        return envelope(ser_shop(s, True), "created", status=201)
    user = _user(optional=True)
    if user and request.args.get("mine") == "1":
        return envelope([ser_shop(s, True) for s in shops.mine(user, include_closed=True)])
    q = select(Shop).where(Shop.status == "active").order_by(Shop.created_at.desc())
    if request.args.get("city"):
        q = q.where(func.lower(Shop.city) == request.args["city"].lower())
    rows = [s for s in Session.scalars(q.limit(200)) if s.public and s.owner.state == "active"]
    return envelope([ser_shop(s) for s in rows])


@bp.route("/shops/<shop_id>", methods=["GET", "PUT", "DELETE"])
def shop(shop_id):
    if request.method == "GET":
        user = _user(optional=True)
        s = Session.get(Shop, shop_id)
        if s and user and s.owner_user_id == user.id:
            return envelope(ser_shop(s, True))
        if not s:
            raise NotFound("Boutique introuvable.")
        return envelope(ser_shop(shops.public_shop(s.slug)))
    user = _active()
    if request.method == "DELETE":
        shops.close(user, shop_id)
        return envelope(None, "closed")
    return envelope(ser_shop(shops.save(user, _form(), request.files, shop_id), True), "updated")


@bp.route("/shops/<shop_id>/products")
def shop_products(shop_id):
    s = Session.get(Shop, shop_id)
    if not s:
        raise NotFound("Boutique introuvable.")
    vs, ps = shops.products(shops.public_shop(s.slug))
    return envelope({"vehicles": [ser_vehicle(v) for v in vs], "parts": [ser_part(p) for p in ps]})


# ------------------------------------------------------------------ véhicules (§30.6)
@bp.route("/vehicles", methods=["GET", "POST"])
def vehicle_list():
    if request.method == "POST":
        user = _active()
        v, errors = vehicles.save_section(user, "general", _body())
        return envelope({**ser_vehicle(v, True), "errors": errors}, "created", status=201)
    user = _user(optional=True)
    if user and request.args.get("mine") == "1":
        return envelope([ser_vehicle(v, True) for v in vehicles.mine(user, request.args.get("status"))])
    res = search.search(request.args.get("domain") if request.args.get("domain") in ("buy", "rent") else "buy",
                        request.args.to_dict(), log=False)
    return envelope(ser_search(res))


@bp.route("/vehicles/<vehicle_id>", methods=["GET", "PUT", "DELETE"])
def vehicle(vehicle_id):
    if request.method == "GET":
        user = _user(optional=True)
        v = Session.get(Vehicle, vehicle_id)
        if v and user and v.owner_user_id == user.id:
            return envelope(ser_vehicle(v, True))
        return envelope(ser_vehicle(vehicles.public_vehicle(vehicle_id)))
    user = _active()
    if request.method == "DELETE":
        vehicles.change_status(user, vehicle_id, "archived", "Suppression via l'API")
        return envelope(None, "archived")
    f = _body()
    action = f.get("action")
    if action == "submit":
        vehicles.submit(user, vehicle_id)
    elif action == "publish":
        vehicles.publish_by_owner(user, vehicle_id)
    elif action == "status":
        vehicles.change_status(user, vehicle_id, f.get("status"), f.get("reason", ""))
    elif action == "sale":
        vehicles.record_sale(user, vehicle_id, f.get("amount"), f.get("method") or "cash", f.get("shop_id"))
    else:
        raise DomainError("Action attendue : submit, publish, status ou sale.")
    return envelope(ser_vehicle(vehicles.get_own(user, vehicle_id), True), "updated")


@bp.route("/vehicles/<vehicle_id>/sections/<section>", methods=["POST"])
def vehicle_section(vehicle_id, section):
    user = _active()
    if section not in ("general", "technical", "condition"):
        raise NotFound("Formulaire inconnu.")
    v, errors = vehicles.save_section(user, section, _body(), vehicle_id=vehicle_id)
    return envelope({**ser_vehicle(v, True), "errors": errors}, "saved")


@bp.route("/vehicles/<vehicle_id>/images", methods=["POST"])
def vehicle_images(vehicle_id):
    user = _active()
    v, errors = vehicles.save_section(user, "photos", request.form, request.files, vehicle_id)
    return envelope({**ser_vehicle(v, True), "errors": errors}, "saved")


@bp.route("/vehicles/<vehicle_id>/shops", methods=["POST"])
def vehicle_shops(vehicle_id):
    user = _active()
    f = _body()
    v = vehicles.get_own(user, vehicle_id)
    wanted = list(dict.fromkeys([l.shop_id for l in v.shop_links] + f.getlist("shop_ids")))
    vehicles.set_shops(user, vehicle_id, wanted)
    return envelope(ser_vehicle(v, True), "updated")


@bp.route("/vehicles/<vehicle_id>/shops/<shop_id>", methods=["DELETE"])
def vehicle_shop_remove(vehicle_id, shop_id):
    user = _active()
    v = vehicles.get_own(user, vehicle_id)
    vehicles.set_shops(user, vehicle_id, [l.shop_id for l in v.shop_links if l.shop_id != shop_id])
    return envelope(ser_vehicle(v, True), "updated")


# ------------------------------------------------------------------ pièces (§30.7)
@bp.route("/parts", methods=["GET", "POST"])
def part_list():
    if request.method == "POST":
        user = _active()
        p, missing = parts.save(user, _form(), request.files)
        return envelope({**ser_part(p, True), "missing": missing}, "created", status=201)
    user = _user(optional=True)
    if user and request.args.get("mine") == "1":
        return envelope([ser_part(p, True) for p in parts.mine(user, request.args.get("status"))])
    return envelope(ser_search(search.search("parts", request.args.to_dict(), log=False)))


@bp.route("/parts/<part_id>", methods=["GET", "PUT", "DELETE"])
def part(part_id):
    if request.method == "GET":
        user = _user(optional=True)
        p = Session.get(Part, part_id)
        if p and user and p.owner_user_id == user.id:
            return envelope(ser_part(p, True))
        return envelope(ser_part(parts.public_part(part_id)))
    user = _active()
    if request.method == "DELETE":
        parts.change_status(user, part_id, "archived", "Suppression via l'API")
        return envelope(None, "archived")
    f = _body()
    action = f.get("action") or "save"
    if action == "save":
        parts.save(user, f, None, part_id)
    elif action == "submit":
        parts.submit(user, part_id)
    elif action == "publish":
        parts.publish_by_owner(user, part_id)
    elif action == "status":
        parts.change_status(user, part_id, f.get("status"), f.get("reason", ""))
    elif action == "stock":
        parts.move_stock(user, part_id, f.get("shop_id"), f.get("kind"), f.get("quantity"), f.get("reason", ""),
                         f.get("unit_amount"), f.get("method") or "cash",
                         reference=f"api:{f.get('reference')}" if f.get("reference") else None)
    else:
        raise DomainError("Action inconnue.")
    return envelope(ser_part(parts.get_own(user, part_id), True), "updated")


@bp.route("/parts/<part_id>/images", methods=["POST"])
def part_images(part_id):
    user = _active()
    p = parts.get_own(user, part_id)
    form = {**parts.snapshot(p), "category": p.category, "price": str(p.price)}
    form.pop("images", None)
    form.pop("compatibilities", None)
    form.update(request.form.to_dict())
    p, missing = parts.save(user, _MultiForm(form, request.form), request.files, part_id)
    return envelope({**ser_part(p, True), "missing": missing}, "saved")


class _MultiForm(dict):
    def __init__(self, data, original):
        super().__init__(data)
        self.original = original

    def getlist(self, key):
        return self.original.getlist(key)


@bp.route("/parts/<part_id>/compatibilities", methods=["POST"])
def part_compat(part_id):
    user = _active()
    p = parts.get_own(user, part_id)
    rows = _body().get("compatibilities") or []
    if not isinstance(rows, list):
        raise DomainError("Liste de compatibilités attendue.")
    form = {**parts.snapshot(p), "category": p.category, "price": str(p.price), "compat_rows": str(len(rows))}
    form.pop("images", None)
    form.pop("compatibilities", None)
    for n, c in enumerate(rows):
        c = c if isinstance(c, dict) else {}
        for k in ("type", "brand", "model", "year_from", "year_to", "engine", "reference"):
            form[f"compat_{n}_{k}"] = str(c.get(k) or "")
    parts.save(user, JForm(form), None, part_id)
    return envelope(ser_part(p, True), "updated")


@bp.route("/parts/<part_id>/shops", methods=["POST"])
def part_shops(part_id):
    user = _active()
    parts.set_shops(user, part_id, _body().getlist("shop_ids"))
    return envelope(ser_part(parts.get_own(user, part_id), True), "updated")


# ------------------------------------------------------------------ recherche (§30.8)
@bp.route("/search/<domain>")
def search_domain(domain):
    mapping = {"vehicles": request.args.get("mode") == "rent" and "rent" or "buy", "parts": "parts",
               "drivers": "drivers", "mechanics": "mechanics"}
    if domain == "shops":
        from ..services.search import norm
        q = norm(request.args.get("q", ""))
        rows = [s for s in Session.scalars(select(Shop).where(Shop.status == "active").limit(500))
                if s.public and (not q or q in norm(f"{s.name} {s.city} {s.description}"))]
        return envelope([ser_shop(s) for s in rows[:100]])
    if domain not in mapping:
        raise NotFound("Domaine de recherche inconnu.")
    return envelope(ser_search(search.search(mapping[domain], request.args.to_dict())))


@bp.route("/referentials/<kind>")
def referential(kind):
    if kind not in referentials.KINDS:
        raise NotFound("Référentiel inconnu.")
    return envelope([{"code": e.code, "name": e.name, "parent": e.parent_code, "data": e.data}
                     for e in referentials.entries(kind)])


# ------------------------------------------------------------------ disponibilités et réservations (§30.9, §30.10)
@bp.route("/availability", methods=["GET", "POST"])
def availability():
    user = _active()
    if request.method == "POST":
        f = _body()
        s = bookings.block(user, f.get("resource_type") or "user", f.get("resource_id") or user.id,
                           f.get("start_at"), f.get("end_at"), f.get("note", ""))
        Session.flush()
        return envelope({"id": s.id}, "created", status=201)
    rtype = request.args.get("resource_type") or "user"
    rid = request.args.get("resource_id") or user.id
    blocked, busy = bookings.slots(rtype, rid)
    return envelope({"blocked": [{"id": s.id, "start_at": s.start_at.isoformat(), "end_at": s.end_at.isoformat(),
                                  "note": s.note} for s in blocked if s.owner_user_id == user.id],
                     "busy": [{"start_at": b.start_at.isoformat(), "end_at": b.end_at.isoformat()} for b in busy]})


@bp.route("/availability/<slot_id>", methods=["PUT", "DELETE"])
def availability_slot(slot_id):
    user = _active()
    from ..models import AvailabilitySlot
    s = access.owned(user, Session.get(AvailabilitySlot, slot_id))
    if request.method == "DELETE":
        bookings.unblock(user, slot_id)
        return envelope(None, "deleted")
    f = _body()
    rtype, rid = s.resource_type, s.resource_id
    bookings.unblock(user, slot_id)
    new = bookings.block(user, rtype, rid, f.get("start_at"), f.get("end_at"), f.get("note", s.note))
    Session.flush()
    return envelope({"id": new.id}, "updated")


@bp.route("/bookings", methods=["GET", "POST"])
def booking_list():
    user = _active()
    if request.method == "POST":
        f = _body()
        b = bookings.request(user, f.get("resource_type"), f.get("resource_id"), f,
                             request.headers.get("Idempotency-Key", "")[:80] or None)
        return envelope(ser_booking(b), "requested", status=201)
    return envelope({"as_customer": [ser_booking(b) for b in bookings.of_customer(user)],
                     "as_provider": [ser_booking(b) for b in bookings.of_provider(user)]})


@bp.route("/bookings/<booking_id>")
def booking_get(booking_id):
    return envelope(ser_booking(bookings.get_for(_active(), booking_id)))


@bp.route("/bookings/<booking_id>/<action>", methods=["POST"])
def booking_action(booking_id, action):
    to = {"confirm": "confirmed", "reject": "rejected", "cancel": "cancelled", "start": "in_progress",
          "complete": "completed"}.get(action)
    if not to:
        raise NotFound("Action inconnue.")
    user = _active()
    data = request.get_json(silent=True) or {}
    b = bookings.act(user, booking_id, to, str(data.get("reason") or "")[:255])
    return envelope(ser_booking(b), to)


# ------------------------------------------------------------------ demandes et devis (§15, §25)
def ser_request(r, full=False):
    out = {"id": r.id, "number": r.number, "service_type": r.service_type, "title": r.title, "status": r.status,
           "city": r.city, "region": r.region, "budget_min": str(r.budget_min) if r.budget_min else None,
           "budget_max": str(r.budget_max) if r.budget_max else None, "created_at": r.created_at.isoformat(),
           "expires_at": r.expires_at.isoformat() if r.expires_at else None}
    if full:
        out.update({"description": r.description, "criteria": r.criteria,
                    "start_at": r.start_at.isoformat() if r.start_at else None,
                    "end_at": r.end_at.isoformat() if r.end_at else None})
    return out


def ser_quote(q):
    return {"id": q.id, "number": q.number, "status": q.status, "subject": q.subject, "description": q.description,
            "amount": str(q.amount), "currency": q.currency, "valid_until": q.valid_until.isoformat(),
            "conditions": q.conditions, "revision": q.revision, "previous_id": q.previous_id,
            "request_id": q.request_id, "provider_id": q.provider_id, "customer_id": q.customer_id}


@bp.route("/requests", methods=["GET", "POST"])
def request_list():
    user = _active()
    if request.method == "POST":
        r = service_requests.create(user, _body(), request.headers.get("Idempotency-Key", "")[:80] or None)
        return envelope(ser_request(r, True), "published", status=201)
    return envelope([ser_request(r) for r in service_requests.mine(user)])


@bp.route("/requests/received")
def request_received():
    return envelope([ser_request(r, True) for r in service_requests.for_provider(_active())])


@bp.route("/requests/<request_id>")
def request_get(request_id):
    user = _active()
    from ..models import ServiceRequest
    found = Session.get(ServiceRequest, request_id or "")
    r = service_requests.get_own(user, request_id) if found and found.customer_id == user.id \
        else service_requests.get_for_provider(user, request_id)
    out = ser_request(r, True)
    if r.customer_id == user.id:
        out["responses"] = [{"id": x.id, "provider": Session.get(User, x.provider_id).pseudo, "kind": x.kind,
                             "text": x.response_text, "price": str(x.proposed_price) if x.proposed_price else None,
                             "status": x.status} for x in service_requests.responses(r)]
    return envelope(out)


@bp.route("/requests/<request_id>/responses", methods=["POST"])
def request_respond(request_id):
    f = _body()
    resp = service_requests.respond(_active(), request_id, f.get("kind"), f.get("text", ""), f.get("price"))
    return envelope({"id": resp.id, "kind": resp.kind, "status": resp.status}, "responded", status=201)


@bp.route("/requests/<request_id>/<action>", methods=["POST"])
def request_action(request_id, action):
    user = _active()
    if action == "accept":
        service_requests.accept_response(user, request_id, _body().get("response_id"))
    elif action in ("complete", "cancel"):
        service_requests.close(user, request_id, {"complete": "completed", "cancel": "cancelled"}[action])
    else:
        raise NotFound("Action inconnue.")
    return envelope(ser_request(service_requests.get_own(user, request_id), True), action)


@bp.route("/quotes", methods=["GET", "POST"])
def quote_list():
    user = _active()
    if request.method == "POST":
        f = _body()
        send_now = str(f.get("send", "true")).lower() in ("1", "true", "yes")
        if f.get("request_id"):
            r = service_requests.get_for_provider(user, f.get("request_id"))
            q = service_requests.create_quote(user, f, r.customer_id, request=r, send_now=send_now)
        else:
            messaging.check_participant(user, f.get("conversation_id"))
            conv = Session.get(Conversation, f.get("conversation_id"))
            other = next((p.user_id for p in conv.participants if p.user_id != user.id), None)
            q = service_requests.create_quote(user, f, other, send_now=send_now)
        return envelope(ser_quote(q), "created", status=201)
    return envelope([ser_quote(q) for q in service_requests.quotes_for(user)])


@bp.route("/quotes/<quote_id>")
def quote_get(quote_id):
    q = service_requests.get_quote(_active(), quote_id)
    return envelope({**ser_quote(q), "history": [ser_quote(c) for c in service_requests.quote_chain(q)[1:]],
                     "events": [{"to": e.to_status, "note": e.note, "at": e.created_at.isoformat()}
                                for e in service_requests.quote_events(q)]})


@bp.route("/quotes/<quote_id>/<action>", methods=["POST"])
def quote_action(quote_id, action):
    user = _active()
    data = request.get_json(silent=True) or {}
    note = str(data.get("note") or "")[:255]
    if action in ("accept", "reject", "counter"):
        q = service_requests.answer_quote(user, quote_id, action, note)
    elif action == "send":
        q = service_requests.send_quote(user, quote_id)
    elif action == "cancel":
        q = service_requests.cancel_quote(user, quote_id, note)
    elif action == "revise":
        q = service_requests.revise_quote(user, quote_id, JForm(data))
    else:
        raise NotFound("Action inconnue.")
    return envelope(ser_quote(q or service_requests.get_quote(user, quote_id)), action)


# ------------------------------------------------------------------ confiance : avis, signalements, favoris (§18, §23)
@bp.route("/reviews", methods=["POST"])
def review_create():
    f = _body()
    r = trust.review(_active(), f.get("context_type"), f.get("context_id"), f)
    return envelope({"id": r.id, "rating": r.rating}, "published", status=201)


@bp.route("/users/<username>/reviews")
def user_reviews(username):
    user = profiles.public_profile(username)
    s = trust.summary(user.id)
    return envelope({"avg": s["avg"], "count": s["count"], "criteria": s["criteria"],
                     "reviews": [{"rating": r.rating, "comment": r.comment, "context_type": r.context_type,
                                  "created_at": r.created_at.isoformat()} for r in s["reviews"]]})


@bp.route("/reports", methods=["POST"])
def report_create():
    f = _body()
    r = trust.report(_active(), f.get("target_type"), f.get("target_id"), f.get("reason"), f.get("description", ""))
    return envelope({"id": r.id, "status": r.status}, "reported", status=201)


@bp.route("/favorites", methods=["GET", "POST"])
def favorites():
    user = _active()
    if request.method == "POST":
        f = _body()
        added = trust.toggle_favorite(user, f.get("target_type"), f.get("target_id"))
        return envelope({"following": added}, "updated")
    return envelope([{"target_type": x.target_type, "target_id": x.target_id, "snapshot": x.snapshot,
                      "created_at": x.created_at.isoformat()} for x in trust.favorites(user)])


# ------------------------------------------------------------------ messagerie (§30.11)
@bp.route("/conversations", methods=["GET", "POST"])
def conversations():
    user = _active()
    if request.method == "POST":
        f = _body()
        conv = messaging.start(user, f.get("context_type"), f.get("context_id"), f.get("content"),
                               recipient_id=f.get("recipient_id"))
        return envelope({"id": conv.id}, "created", status=201)
    return envelope([{"id": c["conv"].id, "subject": c["conv"].subject, "context_type": c["conv"].context_type,
                      "context_id": c["conv"].context_id, "unread": c["unread"],
                      "other": c["other"].pseudo if c["other"] else None,
                      "last_message_at": c["conv"].last_message_at.isoformat()}
                     for c in messaging.inbox(user, request.args.get("archived") == "1")])


@bp.route("/conversations/<conv_id>")
@bp.route("/conversations/<conv_id>/messages", methods=["GET", "POST"])
def conversation(conv_id):
    user = _active()
    if request.method == "POST":
        m = messaging.send(user, conv_id, _body().get("content"))
        return envelope({"id": m.id}, "sent", status=201)
    conv, msgs, read_by_other, _part, others = messaging.thread(user, conv_id)
    return envelope({"id": conv.id, "subject": conv.subject, "context_type": conv.context_type,
                     "context_id": conv.context_id, "participants": [o.pseudo for o in others],
                     "read_by_other_at": read_by_other.isoformat() if read_by_other else None,
                     "messages": [{"id": m.id, "sender": "me" if m.sender_id == user.id else "other",
                                   "content": "" if m.deleted_at else m.content, "type": m.message_type,
                                   "sent_at": m.sent_at.isoformat(), "deleted": bool(m.deleted_at)} for m in msgs]})


@bp.route("/messages/<message_id>/read", methods=["POST"])
def message_read(message_id):
    user = _active()
    from ..models import Message
    m = Session.get(Message, message_id)
    if not m:
        raise NotFound("Message introuvable.")
    part = messaging.check_participant(user, m.conversation_id)
    part.last_read_at = max(part.last_read_at or m.sent_at, m.sent_at)
    return envelope(None, "read")


# ------------------------------------------------------------------ forfaits (§30.12)
def _sub_payload(user, sub):
    u = subscriptions.usage(user)
    return {"id": sub.id, "plan": sub.plan.code, "plan_name": sub.plan.name, "status": sub.status,
            "start_date": sub.start_date.isoformat(), "end_date": sub.end_date.isoformat() if sub.end_date else None,
            "usage": {"shops_used": u["shops_used"], "shop_limit": u["shop_limit"], "quota_used": u["quota_used"],
                      "quota_max": u["quota_max"], "quota_remaining": u["quota_remaining"], "due": str(u["due"]),
                      "overdue": u["overdue"],
                      "per_shop": [{"shop_id": x["shop"].id, "used": x["used"], "limit": x["limit"]}
                                   for x in u["per_shop"]]}}


@bp.route("/subscriptions/plans")
def plans():
    return envelope([{"type": p.professional_type, "code": p.code, "name": p.name, "rank": p.rank,
                      "vehicles_per_shop": p.vehicle_limit_per_shop, "products": p.product_limit,
                      "shops": p.shop_limit, "price_per_item": str(p.price_per_item), "currency": p.currency}
                     for p in referentials.plans()])


@bp.route("/subscriptions/me")
def subscription_me():
    user = _active()
    sub = subscriptions.current(user)
    if not sub:
        raise NotFound("Aucun forfait pour ce type de compte.")
    return envelope(_sub_payload(user, sub))


@bp.route("/subscriptions", methods=["POST"])
def subscription_change():
    user = _active()
    sub = subscriptions.change_plan(user, _body().get("plan"), _body().get("reason", ""))
    return envelope(_sub_payload(user, sub), "changed", status=201)


@bp.route("/subscriptions/<sub_id>/renew", methods=["POST"])
def subscription_renew(sub_id):
    user = _active()
    access.require_perm(user, "subscription.manage")
    sub = Session.get(Subscription, sub_id)
    if not sub or sub.user_id != user.id or sub.status != "active":
        raise NotFound("Forfait introuvable.")
    return envelope(_sub_payload(user, subscriptions.renew(user, sub, "Renouvellement anticipé")), "renewed")


@bp.route("/subscriptions/<sub_id>/usage")
def subscription_usage(sub_id):
    user = _active()
    sub = Session.get(Subscription, sub_id)
    if not sub or sub.user_id != user.id:
        raise NotFound("Forfait introuvable.")
    return envelope(_sub_payload(user, subscriptions.current(user))["usage"])


@bp.route("/subscriptions/<sub_id>/payments", methods=["GET", "POST"])
def subscription_payments(sub_id):
    user = _active()
    sub = Session.get(Subscription, sub_id)
    if not sub or sub.user_id != user.id:
        raise NotFound("Forfait introuvable.")
    if request.method == "POST":
        f = _body()
        pay = payments.pay_charges(user, f.getlist("charge_ids"), f.get("method"), f.get("note", ""))
        return envelope({"reference": pay.reference, "status": pay.status, "amount": str(pay.amount),
                         "receipt": pay.receipt_number}, "payment_created", status=201)
    return envelope({"charges": [{"id": c.id, "number": c.number, "label": c.label, "amount": str(c.amount),
                                  "status": c.status, "due_at": c.due_at.isoformat()}
                                 for c in subscriptions.charges(user)],
                     "payments": [{"reference": p.reference, "method": p.method, "amount": str(p.amount),
                                   "status": p.status, "receipt": p.receipt_number} for p in payments.of_user(user)]})


# ------------------------------------------------------------------ notifications (§30.13)
@bp.route("/notifications")
def notifications():
    user = _user()
    rows = Session.scalars(select(Notification).where(Notification.user_id == user.id)
                           .order_by(Notification.created_at.desc()).limit(100)).all()
    return envelope([{"id": n.id, "category": n.category, "title": n.title, "body": n.body, "link": n.link,
                      "read": bool(n.read_at), "created_at": n.created_at.isoformat()} for n in rows])


@bp.route("/notifications/<notif_id>/read", methods=["POST"])
def notification_read(notif_id):
    user = _user()
    n = Session.get(Notification, notif_id)
    if not n or n.user_id != user.id:
        raise NotFound("Notification introuvable.")
    n.read_at = n.read_at or utcnow()
    return envelope(None, "read")


@bp.route("/notifications/read-all", methods=["POST"])
def notifications_read_all():
    user = _user()
    from sqlalchemy import update
    Session.execute(update(Notification).where(Notification.user_id == user.id, Notification.read_at.is_(None))
                    .values(read_at=utcnow()))
    return envelope(None, "read")


# ------------------------------------------------------------------ assistant (§30.14)
def _ai_conv(conv_id, user):
    return assistant.get(conv_id, user, None)


@bp.route("/ai/conversations", methods=["GET", "POST"])
def ai_conversations():
    user = _user()
    if request.method == "POST":
        conv = assistant.start(user)
        return envelope({"id": conv.id}, "created", status=201)
    return envelope([{"id": c.id, "title": c.title, "status": c.status, "updated_at": c.updated_at.isoformat()}
                     for c in assistant.conversations(user)])


@bp.route("/ai/conversations/<conv_id>")
def ai_conversation(conv_id):
    user = _user()
    conv = _ai_conv(conv_id, user)
    return envelope({"id": conv.id, "title": conv.title, "status": conv.status, "model": conv.model,
                     "context": conv.context, "messages": [{"role": m.role, "content": m.content,
                                                            "results": m.results, "engine": m.engine,
                                                            "created_at": m.created_at.isoformat()}
                                                           for m in assistant.messages(conv)]})


@bp.route("/ai/conversations/<conv_id>/messages", methods=["POST"])
def ai_message(conv_id):
    user = _user()
    if ai_limiter.blocked(user.id):
        return envelope_error(429, "rate_limited", "Trop de messages à l'assistant : patientez quelques minutes.")
    ai_limiter.hit(user.id)
    conv = _ai_conv(conv_id, user)
    m = assistant.send(conv, _body().get("content"), user)
    return envelope({"role": m.role, "content": m.content, "results": m.results, "engine": m.engine}, "answered")


# ------------------------------------------------------------------ administration (§30.15)
@bp.route("/admin/users")
def admin_users():
    _staff("admin", "support", "moderator")
    rows = Session.scalars(select(User).order_by(User.created_at.desc()).limit(200)).all()
    return envelope([{"id": u.id, "username": u.pseudo, "email": u.email, "role": u.role, "state": u.state}
                     for u in rows])


@bp.route("/admin/users/<user_id>/<action>", methods=["POST"])
def admin_user_state(user_id, action):
    actor = _staff("admin", "moderator")
    state = {"suspend": "suspended", "activate": "active", "deactivate": "deactivated"}.get(action)
    if not state:
        raise NotFound("Action inconnue.")
    identity.set_account_state(actor, user_id, state, (request.get_json(silent=True) or {}).get("reason", ""))
    return envelope(None, state)


@bp.route("/admin/vehicles")
def admin_vehicles():
    _staff("admin", "moderator", "support")
    rows = Session.scalars(select(Vehicle).order_by(Vehicle.updated_at.desc()).limit(200)).all()
    return envelope([ser_vehicle(v, True) for v in rows])


@bp.route("/admin/parts")
def admin_parts():
    _staff("admin", "moderator", "support")
    rows = Session.scalars(select(Part).order_by(Part.updated_at.desc()).limit(200)).all()
    return envelope([ser_part(p, True) for p in rows])


@bp.route("/admin/shops")
def admin_shops():
    _staff("admin", "moderator", "support")
    return envelope([ser_shop(s, True) for s in Session.scalars(select(Shop).order_by(Shop.created_at.desc())
                                                                 .limit(200))])


@bp.route("/admin/validations")
def admin_validations():
    _staff("admin", "moderator")
    return envelope([{"id": r.id, "request_id": r.request_id, "entity_type": r.entity_type,
                      "entity_id": r.entity_id, "version": r.entity_version, "status": r.status,
                      "attempts": r.attempts, "engine": r.engine, "last_error": r.last_error}
                     for r in validation.queue()])


@bp.route("/admin/validations/<req_id>/review", methods=["POST"])
def admin_validation_review(req_id):
    actor = _staff("admin", "moderator")
    f = _body()
    validation.review(actor, req_id, f.get("decision"), f.get("note"))
    return envelope(None, "reviewed")


@bp.route("/admin/reports")
def admin_reports():
    _staff("admin", "moderator")
    rows = Session.scalars(select(Report).order_by(Report.created_at.desc()).limit(200)).all()
    return envelope([{"id": r.id, "target_type": r.target_type, "target_id": r.target_id, "reason": r.reason,
                      "status": r.status, "created_at": r.created_at.isoformat()} for r in rows])


@bp.route("/admin/statistics")
def admin_statistics():
    _staff("admin", "moderator", "accountant", "support")
    s = stats.platform_overview()
    return envelope({k: (str(v) if not isinstance(v, (int, float, dict, list)) else v) for k, v in s.items()})


# ------------------------------------------------------------------ Y-GPU : rappel asynchrone signé (§31)
@bp.route("/ygpu/callback", methods=["POST"])
def ygpu_callback():
    g.api_client = "ygpu"
    secret = current_app.config.get("YGPU_CALLBACK_SECRET") or ""
    raw = request.get_data(cache=False)
    if not secret:
        raise NotFound("Rappels Y-GPU non configurés.")
    if len(raw) > 256 * 1024:
        raise DomainError("Résultat trop volumineux.")
    ts = request.headers.get("X-YGPU-Timestamp", "")
    sig = request.headers.get("X-YGPU-Signature", "")
    try:
        if abs(time.time() - int(ts)) > 300:
            raise Forbidden("Rappel expiré.")
    except ValueError:
        raise Forbidden("Horodatage invalide.")
    expected = hmac.new(secret.encode(), ts.encode() + b"." + raw, hashlib.sha256).hexdigest()
    if not hmac.compare_digest(expected, sig.strip()):
        raise Forbidden("Signature invalide.")
    try:
        data = json.loads(raw)
    except ValueError:
        raise DomainError("JSON invalide.")
    if not isinstance(data, dict):
        raise DomainError("Objet JSON attendu.")
    return envelope({"result": validation.callback(data)}, "received")


# ------------------------------------------------------------------ webhooks de paiement
@bp.route("/webhooks/payments/<provider>", methods=["POST"])
def payment_webhook(provider):
    g.api_client = provider[:20]
    raw = request.get_data(cache=False)
    if len(raw) > 32 * 1024:
        raise DomainError("Notification trop volumineuse.")
    pay = payments.provider_webhook(provider, raw, request.headers.get("X-Signature"))
    return envelope({"reference": pay.reference, "status": pay.status}, "received")


# ------------------------------------------------------------------ Workshop Cloud : rémunération GPU
@bp.route("/gpu/contributions", methods=["POST"])
def gpu_contribution():
    _service()
    data = _body()
    alloc = Session.get(GpuAllocation, str(data.get("allocation_id") or ""))
    if not alloc or alloc.status == "revoked":
        raise NotFound("Allocation inconnue ou révoquée.")
    details = {"allocation_id": alloc.id, "gpu_seconds": str(data.get("gpu_seconds") or "")[:20],
               "task": str(data.get("task") or "")[:40]}
    entry, created = gpu.credit_contribution(str(data.get("reference") or ""), alloc.user_id, data.get("amount"),
                                             details)
    return envelope({"entry_id": entry.id, "duplicate": not created}, "credited" if created else "duplicate",
                    status=201 if created else 200)


# ------------------------------------------------------------------ gestion locale
def _device():
    bucket = hashlib.sha256(_bearer().encode()).hexdigest()[:24]  # jamais le jeton lui-même dans Redis
    if device_limiter.blocked(bucket):
        raise DomainError("Trop de requêtes.")
    device_limiter.hit(bucket)
    dev, user = local.authenticate(_bearer())
    g.api_client = f"device:{dev.id}"
    return dev, user


@bp.route("/local/snapshot")
def local_snapshot():
    dev, user = _device()
    return envelope(local.snapshot(dev, user))


@bp.route("/local/sync", methods=["POST"])
def local_sync():
    dev, user = _device()
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        raise DomainError("Corps JSON (objet) attendu.")
    batch = local.sync(dev, user, data.get("batch_key"), data.get("operations"))
    return envelope({"batch_key": data.get("batch_key"), "received": batch.received, "applied": batch.applied,
                     "rejected": batch.rejected, "snapshot": local.snapshot(dev, user)}, "synced")


# ------------------------------------------------------------------ métriques
@bp.route("/metrics")
def metrics():
    _service()
    lines = []
    for model, name in ((Vehicle, "vehicles"), (Part, "parts"), (Shop, "shops")):
        for status, n in Session.execute(select(model.status, func.count()).group_by(model.status)):
            lines.append(f'ymotors_{name}_total{{status="{status}"}} {n}')
    for status, n in Session.execute(select(ValidationRequest.status, func.count()).group_by(ValidationRequest.status)):
        lines.append(f'ymotors_validation_requests_total{{status="{status}"}} {n}')
    for role, n in Session.execute(select(User.role, func.count()).where(User.state == "active").group_by(User.role)):
        lines.append(f'ymotors_active_users_total{{role="{role}"}} {n}')
    lines.append(f"ymotors_outbox_events_total {Session.scalar(select(func.count()).select_from(OutboxEvent)) or 0}")
    lines.append(f"ymotors_profiles_total {Session.scalar(select(func.count()).select_from(Profile)) or 0}")
    lines.append(f"ymotors_plans_total {Session.scalar(select(func.count()).select_from(Plan)) or 0}")
    lines.append(f"ymotors_conversations_total {Session.scalar(select(func.count()).select_from(Conversation)) or 0}")
    from ..services import platform
    return Response(platform.metrics(lines), mimetype="text/plain; version=0.0.4")
