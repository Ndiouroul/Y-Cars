"""Paiements reçus par la plateforme : frais de publication (§11.5, §22.4).

Première version (§22.4) : mise en relation sans encaissement centralisé entre clients et professionnels.
La plateforme n'encaisse que ses propres frais :
- Wave / Orange Money : paiement en attente, confirmé par la notification signée de l'opérateur (HMAC) ;
- virement / espèces : confirmés par la comptabilité Y-Motors, jamais par le payeur lui-même ;
- portefeuille de rémunération GPU : débit immédiat, sérialisé et idempotent.
Chaque paiement confirmé produit un reçu numéroté et une écriture comptable (plateforme et professionnel).
"""
import hashlib
import hmac
import json

from flask import current_app
from sqlalchemy import select

from ..db import Session, lock_row
from ..models import Payment, PublicationCharge
from ..utils import Conflict, DomainError, Forbidden, NotFound, money, utcnow
from . import access
from .common import audit, emit, next_number, notify

METHODS = {"wave": "Wave", "orange_money": "Orange Money", "bank": "Virement bancaire", "cash": "Espèces",
           "gpu_wallet": "Rémunération GPU"}
MOBILE = ("wave", "orange_money")


def pay_charges(user, charge_ids, method, note=""):
    access.require_perm(user, "subscription.manage")
    if method not in METHODS:
        raise DomainError("Moyen de paiement invalide.")
    ids = [c for c in dict.fromkeys(charge_ids or []) if c]
    if not ids:
        raise DomainError("Sélectionnez au moins un frais.")
    rows = Session.scalars(lock_row(select(PublicationCharge).where(PublicationCharge.id.in_(ids)))).all()
    if len(rows) != len(ids) or any(c.user_id != user.id for c in rows):
        raise NotFound("Frais introuvable.")
    if any(c.status != "due" for c in rows):
        raise Conflict("Un des frais sélectionnés n'est plus dû.")
    pending = Session.scalars(select(Payment).where(Payment.payer_user_id == user.id,
                                                    Payment.status == "pending")).all()
    if any(set(p.charge_ids) & set(ids) for p in pending):
        raise Conflict("Un paiement est déjà en attente pour ces frais.")
    pay = Payment(reference=next_number("PAY"), payer_user_id=user.id, charge_ids=ids, method=method,
                  amount=money(sum(c.amount for c in rows)), note=(note or "").strip()[:255])
    Session.add(pay)
    Session.flush()
    if method == "gpu_wallet":
        from . import gpu
        gpu.debit(user, pay.amount, f"pay:{pay.id}", {"payment": pay.reference})
        _confirm(pay, "wallet", user)
    audit(user, "payment.created", "payment", pay.id, after={"amount": str(pay.amount), "method": method})
    return pay


def _confirm(pay, source, actor=None, provider_reference=None):
    if pay.status == "confirmed":
        return pay
    if provider_reference:
        if Session.scalar(select(Payment.id).where(Payment.provider_reference == provider_reference,
                                                   Payment.id != pay.id)):
            raise Conflict("Cette référence de transaction est déjà utilisée.")
        pay.provider_reference = provider_reference
    pay.status, pay.confirmation_source, pay.confirmed_at = "confirmed", source, utcnow()
    pay.confirmed_by_id = getattr(actor, "id", None)
    pay.receipt_number = next_number("REC")
    for c in Session.scalars(lock_row(select(PublicationCharge).where(PublicationCharge.id.in_(pay.charge_ids)))):
        if c.status == "due":
            c.status, c.paid_at, c.payment_id = "paid", utcnow(), pay.id
    dims = {"scope_id": "platform", "party_id": pay.payer_user_id, "item_id": pay.id, "category": "publication"}
    emit("publication.payment.confirmed", pay.id, amount=pay.amount, method=pay.method, reference=pay.reference,
         dims=dims)
    # Côté professionnel : charge d'exploitation dans sa propre comptabilité.
    emit("pro.fees.paid", pay.id, amount=pay.amount, method=pay.method, reference=pay.reference,
         dims={"scope_id": f"user:{pay.payer_user_id}", "party_id": "ymotors", "item_id": pay.id,
               "category": "publication_fees"})
    notify(pay.payer_user_id, "billing", f"Paiement confirmé — reçu {pay.receipt_number}",
           f"{pay.amount} FCFA ({METHODS[pay.method]}).", link="/pro/forfait")
    return pay


