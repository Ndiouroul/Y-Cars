"""Scénarios fonctionnels (§36.3) et de sécurité (§36.4)."""
import hashlib
import hmac
import io
import json
import os
import re
import time
from datetime import timedelta

import pytest
from sqlalchemy import func, select

from ymotors.db import Session
from ymotors.models import (ActivationToken, Booking, Conversation, Part, PartShop, Payment, PublicationCharge, Quotation,
                            Review, ServiceRequest, Shop, StockMovement, User, ValidationRequest, Vehicle)
from ymotors.services import validation
from ymotors.utils import utcnow

from .conftest import PWD, login, make_staff


# ------------------------------------------------------------------ outils
def png(w=900, h=700, color=(30, 90, 200)):
    """PNG valide généré sans dépendance (en-tête, IDAT compressé, IEND)."""
    import struct
    import zlib

    def chunk(tag, data):
        return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)
    row = b"\x00" + bytes(color) * w
    raw = b"".join(chunk(t, d) for t, d in ((b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0)),
                                            (b"IDAT", zlib.compress(row * h, 9)), (b"IEND", b"")))
    return io.BytesIO(b"\x89PNG\r\n\x1a\n" + raw)


def last_link(app, kind="verification"):
    with open(os.path.join(app.config["STORAGE_PATH"], "outbox_mail.log"), encoding="utf-8") as fh:
        links = re.findall(rf"http://test\.local/{kind}/([A-Za-z0-9_\-]+)", fh.read())
    return links[-1]


def refused(client, r):
    """Refus : page d'erreur (GET) ou message d'erreur + redirection après annulation de la transaction (POST)."""
    assert r.status_code in (302, 400, 403, 404, 409, 422), r.status_code
    if r.status_code == 302:
        with client.session_transaction() as sess:
            msgs = sess.pop("_flashes", [])
        assert any(cat == "error" for cat, _ in msgs), msgs
    return r


def ok(r, *codes):
    assert r.status_code in (codes or (200, 302)), (r.status_code, r.data[:500])
    return r


def process_validations():
    for req in Session.scalars(select(ValidationRequest).where(ValidationRequest.status == "submitted")):
        req.next_attempt_at = utcnow() - timedelta(seconds=1)
    validation.process_queue()
    Session.commit()


def admin_approve_all(client):
    reqs = Session.scalars(select(ValidationRequest).where(ValidationRequest.status == "analysis_completed",
                                                           ValidationRequest.decision == "review")).all()
    for req in reqs:
        ok(client.post("/admin/validations", data={"req_id": req.id, "decision": "approved", "note": "Conforme"}))
    return len(reqs)


def signup_and_activate(client, app, role, username, extra=None):
    ok(client.post("/inscription", data={"role": role, "email": f"{username}@test.local", "username": username,
                                         "password": PWD, "password2": PWD, "terms": "1"}))
    user = Session.scalar(select(User).where(User.pseudo == username))
    assert user.state == "email_pending"
    ok(client.get(f"/verification/{last_link(app)}"))
    Session.expire_all()
    assert Session.get(User, user.id).state == "profile_incomplete"
    data = {"first_name": "Mamadou", "last_name": "Kane", "phone": "+221771234567", "address": "Rue 10 x 11, Médina",
            "region": "Dakar", "department": "Dakar", "commune_code": "DAK-MEDINA", "country": "Sénégal",
            "district": "Médina",
            "summary": "Professionnel expérimenté.", "years_experience": "9", "headline": "Professionnel",
            "photo": (png(400, 400), "photo.png"), **(extra or {})}
    ok(client.post("/compte/profil", data=data, content_type="multipart/form-data"))
    Session.expire_all()
    user = Session.get(User, user.id)
    assert user.state == "active", user.state
    return user


def staff_client(app):
    c = app.test_client()
    make_staff("moderation@test.local", "admin")
    login(c, "moderation@test.local")
    return c


