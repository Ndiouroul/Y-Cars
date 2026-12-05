"""Routes complémentaires pour couvrir les modules fonctionnels du README.

Enregistrées depuis create_app() pour garder wsgi.py lisible.
"""
from __future__ import annotations

import logging
from datetime import datetime

from flask import jsonify, redirect, render_template, request, session, url_for, flash
from sqlalchemy import or_
from werkzeug.security import generate_password_hash

from containers.shared.domain.models import (
    AccountStatus,
    Booking,
    BookingStatus,
    Conversation,
    ConversationParticipant,
    Evaluation,
    Message,
    Notification,
    Part,
    PartPhoto,
    RoleType,
    Shop,
    Subscription,
    User,
    UserProfile,
    Vehicle,
    VehiclePhoto,
    VehicleStatus,
)

logger = logging.getLogger(__name__)


def extra_extra__enum_value(value, default=None):
    if value is None:
        return default
    if hasattr(value, "value") and not isinstance(value, str):
        return value.value
    return value


def register_extra_routes(app, get_db_session, login_required=None):  # noqa: C901
    def current_user_id():
        return session.get("user_id")

    def require_auth():
        uid = current_user_id()
        if not uid:
            return None, (jsonify({"error": "Non authentifié"}), 401)
        return uid, None

    # -------------------- Pages web --------------------

    @app.get("/vehicules")
    def extra_vehicules_page():
        q = (request.args.get("q") or "").strip()
        vehicle_type = (request.args.get("type") or "").strip()
        budget = request.args.get("budget", type=float)
        db = get_db_session()
        try:
            query = db.query(Vehicle).filter(Vehicle.status != VehicleStatus.ARCHIVED)
            if q:
                like = f"%{q}%"
                query = query.filter(or_(Vehicle.brand.ilike(like), Vehicle.model.ilike(like), Vehicle.commercial_description.ilike(like)))
            if vehicle_type:
                query = query.filter(Vehicle.vehicle_type.ilike(f"%{vehicle_type}%"))
            if budget:
                if budget > 20000000:
                    query = query.filter(Vehicle.price > 20000000)
                else:
                    query = query.filter(Vehicle.price <= budget)
            vehicles = query.order_by(Vehicle.created_at.desc()).limit(60).all()
            return render_template("vehicules.html", vehicles=vehicles, q=q, vehicle_type=vehicle_type, budget=budget)
        finally:
            db.close()

    @app.get("/vehicules/<int:vehicle_id>")
    def extra_vehicule_detail_page(vehicle_id: int):
        db = get_db_session()
        try:
            vehicle = db.get(Vehicle, vehicle_id)
            if not vehicle:
                return render_template("vehicule_detail.html", vehicle=None), 404
            photos = list(vehicle.photos)
            return render_template("vehicule_detail.html", vehicle=vehicle, photos=photos)
        finally:
            db.close()

    @app.get("/dashboard")
    def extra_dashboard_page():
        uid = current_user_id()
        if not uid:
            flash("Connectez-vous pour accéder à votre espace.", "danger")
            return redirect(url_for("login"))
        db = get_db_session()
        try:
            user = db.get(User, uid)
            vehicles = db.query(Vehicle).filter(Vehicle.owner_id == uid).order_by(Vehicle.created_at.desc()).all()
            parts = db.query(Part).filter(Part.owner_id == uid).order_by(Part.created_at.desc()).all()
            shops = db.query(Shop).filter(Shop.owner_id == uid).order_by(Shop.created_at.desc()).all()
            bookings = db.query(Booking).filter((Booking.client_id == uid) | (Booking.concessionnaire_id == uid)).order_by(Booking.created_at.desc()).limit(20).all()
            notifications = db.query(Notification).filter(Notification.user_id == uid).order_by(Notification.created_at.desc()).limit(10).all()
            return render_template(
                "dashboard.html",
                user=user,
                vehicles=vehicles,
                parts=parts,
                shops=shops,
                bookings=bookings,
                notifications=notifications,
            )
        finally:
            db.close()

    @app.get("/marketplace")
    def extra_marketplace_page():
        return redirect(url_for("vehicules_page"))

    # -------------------- Profil --------------------

    @app.get("/api/profile")
    def extra_get_profile():
        uid, err = require_auth()
        if err:
            return err
        db = get_db_session()
        try:
            user = db.get(User, uid)
            profile = user.profile if user else None
            if not user:
                return jsonify({"error": "Utilisateur introuvable"}), 404
            return jsonify({
                "user": {
                    "id": user.id, "username": user.username, "email": user.email,
                    "role": _enum_value(user.role), "account_status": _enum_value(user.account_status),
                },
                "profile": {
                    "first_name": profile.first_name if profile else None,
                    "last_name": profile.last_name if profile else None,
                    "phone": profile.phone if profile else None,
                    "address": profile.address if profile else None,
                    "city": profile.city if profile else None,
                    "region": profile.region if profile else None,
                    "country": profile.country if profile else None,
                    "completion_rate": profile.completion_rate if profile else 0,
                }
            }), 200
        finally:
            db.close()

    @app.put("/api/profile")
    def extra_update_profile():
        uid, err = require_auth()
        if err:
            return err
        data = request.get_json(silent=True) or {}
        db = get_db_session()
        try:
            profile = db.query(UserProfile).filter(UserProfile.user_id == uid).first()
            if not profile:
                profile = UserProfile(user_id=uid)
                db.add(profile)
            for field in ("first_name", "last_name", "phone", "address", "city", "region", "country"):
                if field in data:
                    setattr(profile, field, (data.get(field) or None))
            # completion simple
            fields = [profile.first_name, profile.last_name, profile.phone, profile.city, profile.country]
            filled = sum(1 for v in fields if v)
            profile.completion_rate = int((filled / len(fields)) * 100)
            profile.profile_completion = profile.completion_rate
            db.commit()
            return jsonify({"success": True, "completion_rate": profile.completion_rate}), 200
        finally:
            db.close()

    # -------------------- Shops --------------------

    @app.post("/api/shops")
    def extra_create_shop():
        uid, err = require_auth()
        if err:
            return err
        data = request.get_json(silent=True) or {}
        name = (data.get("name") or "").strip()
        if not name:
            return jsonify({"error": "Le nom de la boutique est requis"}), 400
        db = get_db_session()
        try:
            shop = Shop(
                owner_id=uid,
                name=name,
                description=data.get("description"),
                address=data.get("address"),
                city=data.get("city"),
                region=data.get("region"),
                country=data.get("country"),
                phone_contact=data.get("phone_contact"),
            )
            db.add(shop)
            db.commit()
            return jsonify({"success": True, "shop_id": shop.id}), 201
        finally:
            db.close()

    @app.get("/api/shops")
    def extra_list_shops():
        owner_id = request.args.get("owner_id", type=int)
        db = get_db_session()
        try:
            q = db.query(Shop)
            if owner_id:
                q = q.filter(Shop.owner_id == owner_id)
            shops = q.order_by(Shop.created_at.desc()).all()
            return jsonify({"shops": [{
                "id": s.id, "name": s.name, "description": s.description,
                "city": s.city, "country": s.country, "phone_contact": s.phone_contact,
                "owner_id": s.owner_id, "status": s.status,
            } for s in shops], "total": len(shops)}), 200
        finally:
            db.close()

    @app.get("/api/shops/<int:shop_id>")
    def extra_get_shop(shop_id: int):
        db = get_db_session()
        try:
            s = db.get(Shop, shop_id)
            if not s:
                return jsonify({"error": "Boutique introuvable"}), 404
            return jsonify({
                "id": s.id, "name": s.name, "description": s.description,
                "address": s.address, "city": s.city, "region": s.region, "country": s.country,
                "phone_contact": s.phone_contact, "status": s.status, "owner_id": s.owner_id,
            }), 200
        finally:
            db.close()

    @app.put("/api/shops/<int:shop_id>")
    def extra_update_shop(shop_id: int):
        uid, err = require_auth()
        if err:
            return err
        data = request.get_json(silent=True) or {}
        db = get_db_session()
        try:
            s = db.get(Shop, shop_id)
            if not s:
                return jsonify({"error": "Boutique introuvable"}), 404
            if s.owner_id != uid:
                return jsonify({"error": "Accès refusé"}), 403
            for field in ("name", "description", "address", "city", "region", "country", "phone_contact", "status"):
                if field in data and data[field] is not None:
                    setattr(s, field, data[field])
            db.commit()
            return jsonify({"success": True, "shop_id": s.id}), 200
        finally:
            db.close()

    # -------------------- Parts --------------------

    @app.get("/api/parts")
    def extra_list_parts():
        qtext = (request.args.get("q") or "").strip()
        category = (request.args.get("category") or "").strip()
        db = get_db_session()
        try:
            q = db.query(Part)
            if qtext:
                like = f"%{qtext}%"
                q = q.filter(or_(Part.name.ilike(like), Part.brand.ilike(like), Part.description.ilike(like)))
            if category:
                q = q.filter(Part.category.ilike(f"%{category}%"))
            parts = q.order_by(Part.created_at.desc()).limit(100).all()
            return jsonify({"parts": [{
                "id": p.id, "name": p.name, "category": p.category, "brand": p.brand,
                "condition": p.condition, "price": p.price, "quantity": p.quantity,
                "status": p.status, "owner_id": p.owner_id,
            } for p in parts], "total": len(parts)}), 200
        finally:
            db.close()

    @app.get("/api/parts/<int:part_id>")
    def extra_get_part(part_id: int):
        db = get_db_session()
        try:
            p = db.get(Part, part_id)
            if not p:
                return jsonify({"error": "Pièce introuvable"}), 404
            return jsonify({
                "id": p.id, "name": p.name, "category": p.category, "part_type": p.part_type,
                "brand": p.brand, "description": p.description, "manufacturer_reference": p.manufacturer_reference,
                "condition": p.condition, "price": p.price, "availability": p.availability,
                "quantity": p.quantity, "status": p.status, "owner_id": p.owner_id,
            }), 200
        finally:
            db.close()

    @app.put("/api/parts/<int:part_id>")
    def extra_update_part(part_id: int):
        uid, err = require_auth()
        if err:
            return err
        data = request.get_json(silent=True) or {}
        db = get_db_session()
        try:
            p = db.get(Part, part_id)
            if not p:
                return jsonify({"error": "Pièce introuvable"}), 404
            if p.owner_id != uid:
                return jsonify({"error": "Accès refusé"}), 403
            for field in ("name", "category", "part_type", "brand", "description", "manufacturer_reference", "condition", "availability", "status"):
                if field in data and data[field] is not None:
                    setattr(p, field, data[field])
            if "price" in data and data["price"] is not None:
                p.price = float(data["price"])
            if "quantity" in data and data["quantity"] is not None:
                p.quantity = int(data["quantity"])
            db.commit()
            return jsonify({"success": True, "part_id": p.id}), 200
        finally:
            db.close()

    # -------------------- Bookings --------------------

    @app.post("/api/bookings")
    def extra_create_booking():
        uid, err = require_auth()
        if err:
            return err
        data = request.get_json(silent=True) or {}
        vehicle_id = data.get("vehicle_id")
        if not vehicle_id:
            return jsonify({"error": "vehicle_id requis"}), 400
        db = get_db_session()
        try:
            vehicle = db.get(Vehicle, int(vehicle_id))
            if not vehicle:
                return jsonify({"error": "Véhicule introuvable"}), 404
            booking = Booking(
                vehicle_id=vehicle.id,
                client_id=uid,
                concessionnaire_id=vehicle.owner_id,
                status=BookingStatus.REQUESTED,
                notes=data.get("notes"),
            )
            db.add(booking)
            db.commit()
            return jsonify({"success": True, "booking_id": booking.id, "status": _enum_value(booking.status)}), 201
        finally:
            db.close()

    @app.get("/api/bookings")
    def extra_list_bookings():
        uid, err = require_auth()
        if err:
            return err
        db = get_db_session()
        try:
            rows = db.query(Booking).filter((Booking.client_id == uid) | (Booking.concessionnaire_id == uid)).order_by(Booking.created_at.desc()).all()
            return jsonify({"bookings": [{
                "id": b.id, "vehicle_id": b.vehicle_id, "client_id": b.client_id,
                "concessionnaire_id": b.concessionnaire_id, "status": _enum_value(b.status),
                "notes": b.notes, "created_at": b.created_at.isoformat() if b.created_at else None,
            } for b in rows], "total": len(rows)}), 200
        finally:
            db.close()

    @app.put("/api/bookings/<int:booking_id>")
    def extra_update_booking(booking_id: int):
        uid, err = require_auth()
        if err:
            return err
        data = request.get_json(silent=True) or {}
        db = get_db_session()
        try:
            b = db.get(Booking, booking_id)
            if not b:
                return jsonify({"error": "Réservation introuvable"}), 404
            if uid not in (b.client_id, b.concessionnaire_id):
                return jsonify({"error": "Accès refusé"}), 403
            status = data.get("status")
            if status:
                b.status = BookingStatus[status] if status in BookingStatus.__members__ else BookingStatus(status)
            if "notes" in data:
                b.notes = data.get("notes")
            db.commit()
            return jsonify({"success": True, "booking_id": b.id, "status": _enum_value(b.status)}), 200
        finally:
            db.close()

    # -------------------- Messaging (simple) --------------------

    @app.post("/api/conversations")
    def extra_create_conversation():
        uid, err = require_auth()
        if err:
            return err
        data = request.get_json(silent=True) or {}
        recipient_id = data.get("recipient_id")
        if not recipient_id:
            return jsonify({"error": "recipient_id requis"}), 400
        db = get_db_session()
        try:
            conv = Conversation(context_type=data.get("context_type"), context_id=data.get("context_id"))
            db.add(conv)
            db.flush()
            db.add(ConversationParticipant(conversation_id=conv.id, user_id=uid, role_in_conversation="owner"))
            if int(recipient_id) != int(uid):
                db.add(ConversationParticipant(conversation_id=conv.id, user_id=int(recipient_id), role_in_conversation="participant"))
            initial = (data.get("message") or "").strip()
            if initial:
                db.add(Message(conversation_id=conv.id, sender_id=uid, recipient_id=int(recipient_id), content=initial))
            db.commit()
            return jsonify({"success": True, "conversation_id": conv.id}), 201
        finally:
            db.close()

    @app.get("/api/conversations")
    def extra_list_conversations():
        uid, err = require_auth()
        if err:
            return err
        db = get_db_session()
        try:
            rows = (
                db.query(Conversation)
                .join(ConversationParticipant, ConversationParticipant.conversation_id == Conversation.id)
                .filter(ConversationParticipant.user_id == uid)
                .order_by(Conversation.updated_at.desc())
                .all()
            )
            return jsonify({"conversations": [{
                "id": c.id, "context_type": c.context_type, "context_id": c.context_id,
                "updated_at": c.updated_at.isoformat() if c.updated_at else None,
            } for c in rows], "total": len(rows)}), 200
        finally:
            db.close()

    @app.post("/api/conversations/<int:conv_id>/messages")
    def extra_send_message(conv_id: int):
        uid, err = require_auth()
        if err:
            return err
        data = request.get_json(silent=True) or {}
        content = (data.get("content") or "").strip()
        if not content:
            return jsonify({"error": "content requis"}), 400
        db = get_db_session()
        try:
            conv = db.get(Conversation, conv_id)
            if not conv:
                return jsonify({"error": "Conversation introuvable"}), 404
            msg = Message(conversation_id=conv_id, sender_id=uid, content=content)
            db.add(msg)
            conv.updated_at = datetime.utcnow()
            db.commit()
            return jsonify({"success": True, "message_id": msg.id}), 201
        finally:
            db.close()

    @app.get("/api/conversations/<int:conv_id>/messages")
    def extra_list_messages(conv_id: int):
        uid, err = require_auth()
        if err:
            return err
        db = get_db_session()
        try:
            msgs = db.query(Message).filter(Message.conversation_id == conv_id).order_by(Message.created_at.asc()).all()
            return jsonify({"messages": [{
                "id": m.id, "sender_id": m.sender_id, "content": m.content,
                "created_at": m.created_at.isoformat() if m.created_at else None,
                "read": m.read_by_recipient,
            } for m in msgs], "total": len(msgs)}), 200
        finally:
            db.close()

    # -------------------- Notifications --------------------

    @app.get("/api/notifications")
    def extra_list_notifications():
        uid, err = require_auth()
        if err:
            return err
        db = get_db_session()
        try:
            rows = db.query(Notification).filter(Notification.user_id == uid).order_by(Notification.created_at.desc()).limit(50).all()
            return jsonify({"notifications": [{
                "id": n.id, "type": n.type, "title": n.title, "content": n.content,
                "is_read": n.is_read, "created_at": n.created_at.isoformat() if n.created_at else None,
            } for n in rows], "total": len(rows)}), 200
        finally:
            db.close()

    @app.put("/api/notifications/<int:notif_id>/read")
    def extra_mark_notification_read(notif_id: int):
        uid, err = require_auth()
        if err:
            return err
        db = get_db_session()
        try:
            n = db.get(Notification, notif_id)
            if not n or n.user_id != uid:
                return jsonify({"error": "Notification introuvable"}), 404
            n.is_read = True
            n.read_at = datetime.utcnow()
            db.commit()
            return jsonify({"success": True}), 200
        finally:
            db.close()

    # -------------------- Subscriptions --------------------

    @app.get("/api/subscriptions/me")
    def extra_my_subscription():
        uid, err = require_auth()
        if err:
            return err
        db = get_db_session()
        try:
            sub = db.query(Subscription).filter(Subscription.user_id == uid).order_by(Subscription.created_at.desc()).first()
            if not sub:
                return jsonify({"subscription": None}), 200
            return jsonify({"subscription": {
                "id": sub.id, "package_type": sub.package_type, "tier": sub.tier,
                "status": sub.status, "quota_total": sub.quota_total, "quota_used": sub.quota_used,
                "quota_remaining": sub.quota_remaining, "shops_allowed": sub.shops_allowed,
            }}), 200
        finally:
            db.close()

    @app.post("/api/subscriptions")
    def extra_create_subscription():
        uid, err = require_auth()
        if err:
            return err
        data = request.get_json(silent=True) or {}
        tier = (data.get("tier") or "Classic").strip()
        package_type = (data.get("package_type") or "concessionnaire").strip()
        plans = {
            "Classic": (10, 1), "Extra": (25, 2), "Superieur": (50, 5),
            "Premium": (10, 1), "Diamond": (50, 3), "Elite": (200, 10),
        }
        quota, shops_allowed = plans.get(tier, (10, 1))
        db = get_db_session()
        try:
            sub = Subscription(
                user_id=uid, package_type=package_type, tier=tier,
                start_date=datetime.utcnow(), status="active",
                quota_total=quota, quota_used=0, quota_remaining=quota, shops_allowed=shops_allowed,
            )
            db.add(sub)
            db.commit()
            return jsonify({"success": True, "subscription_id": sub.id, "tier": tier}), 201
        finally:
            db.close()

    # -------------------- Admin (basique) --------------------

    @app.get("/api/admin/summary")
    def extra_admin_summary():
        uid = current_user_id()
        if not uid:
            return jsonify({"error": "Non authentifié"}), 401
        db = get_db_session()
        try:
            user = db.get(User, uid)
            if not user or _enum_value(user.role) != "admin":
                return jsonify({"error": "Accès réservé à l'administrateur"}), 403
            return jsonify({
                "users": db.query(User).count(),
                "vehicles": db.query(Vehicle).count(),
                "parts": db.query(Part).count(),
                "shops": db.query(Shop).count(),
                "bookings": db.query(Booking).count(),
                "conversations": db.query(Conversation).count(),
            }), 200
        finally:
            db.close()

    # -------------------- Public stats (for homepage) --------------------

    @app.get("/api/stats/public")
    def extra_public_stats():
        db = get_db_session()
        try:
            return jsonify({
                "vehicles": db.query(Vehicle).count(),
                "professionals": db.query(User).count(),
                "shops": db.query(Shop).count(),
            }), 200
        finally:
            db.close()

    # -------------------- Pages catégories --------------------

    @app.get("/pieces")
    def extra_pieces_page():
        q = (request.args.get("q") or "").strip()
        category = (request.args.get("category") or "").strip()
        db = get_db_session()
        try:
            query = db.query(Part)
            if q:
                like = f"%{q}%"
                query = query.filter(or_(Part.name.ilike(like), Part.brand.ilike(like), Part.description.ilike(like)))
            if category:
                query = query.filter(Part.category.ilike(f"%{category}%"))
            parts = query.order_by(Part.created_at.desc()).limit(60).all()
            return render_template("pieces.html", parts=parts, q=q, category=category)
        finally:
            db.close()

    @app.get("/chauffeurs")
    def extra_chauffeurs_page():
        q = (request.args.get("q") or "").strip()
        db = get_db_session()
        try:
            query = db.query(User).filter(User.role == RoleType.DRIVER)
            if q:
                like = f"%{q}%"
                query = query.filter(or_(User.username.ilike(like), User.email.ilike(like)))
            drivers = query.order_by(User.created_at.desc()).limit(60).all()
            profiles = {p.user_id: p for p in db.query(UserProfile).filter(UserProfile.user_id.in_([u.id for u in drivers] or [0])).all()}
            return render_template("chauffeurs.html", drivers=drivers, profiles=profiles, q=q)
        finally:
            db.close()

    @app.get("/mecaniciens")
    def extra_mecaniciens_page():
        q = (request.args.get("q") or "").strip()
        db = get_db_session()
        try:
            query = db.query(User).filter(User.role == RoleType.MECHANIC)
            if q:
                like = f"%{q}%"
                query = query.filter(or_(User.username.ilike(like), User.email.ilike(like)))
            mechanics = query.order_by(User.created_at.desc()).limit(60).all()
            profiles = {p.user_id: p for p in db.query(UserProfile).filter(UserProfile.user_id.in_([u.id for u in mechanics] or [0])).all()}
            return render_template("mecaniciens.html", mechanics=mechanics, profiles=profiles, q=q)
        finally:
            db.close()

    @app.get("/professionnels")
    def extra_professionnels_page():
        role = (request.args.get("role") or "").strip()
        db = get_db_session()
        try:
            query = db.query(User)
            if role:
                try:
                    query = query.filter(User.role == RoleType[role.upper()])
                except Exception:
                    pass
            users = query.order_by(User.created_at.desc()).limit(60).all()
            profiles = {p.user_id: p for p in db.query(UserProfile).filter(UserProfile.user_id.in_([u.id for u in users] or [0])).all()}
            return render_template("professionnels.html", users=users, profiles=profiles, role=role)
        finally:
            db.close()