def confirm_by_staff(actor, payment_id, provider_reference):
    access.require(access.can_finance(actor), "Réservé à la comptabilité Y-Motors.")
    pay = Session.scalar(lock_row(select(Payment).where(Payment.id == (payment_id or ""))))
    if not pay or pay.status != "pending":
        raise NotFound("Paiement en attente introuvable.")
    if pay.payer_user_id == actor.id:
        raise Forbidden("Vous ne pouvez pas confirmer votre propre paiement.")
    ref = (provider_reference or "").strip()[:60]
    if len(ref) < 4:
        raise DomainError("Référence de transaction obligatoire.")
    _confirm(pay, "staff", actor, ref)
    audit(actor, "payment.confirmed", "payment", pay.id, after={"reference": ref})
    return pay


def cancel(user, payment_id):
    pay = Session.scalar(lock_row(select(Payment).where(Payment.id == (payment_id or ""))))
    if not pay or pay.payer_user_id != user.id:
        raise NotFound("Paiement introuvable.")
    if pay.status != "pending":
        raise Conflict("Seul un paiement en attente s'annule.")
    pay.status = "cancelled"
    audit(user, "payment.cancelled", "payment", pay.id)
    return pay


def provider_webhook(provider, raw_body, signature):
    """Notification serveur à serveur de l'opérateur, signée HMAC-SHA256 du corps brut."""
    secret = {"wave": current_app.config.get("WAVE_WEBHOOK_SECRET"),
              "orange_money": current_app.config.get("ORANGE_MONEY_WEBHOOK_SECRET")}.get(provider)
    if not secret:
        raise NotFound("Opérateur inconnu.")
    expected = hmac.new(secret.encode(), raw_body, hashlib.sha256).hexdigest()
    if not hmac.compare_digest(expected, (signature or "").strip()):
        raise Forbidden("Signature invalide.")
    try:
        data = json.loads(raw_body)
        reference, tx = str(data["reference"])[:24], str(data["transaction_id"])[:60]
        amount, status = money(data["amount"]), str(data.get("status", "succeeded"))
    except (ValueError, KeyError, TypeError):
        raise DomainError("Notification mal formée.")
    pay = Session.scalar(lock_row(select(Payment).where(Payment.reference == reference)))
    if not pay or pay.method != provider:
        raise NotFound("Paiement inconnu.")
    if pay.status == "confirmed":
        return pay
    if pay.status != "pending":
        raise Conflict("Paiement clos.")
    if status != "succeeded":
        pay.status, pay.note = "failed", f"Opérateur : {status}"[:255]
        return pay
    if amount != pay.amount:
        pay.note = f"Montant reçu {amount} ≠ attendu {pay.amount} : vérification manuelle."
        return pay
    return _confirm(pay, "webhook", None, tx)


def pending():
    return Session.scalars(select(Payment).where(Payment.status == "pending").order_by(Payment.created_at)).all()


def of_user(user, limit=100):
    return Session.scalars(select(Payment).where(Payment.payer_user_id == user.id)
                           .order_by(Payment.created_at.desc()).limit(limit)).all()


def all_payments(limit=300):
    return Session.scalars(select(Payment).order_by(Payment.created_at.desc()).limit(limit)).all()


def cleanup_stale(hours=48):
    """Paiements mobiles jamais confirmés : annulés (les frais redeviennent payables)."""
    from datetime import timedelta
    n = 0
    for pay in Session.scalars(select(Payment).where(Payment.status == "pending", Payment.method.in_(MOBILE),
                                                     Payment.created_at < utcnow() - timedelta(hours=hours))):
        pay.status, pay.note = "cancelled", "Non confirmé par l'opérateur"
        n += 1
    return n