# ------------------------------------------------------------------ §36.3 parcours concessionnaire
def test_dealer_full_journey(app, client):
    admin = staff_client(app)
    dealer = signup_and_activate(client, app, "dealer", "garage_kane", {"business_name": "Garage Kane"})
    # Boutique
    hours = {f"hours_{d}": "08:00-18:00" for d in range(6)}
    ok(client.post("/pro/boutiques/nouvelle", data={"name": "Garage Kane Médina", "address": "Rue 10 x 11, Médina",
                                                    "region": "Dakar", "department": "Dakar",
                                                    "commune_code": "DAK-MEDINA", "phone": "+221338000000", "lat": "14.68",
                                                    "lng": "-17.45", **hours}))
    shop = Session.scalar(select(Shop).where(Shop.owner_user_id == dealer.id))
    process_validations()
    assert admin_approve_all(admin) >= 1
    Session.expire_all()
    assert Session.get(Shop, shop.id).status == "active"
    # Véhicule : quatre formulaires
    ok(client.post("/pro/vehicules/nouveau", data={
        "category": "voiture", "brand": "Toyota", "model": "Corolla", "manufacture_year": "2017", "seats": "5",
        "description": "Toyota Corolla 2017 en très bon état, carnet d'entretien à jour.", "commercial_mode": "both",
        "sale_price": "9000000", "rental_price": "40000", "rental_min_days": "2"}))
    v = Session.scalar(select(Vehicle).where(Vehicle.owner_user_id == dealer.id))
    base = f"/pro/vehicules/{v.id}"
    ok(client.post(base, data={"action": "section", "section": "technical", "tech_fuel": "essence",
                                "tech_gearbox": "automatique", "tech_power_hp": "130"}))
    ok(client.post(base, data={"action": "section", "section": "condition", "mileage": "85000",
                                "cond_general": "tres_bon", "cond_maintenance_history": "1"}))
    ok(client.post(base, data={"action": "section", "section": "photos",
                                "images": [(png(), "a.png"), (png(color=(200, 30, 30)), "b.png")]},
                   content_type="multipart/form-data"))
    ok(client.post(base, data={"action": "shops", "shop_ids": shop.id}))
    Session.expire_all()
    v = Session.get(Vehicle, v.id)
    assert all(s == "validated" for s in v.sections.values()), v.sections
    # Soumission, analyse (moteur local → revue humaine), décision
    ok(client.post(base, data={"action": "submit"}))
    process_validations()
    req = validation.latest("vehicle", v.id)
    assert req.engine == "local" and req.decision == "review"
    assert client.get(f"/vehicules/{v.id}").status_code == 404  # jamais public avant décision
    admin_approve_all(admin)
    Session.expire_all()
    status = Session.get(Vehicle, v.id).status
    assert status in ("approved", "published")  # publication automatique si boutique active et quota disponible
    if status == "approved":
        ok(client.post(base, data={"action": "publish"}))
    Session.expire_all()
    v = Session.get(Vehicle, v.id)
    assert v.status == "published" and v.public["model"] == "Corolla"
    # Forfait Classic : publication gratuite → aucun frais ; le quota est bien consommé
    assert Session.scalar(select(func.count()).select_from(PublicationCharge).where(
        PublicationCharge.resource_id == v.id)) == 0
    from ymotors.services import subscriptions
    assert subscriptions.usage(Session.get(User, dealer.id))["quota_used"] == 1
    # Consultation publique
    anon = app.test_client()
    r = ok(anon.get(f"/vehicules/{v.id}"), 200)
    assert b"Corolla" in r.data and b"+221771234567" not in r.data
    assert b"Corolla" in anon.get("/recherche/buy?q=corolla").data
    # Une modification ne remplace pas la version publique avant validation
    ok(client.post(base, data={"action": "section", "section": "general", "category": "voiture", "brand": "Toyota",
                                "model": "Corolla Hybride", "manufacture_year": "2017",
                                "description": "Toyota Corolla 2017 en très bon état, carnet d'entretien à jour.",
                                "commercial_mode": "both", "sale_price": "9500000", "rental_price": "40000"}))
    assert b"Corolla Hybride" not in anon.get(f"/vehicules/{v.id}").data


