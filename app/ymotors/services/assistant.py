"""Assistant conversationnel (§20).

Y-GPU héberge le modèle ; Y-Motors fournit l'interface, exécute les recherches et fournit les résultats réels.
Frontière (§20.4, §20.6) : l'assistant ne reçoit que des données publiques déjà publiées, ne peut déclencher aucune
action (forfait, publication, réservation, paiement) ; il peut seulement proposer des critères de recherche,
que Y-Motors exécute lui-même. Si Y-GPU est indisponible, un moteur local interprète la demande avec le même
analyseur que la recherche et répond à partir des résultats réels — jamais de données inventées.
Visiteurs : conversation liée à une session temporaire (référence aléatoire), purgée après ``retention_days``.
"""
from datetime import timedelta

from sqlalchemy import select

from ..db import Session
from ..models import AIConversation, AIMessage
from ..utils import DomainError, NotFound, utcnow
from . import search, settings as app_settings, ygpu

SUGGESTIONS = ["Je cherche une Toyota automatique à moins de 8 millions à Dakar",
               "Louer un pick-up pour 3 jours à Thiès", "Plaquettes de frein pour Hyundai Accent 2015",
               "Un chauffeur poids lourd disponible à Kaolack", "Un mécanicien spécialisé en climatisation"]
ALLOWED_DOMAINS = set(search.DOMAINS)
CRITERIA_KEYS = {"brand", "model", "category", "fuel", "gearbox", "city", "region", "condition", "part_category",
                 "reference", "compat_brand", "compat_model", "specialization", "license", "vehicle_type", "q",
                 "price_min", "price_max", "year_min", "year_max", "mileage_max", "compat_year", "min_rating"}


def _cfg():
    return app_settings.current()["assistant"]


def conversations(user=None, session_ref=None):
    q = select(AIConversation)
    if user:
        q = q.where(AIConversation.user_id == user.id)
    elif session_ref:
        q = q.where(AIConversation.session_reference == session_ref, AIConversation.user_id.is_(None))
    else:
        return []
    return Session.scalars(q.order_by(AIConversation.updated_at.desc()).limit(30)).all()


def get(conv_id, user=None, session_ref=None):
    c = Session.get(AIConversation, conv_id or "")
    if not c or (user and c.user_id != user.id) or \
            (not user and (c.user_id is not None or not session_ref or c.session_reference != session_ref)):
        raise NotFound("Conversation introuvable.")
    return c


def start(user=None, session_ref=None):
    c = AIConversation(user_id=getattr(user, "id", None), session_reference=None if user else session_ref)
    Session.add(c)
    Session.flush()
    return c


def messages(conv):
    return Session.scalars(select(AIMessage).where(AIMessage.conversation_id == conv.id)
                           .order_by(AIMessage.created_at)).all()


def _public_item(it):
    """Uniquement des données publiques publiées (instantané validé)."""
    obj = it["obj"]
    if it["kind"] == "vehicle":
        pub = obj.public or {}
        return {"type": "vehicle", "id": obj.id, "title": " ".join(x for x in (pub.get("brand"), pub.get("model"),
                                                                                pub.get("version_name")) if x),
                "year": pub.get("manufacture_year"), "price": str(it["price"] or ""), "fuel": pub.get("fuel"),
                "gearbox": pub.get("transmission"), "mileage": pub.get("mileage"), "city": it["shop"].city,
                "shop": it["shop"].name, "status": obj.status, "url": f"/vehicules/{obj.id}"}
    if it["kind"] == "part":
        pub = obj.public or {}
        return {"type": "part", "id": obj.id, "title": pub.get("name"), "price": str(it["price"]),
                "reference": pub.get("manufacturer_reference"), "city": it["shop"].city, "shop": it["shop"].name,
                "in_stock": it["availability"] >= 1, "url": f"/pieces/{obj.id}"}
    pub = obj.public or {}
    return {"type": it["kind"], "id": it["user"].pseudo, "title": f"{pub.get('first_name', '')} "
            f"{(pub.get('last_name') or '')[:1]}.".strip(), "headline": pub.get("headline"), "city": pub.get("city"),
            "experience_years": pub.get("years_experience"), "rating": obj.rating_avg,
            "availability": obj.availability_status, "url": f"/p/{it['user'].pseudo}"}


