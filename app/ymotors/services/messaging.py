"""Messagerie interne (§16) : appartient intégralement à Y-Motors, distincte de l'assistant IA.

Une conversation est toujours rattachée à un contexte (annonce, pièce, boutique, profil, demande, réservation,
devis) et réservée à ses participants. Limitation de débit par personne, statut de lecture, archivage,
blocage et signalement d'un message.
"""
from datetime import timedelta

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError

from ..db import Session
from ..models import (Booking, Conversation, ConversationParticipant, Message, Part, Quotation, ServiceRequest, Shop,
                      User, Vehicle)
from ..utils import DomainError, Forbidden, NotFound, utcnow
from . import access, settings as app_settings
from .common import notify

CONTEXTS = {"vehicle": "Véhicule", "part": "Pièce détachée", "shop": "Boutique", "profile": "Profil",
            "request": "Demande", "booking": "Réservation", "quotation": "Devis"}


def _counterpart(user, context_type, context_id):
    """Renvoie (destinataire, sujet) en vérifiant que le contexte existe et est accessible."""
    if context_type == "vehicle":
        v = Session.get(Vehicle, context_id or "")
        if not v or v.status not in ("published", "reserved", "rented"):
            raise NotFound("Annonce introuvable.")
        v.contacts = (v.contacts or 0) + 1
        return v.owner_user_id, f"Annonce : {v.name}"
    if context_type == "part":
        p = Session.get(Part, context_id or "")
        if not p or p.status not in ("published", "out_of_stock"):
            raise NotFound("Pièce introuvable.")
        p.contacts = (p.contacts or 0) + 1
        return p.owner_user_id, f"Pièce : {p.name}"
    if context_type == "shop":
        s = Session.get(Shop, context_id or "")
        if not s or s.status != "active":
            raise NotFound("Boutique introuvable.")
        return s.owner_user_id, f"Boutique : {s.name}"
    if context_type == "profile":
        u = Session.get(User, context_id or "")
        if not u or not u.is_pro or u.state != "active":
            raise NotFound("Profil introuvable.")
        return u.id, f"Profil : {u.display_name}"
    if context_type == "booking":
        b = Session.get(Booking, context_id or "")
        if not b or user.id not in (b.customer_id, b.provider_id):
            raise NotFound("Réservation introuvable.")
        return (b.provider_id if user.id == b.customer_id else b.customer_id), f"Réservation {b.number}"
    if context_type == "quotation":
        q = Session.get(Quotation, context_id or "")
        if not q or user.id not in (q.customer_id, q.provider_id) or q.status == "draft":
            raise NotFound("Devis introuvable.")
        return (q.provider_id if user.id == q.customer_id else q.customer_id), f"Devis {q.number}"
    raise DomainError("Contexte de conversation invalide.")


def start(user, context_type, context_id, content, recipient_id=None):
    """Démarre (ou reprend) la conversation entre deux personnes sur un contexte, puis envoie le message."""
    access.require_perm(user, "messages.use")
    if context_type == "request":
        r = Session.get(ServiceRequest, context_id or "")
        if not r:
            raise NotFound("Demande introuvable.")
        if user.id == r.customer_id:
            other = recipient_id
            from ..models import ServiceResponse
            if not Session.scalar(select(ServiceResponse.id).where(ServiceResponse.request_id == r.id,
                                                                   ServiceResponse.provider_id == (other or ""))):
                raise NotFound("Ce professionnel n'a pas répondu à votre demande.")
        else:
            from . import requests as reqs
            reqs.check_audience(user, r)
            other = r.customer_id
        subject = f"Demande {r.number}"
    else:
        other, subject = _counterpart(user, context_type, context_id)
    if other == user.id:
        raise DomainError("Vous ne pouvez pas vous écrire à vous-même.")
    conv = find(user.id, other, context_type, context_id)
    if conv is None:
        conv = Conversation(context_type=context_type, context_id=context_id, subject=subject[:200],
                            created_by_id=user.id)
        Session.add(conv)
        Session.flush()
        for uid in (user.id, other):
            Session.add(ConversationParticipant(conversation_id=conv.id, user_id=uid))
        Session.flush()
        Session.refresh(conv)
    send(user, conv.id, content)
    return conv


def find(a, b, context_type, context_id):
    pa = select(ConversationParticipant.conversation_id).where(ConversationParticipant.user_id == a)
    pb = select(ConversationParticipant.conversation_id).where(ConversationParticipant.user_id == b)
    return Session.scalar(select(Conversation).where(Conversation.context_type == context_type,
                                                     Conversation.context_id == context_id,
                                                     Conversation.id.in_(pa), Conversation.id.in_(pb)).limit(1))