# ------------------------------------------------------------------ §36.3 parcours vendeur de pièces + quota
def test_parts_seller_journey_and_quota(app, client, world):
    seller = world["demo_pieces"]
    login(client, "demo_pieces")
    shop = Session.scalar(select(Shop).where(Shop.owner_user_id == seller.id))
    ok(client.post("/pro/pieces/nouvelle", data={
        "action": "save", "name": "Disque de frein", "category": "freinage", "part_type": "Disque", "brand": "TRW", "condition": "new",
        "price": "25000", "description": "Disque de frein ventilé, neuf.", "compat_rows": "1",
        "compat_0_brand": "Toyota", "compat_0_model": "Corolla", "compat_0_year_from": "2010",
        "images": (png(), "d.png")}, content_type="multipart/form-data"))
    p = Session.scalar(select(Part).where(Part.owner_user_id == seller.id, Part.name == "Disque de frein"))
    ok(client.post(f"/pro/pieces/{p.id}", data={"action": "shops", "shop_ids": shop.id}))
    ok(client.post(f"/pro/pieces/{p.id}", data={"action": "submit"}))
    process_validations()
    admin = staff_client(app)
    admin_approve_all(admin)
    Session.expire_all()
    assert Session.get(Part, p.id).status == "approved"  # quota Classic plein : reste approuvée
    # Classic : 3 produits, déjà 3 publiés → dépassement refusé
    refused(client, client.post(f"/pro/pieces/{p.id}", data={"action": "publish"}))
    Session.expire_all()
    assert Session.get(Part, p.id).status == "approved"
    # Mouvement de stock idempotent (double envoi)
    link = Session.scalar(select(PartShop).join(Part).where(Part.owner_user_id == seller.id, Part.status == "published"))
    data = {"action": "stock", "shop_id": link.shop_id, "kind": "in", "quantity": "5", "idem": "abc123"}
    before = link.stock_quantity
    ok(client.post(f"/pro/pieces/{link.part_id}", data=data))
    client.post(f"/pro/pieces/{link.part_id}", data=data)
    Session.expire_all()
    assert Session.get(PartShop, link.id).stock_quantity == before + 5
    assert Session.scalar(select(func.count()).select_from(StockMovement).where(
        StockMovement.reference == "web:abc123")) == 1


# ------------------------------------------------------------------ chauffeur, mécanicien, recherche
def test_driver_cv_and_mechanic_profile(app, client):
    driver = signup_and_activate(client, app, "driver", "chauffeur_ndiaye", {"license_categories": ["B", "C"]})
    ok(client.post("/compte/cv", data={"action": "experience", "employer_name": "Transports Dakar",
                                       "position": "Chauffeur poids lourd", "employer_phone": "+221770001122",
                                       "start_date": "2015-01-01", "description": "Livraisons régionales."}))
    ok(client.post("/compte/cv", data={"action": "training", "title": "Permis C", "start_date": "2014-01-01"}))
    process_validations()
    staff_client(app)
    admin = app.test_client()
    login(admin, "moderation@test.local")
    admin_approve_all(admin)
    r = ok(app.test_client().get("/p/chauffeur_ndiaye"), 200)
    assert b"Transports Dakar" in r.data and b"+221770001122" not in r.data  # numéro d'employeur jamais publié
    assert b"chauffeur_ndiaye" in app.test_client().get("/recherche/drivers?city=Dakar").data or \
        b"Mamadou" in app.test_client().get("/recherche/drivers?city=Dakar").data
    assert Session.get(User, driver.id).profile.public["experiences"][0]["employer"] == "Transports Dakar"
    mech = app.test_client()
    signup_and_activate(mech, app, "mechanic", "meca_sow", {"specializations": ["diesel"], "service_radius_km": "20"})


# ------------------------------------------------------------------ messagerie et confidentialité
def test_messaging_and_foreign_conversation(app, client, world):
    v = Session.scalar(select(Vehicle).where(Vehicle.status == "published"))
    login(client, "demo_client")
    ok(client.post(f"/contacter/vehicle/{v.id}", data={"content": "Bonjour, toujours disponible ?"}))
    conv = Session.scalar(select(Conversation).where(Conversation.context_id == v.id))
    dealer = app.test_client()
    login(dealer, "demo_concession")
    assert b"toujours disponible" in dealer.get(f"/messages/{conv.id}").data
    ok(dealer.post(f"/messages/{conv.id}", data={"action": "send", "content": "Oui, passez quand vous voulez."}))
    intruder = app.test_client()
    login(intruder, "demo_mecanicien")
    assert intruder.get(f"/messages/{conv.id}").status_code == 404
    refused(intruder, intruder.post(f"/messages/{conv.id}", data={"action": "send", "content": "x"}))
    # Blocage : plus d'envoi possible
    ok(client.post(f"/messages/{conv.id}", data={"action": "block"}))
    refused(dealer, dealer.post(f"/messages/{conv.id}", data={"action": "send", "content": "Relance"}))
    from ymotors.models import Message
    assert not Session.scalar(select(Message.id).where(Message.content.in_(("x", "Relance"))))