def _run_search(domain, criteria):
    args = {k: v for k, v in (criteria or {}).items() if k in CRITERIA_KEYS and v not in (None, "")}
    res = search.search(domain if domain in ALLOWED_DOMAINS else "buy", args, log=True)
    n = int(_cfg()["max_results"])
    return {"domain": res["domain"], "total": res["total"], "criteria": {k: v for k, v in args.items()},
            "items": [_public_item(it) for it in res["items"][:n]]}


def _local_reply(text, conv):
    crit = search.parse_query(text)
    ctx = dict(conv.context or {})
    domain = crit.pop("domain", None) or ctx.get("domain")
    terms = crit.pop("terms", [])
    merged = {**{k: v for k, v in (ctx.get("criteria") or {}).items() if k != "q"}, **crit}
    if terms:
        merged["q"] = " ".join(terms)
    if not domain:
        return ("Pouvez-vous préciser ce que vous cherchez : acheter ou louer un véhicule, une pièce détachée, "
                "un chauffeur ou un mécanicien ?", {}, {"criteria": merged})
    results = _run_search(domain, merged)
    label = search.DOMAINS[domain].lower()
    if results["total"] == 0:
        relax = [k for k in ("price_max", "year_min", "mileage_max", "city", "gearbox", "fuel") if k in merged]
        hint = f" Essayez d'assouplir : {', '.join(relax)}." if relax else ""
        msg = f"Je n'ai trouvé aucun résultat pour « {label} » avec ces critères.{hint} " \
              "Vous pouvez aussi publier une demande : les professionnels de votre zone vous répondront."
    else:
        understood = ", ".join(f"{k} = {v}" for k, v in merged.items() if k != "q")
        msg = f"J'ai trouvé {results['total']} résultat(s) pour « {label} »" + \
              (f" ({understood})" if understood else "") + ". Voici les plus pertinents ; dites-moi si vous " \
              "voulez affiner (budget, année, ville, boîte, carburant…)."
    return msg, results, {"domain": domain, "criteria": merged}


def send(conv, text, user=None):
    text = (text or "").strip()
    if not text:
        raise DomainError("Message vide.")
    if len(text) > 2000:
        raise DomainError("2000 caractères au plus.")
    if conv.status != "open":
        raise DomainError("Conversation close : recommencez-en une nouvelle.")
    Session.add(AIMessage(conversation_id=conv.id, role="user", content=text))
    if conv.title == "Nouvelle conversation":
        conv.title = text[:120]
    history = messages(conv)[-int(_cfg()["history_messages"]):]
    reply, results, engine = None, {}, "local"
    if ygpu.enabled():
        try:
            data = ygpu.send_conversation_message(conv.id, {
                "message": text, "history": [{"role": m.role, "content": m.content} for m in history],
                "context": conv.context or {}, "capabilities": {"search_domains": list(ALLOWED_DOMAINS),
                                                                "criteria": sorted(CRITERIA_KEYS)},
                "user": "authenticated" if user else "visitor"})
            reply = str(data.get("reply") or "")[:6000]
            conv.model = str(data.get("model") or "")[:60]
            # Le modèle peut seulement proposer une recherche : Y-Motors l'exécute et fournit les résultats réels.
            action = data.get("search") if isinstance(data.get("search"), dict) else None
            if action:
                results = _run_search(str(action.get("domain") or ""), action.get("criteria") or {})
                conv.context = {"domain": results["domain"], "criteria": results["criteria"]}
            engine = "ygpu"
        except (ygpu.YGPUUnavailable, ygpu.YGPURefused):
            reply = None
    if reply is None:
        reply, results, ctx = _local_reply(text, conv)
        conv.context = ctx
        conv.model = "local"
    m = AIMessage(conversation_id=conv.id, role="assistant", content=reply, results=results, engine=engine)
    Session.add(m)
    conv.updated_at = utcnow()
    return m


def close(conv):
    conv.status = "closed"


def purge():
    """Durée de conservation configurable (§20.5)."""
    limit = utcnow() - timedelta(days=int(_cfg()["retention_days"]))
    old = Session.scalars(select(AIConversation).where(AIConversation.updated_at < limit)).all()
    for c in old:
        for m in messages(c):
            Session.delete(m)
        Session.delete(c)
    return len(old)