def check_participant(user, conversation_id):
    part = Session.scalar(select(ConversationParticipant).where(
        ConversationParticipant.conversation_id == (conversation_id or ""),
        ConversationParticipant.user_id == getattr(user, "id", "")))
    if not part:
        raise NotFound("Conversation introuvable.")
    return part


def send(user, conversation_id, content, system=False):
    cfg = app_settings.current()["messaging"]
    me = check_participant(user, conversation_id)
    content = (content or "").strip()
    if not content:
        raise DomainError("Message vide.")
    if len(content) > int(cfg["max_length"]):
        raise DomainError(f"{cfg['max_length']} caractères au plus.")
    others = Session.scalars(select(ConversationParticipant).where(
        ConversationParticipant.conversation_id == conversation_id, ConversationParticipant.user_id != user.id)).all()
    if any(o.blocked for o in others) or me.blocked:
        raise Forbidden("Cette conversation est bloquée.")
    recent = Session.scalar(select(func.count()).select_from(Message).where(
        Message.sender_id == user.id, Message.sent_at >= utcnow() - timedelta(minutes=1))) or 0
    if recent >= int(cfg["rate_per_minute"]):
        raise DomainError("Trop de messages en peu de temps : patientez une minute.")
    m = Message(conversation_id=conversation_id, sender_id=user.id, content=content,
                message_type="system" if system else "text")
    Session.add(m)
    conv = Session.get(Conversation, conversation_id)
    conv.last_message_at = utcnow()
    me.last_read_at, me.archived = utcnow(), False
    for o in others:
        o.archived = False
        notify(o.user_id, "message", f"Nouveau message — {conv.subject}", content[:140], link=f"/messages/{conv.id}",
               dedup_key=f"msg:{conv.id}:{o.user_id}:{utcnow():%Y%m%d%H}")
    Session.flush()
    return m


def inbox(user, archived=False):
    rows = Session.execute(select(Conversation, ConversationParticipant).join(
        ConversationParticipant, ConversationParticipant.conversation_id == Conversation.id).where(
        ConversationParticipant.user_id == user.id, ConversationParticipant.archived.is_(archived))
        .order_by(Conversation.last_message_at.desc()).limit(200)).all()
    out = []
    for conv, part in rows:
        unread = Session.scalar(select(func.count()).select_from(Message).where(
            Message.conversation_id == conv.id, Message.sender_id != user.id,
            Message.sent_at > (part.last_read_at or conv.created_at.replace(year=2000)))) or 0
        other_id = next((p.user_id for p in conv.participants if p.user_id != user.id), None)
        last = Session.scalar(select(Message).where(Message.conversation_id == conv.id)
                              .order_by(Message.sent_at.desc()).limit(1))
        out.append({"conv": conv, "unread": unread, "other": Session.get(User, other_id) if other_id else None,
                    "last": last})
    return out


def unread_total(user):
    """Une seule requête : messages reçus après la dernière lecture de chaque conversation non archivée."""
    return Session.scalar(select(func.count()).select_from(Message).join(
        ConversationParticipant, ConversationParticipant.conversation_id == Message.conversation_id).where(
        ConversationParticipant.user_id == user.id, ConversationParticipant.archived.is_(False),
        Message.sender_id != user.id, Message.deleted_at.is_(None),
        Message.sent_at > func.coalesce(ConversationParticipant.last_read_at, ConversationParticipant.joined_at))) or 0


def thread(user, conversation_id):
    part = check_participant(user, conversation_id)
    conv = Session.get(Conversation, conversation_id)
    msgs = Session.scalars(select(Message).where(Message.conversation_id == conv.id)
                           .order_by(Message.sent_at).limit(500)).all()
    others = [p for p in conv.participants if p.user_id != user.id]
    read_by_other = max((p.last_read_at for p in others if p.last_read_at), default=None)
    part.last_read_at = utcnow()
    return conv, msgs, read_by_other, part, [Session.get(User, p.user_id) for p in others]


def set_archived(user, conversation_id, archived):
    check_participant(user, conversation_id).archived = bool(archived)


def set_blocked(user, conversation_id, blocked):
    check_participant(user, conversation_id).blocked = bool(blocked)


def delete_message(user, message_id):
    m = Session.get(Message, message_id or "")
    if not m or m.sender_id != user.id:
        raise NotFound("Message introuvable.")
    m.deleted_at, m.content = utcnow(), ""


__all__ = ["CONTEXTS", "IntegrityError"]