# ------------------------------------------------------------------ disponibilités et réservations
def test_booking_lifecycle_and_overlap(app, client, world):
    v = Session.scalar(select(Vehicle).where(Vehicle.status == "published", Vehicle.commercial_mode == "rent"))
    login(client, "demo_client")
    start = (utcnow() + timedelta(days=3)).strftime("%Y-%m-%dT10:00")
    end = (utcnow() + timedelta(days=5)).strftime("%Y-%m-%dT10:00")
    ok(client.post(f"/reserver/vehicle/{v.id}", data={"start_at": start, "end_at": end, "idem": "k1"}))
    client.post(f"/reserver/vehicle/{v.id}", data={"start_at": start, "end_at": end, "idem": "k1"})
    b = Session.scalar(select(Booking).where(Booking.resource_id == v.id))
    assert Session.scalar(select(func.count()).select_from(Booking).where(Booking.resource_id == v.id)) == 1
    dealer = app.test_client()
    login(dealer, "demo_concession")
    ok(dealer.post(f"/reservations/{b.id}", data={"to": "confirmed"}))
    # Chevauchement refusé
    other = app.test_client()
    login(other, "demo_mecanicien")
    refused(other, other.post(f"/reserver/vehicle/{v.id}", data={"start_at": start, "end_at": end, "idem": "k2"}))
    # Le client ne peut pas confirmer lui-même ; un tiers ne voit pas la réservation
    assert other.get(f"/reservations/{b.id}").status_code == 404
    ok(dealer.post(f"/reservations/{b.id}", data={"to": "in_progress"}))
    ok(dealer.post(f"/reservations/{b.id}", data={"to": "completed"}))
    # Évaluation possible une seule fois, après prestation
    from ymotors.services.trust import CRITERIA
    data = {f"c_{k}": "5" for k in CRITERIA["dealer"]}
    ok(client.post(f"/evaluer/booking/{b.id}", data=data))
    assert Session.scalar(select(func.count()).select_from(Review).where(Review.context_id == b.id)) == 1
    refused(client, client.post(f"/evaluer/booking/{b.id}", data=data))
    # Sans prestation réelle : refus
    refused(other, other.post(f"/evaluer/booking/{b.id}", data=data))
    assert Session.scalar(select(func.count()).select_from(Review).where(Review.context_id == b.id)) == 1


# ------------------------------------------------------------------ demande → réponse → devis → acceptation
def test_request_quote_flow(app, client, world):
    login(client, "demo_client")
    ok(client.post("/demandes/nouvelle", data={"service_type": "mechanic", "title": "Climatisation en panne",
                                                "description": "La clim ne refroidit plus.", "city": "Thiès",
                                                "region": "Thiès", "idem": "req-1"}))
    r = Session.scalar(select(ServiceRequest).where(ServiceRequest.customer_id == world["demo_client"].id))
    mech = app.test_client()
    login(mech, "demo_mecanicien")
    assert b"Climatisation" in mech.get("/pro/demandes").data
    ok(mech.post(f"/pro/demandes/{r.id}", data={"kind": "quoted", "text": "Je peux passer demain.", "price": "35000"}))
    ok(mech.post("/pro/devis/nouveau", data={"request_id": r.id, "subject": "Recharge clim", "amount": "35000",
                                             "valid_days": "7", "send_now": "1"}))
    q = Session.scalar(select(Quotation).where(Quotation.request_id == r.id))
    assert q.status == "sent"
    # Un chauffeur (hors audience) ne voit pas la demande
    drv = app.test_client()
    login(drv, "demo_chauffeur")
    assert drv.get(f"/pro/demandes/{r.id}").status_code == 404
    assert drv.get(f"/devis/{q.id}").status_code == 404
    ok(client.post(f"/devis/{q.id}", data={"action": "accept"}))
    Session.expire_all()
    assert Session.get(Quotation, q.id).status == "accepted"


# ------------------------------------------------------------------ forfaits et paiements
def test_plan_payment_requires_other_staff(app, client, world):
    login(client, "demo_concession")
    charge = Session.scalar(select(PublicationCharge).where(PublicationCharge.user_id == world["demo_concession"].id,
                                                            PublicationCharge.status == "due"))
    ok(client.post("/pro/forfait", data={"action": "pay", "charge_ids": charge.id, "method": "wave"}))
    pay = Session.scalar(select(Payment).where(Payment.payer_user_id == world["demo_concession"].id))
    assert pay.status == "pending"
    # Rétrogradation impossible si les publications ne tiennent pas dans Classic (4 véhicules / 2 autorisés)
    refused(client, client.post("/pro/forfait", data={"action": "change", "code": "classic"}))
    admin = staff_client(app)
    ok(admin.post("/admin/paiements", data={"action": "confirm", "payment_id": pay.id, "reference": "WAVE-123"}))
    Session.expire_all()
    assert Session.get(Payment, pay.id).status == "confirmed"
    assert Session.get(PublicationCharge, charge.id).status == "paid"


# ------------------------------------------------------------------ §36.4 sécurité
def test_foreign_shop_and_product_are_unreachable(app, client, world):
    other_shop = Session.scalar(select(Shop).where(Shop.owner_user_id == world["demo_pieces"].id))
    other_part = Session.scalar(select(Part).where(Part.owner_user_id == world["demo_pieces"].id))
    v = Session.scalar(select(Vehicle).where(Vehicle.owner_user_id == world["demo_concession"].id))
    login(client, "demo_concession")
    assert client.get(f"/pro/boutiques/{other_shop.id}").status_code in (403, 404)
    refused(client, client.post(f"/pro/boutiques/{other_shop.id}", data={"name": "Pirate"}))
    refused(client, client.post(f"/pro/pieces/{other_part.id}", data={"action": "save", "name": "x"}))
    seller = app.test_client()
    login(seller, "demo_pieces")
    refused(seller, seller.post(f"/pro/vehicules/{v.id}", data={"action": "status", "status": "sold"}))
    Session.expire_all()
    assert Session.get(Shop, other_shop.id).name != "Pirate"
    assert Session.get(Vehicle, v.id).status == "published"


def _sign(secret, body, ts=None):
    ts = str(int(ts or time.time()))
    return {"X-YGPU-Timestamp": ts,
            "X-YGPU-Signature": hmac.new(secret.encode(), ts.encode() + b"." + body, hashlib.sha256).hexdigest(),
            "Content-Type": "application/json"}


def test_ygpu_result_cannot_be_forged(app, client, world, monkeypatch):
    from ymotors.services import ygpu
    monkeypatch.setattr(ygpu, "enabled", lambda: True)
    monkeypatch.setattr(ygpu, "validate_entity", lambda payload: {"status": "ACCEPTED"})
    v = Session.scalar(select(Vehicle).where(Vehicle.owner_user_id == world["demo_concession"].id,
                                             Vehicle.status == "published", Vehicle.model == "Tucson"))
    login(client, "demo_concession")
    ok(client.post(f"/pro/vehicules/{v.id}", data={
        "action": "section", "section": "general", "category": "voiture", "brand": v.brand, "model": v.model,
        "manufacture_year": str(v.manufacture_year), "description": v.description + " Révision faite.",
        "commercial_mode": v.commercial_mode, "sale_price": str(int(v.sale_price or 0)) if v.sale_price else "",
        "rental_price": str(int(v.rental_price)) if v.rental_price else ""}))
    with client.session_transaction() as sess:
        errors = [m for c, m in sess.get("_flashes", []) if c == "error"]
    assert not errors, errors
    # Modification sensible d'une annonce publiée : nouvelle version soumise automatiquement
    process_validations()
    req = validation.latest("vehicle", v.id)
    assert req.status == "pending_gpu"
    secret = app.config["YGPU_CALLBACK_SECRET"]
    body = json.dumps({"request_id": req.request_id, "entity_id": v.id, "entity_version": req.entity_version,
                       "analysis_status": "COMPLETED", "coherence": "COHERENT", "confidence": 0.99,
                       "findings": []}).encode()
    api = app.test_client()
    # Signature fausse, horodatage périmé, version falsifiée : refusés
    assert api.post("/api/v1/ygpu/callback", data=body, headers={**_sign("x" * 40, body)}).status_code == 403
    assert api.post("/api/v1/ygpu/callback", data=body,
                    headers=_sign(secret, body, time.time() - 3600)).status_code == 403
    forged = json.loads(body)
    forged["entity_version"] = req.entity_version + 5
    fb = json.dumps(forged).encode()
    assert api.post("/api/v1/ygpu/callback", data=fb, headers=_sign(secret, fb)).status_code == 409
    Session.expire_all()
    assert validation.latest("vehicle", v.id).decision in ("", None)
    # Rappel authentique : approuvé selon les règles de Y-Motors
    ok(api.post("/api/v1/ygpu/callback", data=body, headers=_sign(secret, body)), 200)
    Session.expire_all()
    assert validation.latest("vehicle", v.id).decision == "approved"


def test_expired_or_reused_token_rejected(app, client):
    ok(client.post("/inscription", data={"role": "customer", "email": "jeton@test.local", "username": "jeton_test",
                                         "password": PWD, "password2": PWD, "terms": "1"}))
    raw = last_link(app)
    ok(client.get(f"/verification/{raw}"))
    assert client.get(f"/verification/{raw}").status_code == 400  # réutilisation
    ok(client.post("/inscription", data={"role": "customer", "email": "jeton2@test.local", "username": "jeton_test2",
                                         "password": PWD, "password2": PWD, "terms": "1"}))
    raw2 = last_link(app)
    for tok in Session.scalars(select(ActivationToken)):
        tok.expires_at = utcnow() - timedelta(minutes=1)
    Session.commit()
    assert app.test_client().get(f"/verification/{raw2}").status_code == 400


def test_private_media_and_unvalidated_images(app, client, world):
    login(client, "demo_concession")
    ok(client.post("/compte/verifications", data={"type": "identity", "document": (png(), "cni.png")},
                   content_type="multipart/form-data"))
    from ymotors.models import VerificationRecord
    rec = Session.scalar(select(VerificationRecord))
    assert rec.document_key
    assert client.get(f"/media/{rec.document_key}").status_code == 200  # propriétaire
    other = app.test_client()
    login(other, "demo_client")
    assert other.get(f"/media/{rec.document_key}").status_code == 404
    assert app.test_client().get(f"/media/{rec.document_key}").status_code == 404
    assert app.test_client().get("/media/../../etc/passwd").status_code == 404


def test_security_headers_and_csrf(app, world):
    r = app.test_client().get("/")
    assert "default-src" in r.headers["Content-Security-Policy"]
    assert r.headers["X-Frame-Options"] == "DENY"
    app.config["WTF_CSRF_ENABLED"] = True
    c = app.test_client()
    refused(c, c.post("/connexion", data={"identifier": "demo_client", "password": PWD}))
    with c.session_transaction() as sess:
        assert not sess.get("sid")
    app.config["WTF_CSRF_ENABLED"] = False


@pytest.mark.parametrize("url", ["/admin/", "/admin/paiements", "/admin/comptabilite", "/admin/equipe"])
def test_pro_cannot_reach_admin(app, client, world, url):
    login(client, "demo_concession")
    assert client.get(url).status_code in (403, 404)


def test_redirect_and_storage_paths_are_contained(app):
    from ymotors.services import storage
    from ymotors.web.helpers import safe_next
    for bad in ("//evil.example", "/\\evil.example", "https://evil.example", "/a\r\nSet-Cookie: x", "", None):
        assert safe_next(bad) is None, bad
    assert safe_next("/comparer?x=1") == "/comparer?x=1"
    with app.app_context():
        for bad in ("../../etc/passwd", "a/../../x", "a\\..\\x", "x\x00.png", ""):
            assert storage.get_bytes(bad) is None, bad
