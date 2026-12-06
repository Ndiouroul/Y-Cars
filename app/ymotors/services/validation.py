"""Validation intelligente (§19, §31) : versions, file asynchrone, corrélation stricte, décision Y-Motors.

Cycle (§19.8) : DRAFT → SUBMITTED → PENDING_GPU_VALIDATION → ANALYSIS_COMPLETED → BUSINESS_DECISION
(APPROVED | REJECTED | revue humaine) ; GPU_UNAVAILABLE en cas d'indisponibilité (réessais avec backoff,
puis file d'erreurs « dead_letter » reprise par l'administration). Une erreur technique n'est jamais un rejet
métier (§33).

Garanties :
- toute modification crée une version (EntityVersion) ; une modification sensible déclenche une nouvelle
  demande ; les demandes des versions antérieures deviennent « stale » ;
- un résultat n'est appliqué qu'à la demande, à l'entité et à la version exactes (§19.7, §31.4) ;
- request_id unique transmis à Y-GPU : un rejeu ne produit pas deux décisions (§31.6) ;
- Y-GPU analyse, Y-Motors décide selon ses paramètres versionnés (§19.1).

Chaque type d'élément est décrit par un module exposant ``load``, ``validation_payload``, ``on_decision``
et ``local_checks``.
"""
import importlib
import re
import uuid
from datetime import timedelta

from sqlalchemy import select

from ..db import Session, lock_row
from ..models import EntityVersion, ValidationRequest, ValidationResult
from ..utils import Conflict, DomainError, NotFound, utcnow
from . import access, settings as app_settings, ygpu
from .common import audit, emit, notify

HANDLERS = {"vehicle": "vehicles", "part": "parts", "shop": "shops", "profile": "profiles"}
ENTITY_LABELS = {"vehicle": "Véhicule", "part": "Pièce détachée", "shop": "Boutique", "profile": "Profil"}
STATUS_LABELS = {"submitted": "Soumise", "pending_gpu": "Analyse Y-GPU en cours",
                 "analysis_completed": "Analyse terminée", "gpu_unavailable": "Y-GPU indisponible (réessai)",
                 "dead_letter": "Erreur technique (à reprendre)", "stale": "Version dépassée",
                 "decided": "Décision prise"}
SEVERITY = {"INFO": 0, "LOW": 1, "MEDIUM": 2, "HIGH": 3, "CRITICAL": 4}
CONTEXT_CATEGORY = {"vehicle": "VEHICLE_LISTING", "part": "SPARE_PART_LISTING", "shop": "SHOP",
                    "profile": "PROFESSIONAL_PROFILE"}


def handler(entity_type):
    if entity_type not in HANDLERS:
        raise DomainError("Type d'élément inconnu.")
    return importlib.import_module(f"ymotors.services.{HANDLERS[entity_type]}")


# ------------------------------------------------------------------ versions (§5.5, §9.5)
def record_version(entity_type, entity, actor, snapshot, changed=None, operation="UPDATE"):
    """Enregistre une nouvelle version. Renvoie True si la modification est sensible (nouvelle validation)."""
    cfg = app_settings.current()["listings"]
    sensitive_fields = set(cfg.get(f"sensitive_{entity_type}_fields") or []) if entity_type in ("vehicle", "part") \
        else None
    sensitive = True if changed is None or sensitive_fields is None else bool(set(changed) & sensitive_fields)
    if operation != "CREATE":
        entity.version = (entity.version or 0) + 1
    Session.add(EntityVersion(entity_type=entity_type, entity_id=entity.id, version_number=entity.version,
                              snapshot=snapshot, sensitive_change=sensitive, created_by_id=getattr(actor, "id", None)))
    return sensitive


def versions(entity_type, entity_id):
    return Session.scalars(select(EntityVersion).where(EntityVersion.entity_type == entity_type,
                                                       EntityVersion.entity_id == entity_id)
                           .order_by(EntityVersion.version_number.desc())).all()


# ------------------------------------------------------------------ soumission (§19.3)
def submit(entity_type, entity, owner_id, operation="UPDATE"):
    """Nouvelle demande pour la version courante ; les demandes ouvertes des versions antérieures expirent."""
    for old in Session.scalars(select(ValidationRequest).where(
            ValidationRequest.entity_type == entity_type, ValidationRequest.entity_id == entity.id,
            ValidationRequest.status.notin_(("decided", "stale")))):
        if old.entity_version != entity.version:
            old.status = "stale"
    existing = Session.scalar(select(ValidationRequest).where(
        ValidationRequest.entity_type == entity_type, ValidationRequest.entity_id == entity.id,
        ValidationRequest.entity_version == entity.version, ValidationRequest.status != "stale"))
    if existing:
        return existing
    req = ValidationRequest(request_id=str(uuid.uuid4()), entity_type=entity_type, entity_id=entity.id,
                            entity_version=entity.version, owner_id=owner_id, operation=operation,
                            next_attempt_at=utcnow(), settings_version=app_settings.version_number())
    Session.add(req)
    entity.validation_status = "pending"
    Session.flush()
    emit("validation.submitted", req.id, entity_type=entity_type, entity_id=entity.id, version=entity.version)
    return req


def latest(entity_type, entity_id):
    return Session.scalar(select(ValidationRequest).where(ValidationRequest.entity_type == entity_type,
                                                          ValidationRequest.entity_id == entity_id)
                          .order_by(ValidationRequest.submitted_at.desc()).limit(1))


def results_of(req):
    return Session.scalars(select(ValidationResult).where(ValidationResult.validation_request_id == req.id)
                           .order_by(ValidationResult.created_at)).all()


# ------------------------------------------------------------------ paquet (§19.4)
def build_payload(req, entity):
    from . import media
    mod = handler(req.entity_type)
    data = mod.validation_payload(entity)
    ttl = app_settings.current()["validation"]["media_url_ttl_seconds"]
    images = [{**m, "url": media.signed_url(m["reference"], ttl)} for m in media.meta(data.pop("images", []))]
    return {
        "request_id": req.request_id,
        "entity": {"type": req.entity_type, "id": entity.id, "version": req.entity_version,
                   "owner_id": req.owner_id, "owner_type": data.pop("owner_type", ""),
                   "data": data.pop("data", {}), "description": data.pop("description", ""),
                   "texts": data.pop("texts", []), "images": images},
        "context": {"operation": req.operation, "category": CONTEXT_CATEGORY[req.entity_type],
                    "publication": data.pop("publication", {})},
    }


# ------------------------------------------------------------------ traitement asynchrone (§31.5)
def _backoff(req, error):
    cfg = app_settings.current()["validation"]
    req.attempts += 1
    req.last_error = str(error)[:255]
    if req.attempts >= int(cfg["max_attempts"]):
        req.status, req.next_attempt_at = "dead_letter", None
        emit("validation.dead_letter", req.id, entity_type=req.entity_type, entity_id=req.entity_id)
    else:
        req.status = "gpu_unavailable"
        req.next_attempt_at = utcnow() + timedelta(seconds=int(cfg["retry_base_seconds"]) * 2 ** (req.attempts - 1))


def _current_entity(req):
    entity = handler(req.entity_type).load(req.entity_id)
    if entity is None or entity.version != req.entity_version:
        req.status = "stale"
        return None
    return entity


def process_one(req):
    entity = _current_entity(req)
    if entity is None:
        return "stale"
    if not ygpu.enabled():
        return apply_result(req, local_analysis(req.entity_type, entity), engine="local")
    payload = build_payload(req, entity)
    try:
        if req.status == "pending_gpu":
            data = ygpu.validation_status(req.request_id)
        else:
            data = ygpu.validate_entity(payload)
    except ygpu.YGPUUnavailable as exc:
        _backoff(req, f"VALIDATION_SERVICE_UNAVAILABLE : {exc}")
        return "unavailable"
    except ygpu.YGPURefused as exc:
        req.attempts += 1
        req.status, req.next_attempt_at, req.last_error = "dead_letter", None, f"Requête refusée par Y-GPU : {exc}"
        return "refused"
    status = str(data.get("analysis_status") or data.get("status") or "").upper()
    if status == "COMPLETED":
        return apply_result(req, data, engine="ygpu")
    if status in ("FAILED", "ERROR"):
        _backoff(req, f"Analyse en échec côté Y-GPU : {data.get('error') or status}")
        return "failed"
    req.status = "pending_gpu"  # accepté, résultat à venir (rappel signé ou interrogation)
    req.attempts += 1
    req.next_attempt_at = utcnow() + timedelta(seconds=int(app_settings.current()["validation"]["retry_base_seconds"]))
    return "pending"


def process_queue(limit=25):
    now = utcnow()
    q = (select(ValidationRequest).where(ValidationRequest.status.in_(("submitted", "gpu_unavailable", "pending_gpu")),
                                         ValidationRequest.next_attempt_at <= now)
         .order_by(ValidationRequest.next_attempt_at).limit(limit))
    done = 0
    for req in Session.scalars(lock_row(q, skip_locked=True)).all():
        process_one(req)
        done += 1
    return done


# ------------------------------------------------------------------ résultat et décision (§19.6, §19.7)
def _normalize(data):
    coherence = str(data.get("coherence") or "UNKNOWN").upper()
    if coherence not in ("COHERENT", "PARTIAL", "INCOHERENT", "UNKNOWN"):
        coherence = "UNKNOWN"
    findings = []
    for f in (data.get("findings") or [])[:50]:
        if isinstance(f, dict):
            sev = str(f.get("severity") or "MEDIUM").upper()
            findings.append({"category": str(f.get("category") or "OTHER")[:60],
                             "severity": sev if sev in SEVERITY else "MEDIUM",
                             "description": str(f.get("description") or "")[:300]})
    try:
        confidence = max(0.0, min(1.0, float(data.get("confidence") or 0)))
    except (TypeError, ValueError):
        confidence = 0.0
    return coherence, findings, confidence


def decide(coherence, findings, confidence, engine):
    """Règle métier de Y-Motors (paramétrable) : approuvé, refusé ou revue humaine."""
    cfg = app_settings.current()["validation"]
    worst = max([SEVERITY[f["severity"]] for f in findings] or [0])
    blocking = SEVERITY.get(cfg.get("blocking_severity", "HIGH"), 3)
    if coherence == "INCOHERENT" and confidence >= float(cfg["auto_reject_min_confidence"]):
        return "rejected", "Incohérences majeures détectées"
    if engine == "local" and worst >= SEVERITY["CRITICAL"]:
        return "rejected", "Contradiction factuelle détectée"
    if coherence == "COHERENT" and worst < blocking and confidence >= float(cfg["auto_approve_min_confidence"]):
        if engine == "local" and not cfg.get("local_engine_can_auto_approve"):
            return "review", "Analyse de repli sans examen des images : revue humaine"
        return "approved", "Cohérent"
    return "review", "Incohérences à examiner" if findings else "Confiance insuffisante"


def apply_result(req, data, engine="ygpu", actor=None):
    """Corrélation stricte : demande, entité et version (sinon le résultat est conservé mais n'agit pas)."""
    if data.get("request_id") not in (None, req.request_id):
        raise Conflict("Résultat d'une autre demande.")
    if data.get("entity_id") not in (None, req.entity_id):
        raise Conflict("Résultat d'un autre élément.")
    if data.get("entity_version") is not None and int(data["entity_version"]) != req.entity_version:
        raise Conflict("Résultat d'une autre version.")
    if req.status in ("decided",):
        return "duplicate"
    coherence, findings, confidence = _normalize(data)
    Session.add(ValidationResult(validation_request_id=req.id, coherence_status=coherence, findings=findings,
                                 confidence=confidence, raw_result={k: v for k, v in data.items() if k != "images"},
                                 model_version=str(data.get("model_version") or engine)[:60]))
    req.engine, req.completed_at = engine, utcnow()
    entity = _current_entity(req)
    if entity is None:
        return "stale"  # §19.7 : l'ancien résultat ne valide jamais la nouvelle version
    req.status = "analysis_completed"
    decision, reason = decide(coherence, findings, confidence, engine)
    return _apply_decision(req, entity, decision, reason, actor)


def _apply_decision(req, entity, decision, reason, actor=None):
    mod = handler(req.entity_type)
    req.decision, req.decision_reason = decision, reason[:255]
    if decision == "review":
        entity.validation_status = "review"
        emit("validation.review_required", req.id, entity_type=req.entity_type, entity_id=entity.id)
        return "review"
    req.status, req.decided_at = "decided", utcnow()
    req.decided_by_id = getattr(actor, "id", None)
    entity.validation_status = decision
    if decision == "approved":
        entity.validated_version = req.entity_version
    mod.on_decision(entity, decision, req)
    label = ENTITY_LABELS[req.entity_type]
    notify(req.owner_id, "validation",
           f"{label} {'validé' if decision == 'approved' else 'refusé'} : {getattr(entity, 'name', '') or ''}".strip(),
           reason if decision == "rejected" else "", link=mod.owner_link(entity), email=True)
    emit(f"validation.{decision}", req.id, entity_type=req.entity_type, entity_id=entity.id,
         version=req.entity_version, engine=req.engine, by=req.decided_by_id or "")
    return decision


# ------------------------------------------------------------------ revue humaine et reprise (§19.8, §27.7)
def review(actor, req_id, decision, note):
    access.require(access.can_moderate(actor), "Revue réservée à la modération.")
    if decision not in ("approved", "rejected"):
        raise DomainError("Décision invalide.")
    note = (note or "").strip()
    if decision == "rejected" and len(note) < 5:
        raise DomainError("Motivez le refus.")
    req = Session.scalar(lock_row(select(ValidationRequest).where(ValidationRequest.id == (req_id or ""))))
    if not req:
        raise NotFound("Demande introuvable.")
    if req.status in ("decided", "stale"):
        raise Conflict("Cette demande est close.")
    entity = _current_entity(req)
    if entity is None:
        raise Conflict("L'élément a été modifié depuis : la demande ne porte plus sur la version actuelle.")
    audit(actor, f"validation.review_{decision}", "validation_request", req.id, reason=note)
    return _apply_decision(req, entity, decision, note or "Validation humaine", actor)


def retry(actor, req_id):
    access.require(access.can_moderate(actor), "Action réservée à la modération.")
    req = Session.get(ValidationRequest, req_id or "")
    if not req or req.status not in ("dead_letter", "gpu_unavailable"):
        raise Conflict("Seule une demande en erreur se relance.")
    req.status, req.attempts, req.next_attempt_at, req.last_error = "submitted", 0, utcnow(), ""
    audit(actor, "validation.retried", "validation_request", req.id)
    return req


def callback(data):
    """Rappel signé de Y-GPU (résultat asynchrone). La signature est vérifiée par l'API."""
    req = Session.scalar(lock_row(select(ValidationRequest).where(
        ValidationRequest.request_id == str(data.get("request_id") or ""))))
    if not req:
        raise NotFound("Demande inconnue.")
    if str(data.get("analysis_status") or "").upper() != "COMPLETED":
        _backoff(req, f"Analyse en échec côté Y-GPU : {data.get('analysis_status')}")
        return "failed"
    return apply_result(req, data, engine="ygpu")


def queue(statuses=("analysis_completed", "dead_letter", "gpu_unavailable", "submitted", "pending_gpu"), limit=200):
    return Session.scalars(select(ValidationRequest).where(ValidationRequest.status.in_(statuses))
                           .order_by(ValidationRequest.submitted_at).limit(limit)).all()


def overdue_reviews():
    hours = int(app_settings.current()["validation"]["review_sla_hours"])
    return Session.scalars(select(ValidationRequest).where(
        ValidationRequest.status == "analysis_completed", ValidationRequest.decision == "review",
        ValidationRequest.completed_at < utcnow() - timedelta(hours=hours))).all()


# ------------------------------------------------------------------ moteur de repli local
BANNED = re.compile(r"\b(arnaque|escroquerie|drogue|cannabis|arme|porno|sexe|viagra|bitcoin\s+doubl)", re.I)
CONTACT_IN_TEXT = re.compile(r"(\+?\d[\d .-]{7,}\d|https?://|www\.|@[a-z0-9-]+\.)", re.I)


def local_analysis(entity_type, entity):
    """Contrôles déterministes de cohérence (textes, dates, valeurs). N'examine pas les images : signale
    seulement leur absence. Résultat au même format que Y-GPU, confiance volontairement prudente."""
    findings = list(handler(entity_type).local_checks(entity))
    texts = " ".join(str(t) for t in handler(entity_type).validation_payload(entity).get("texts", []))
    if BANNED.search(texts):
        findings.append({"category": "INAPPROPRIATE_CONTENT", "severity": "HIGH",
                         "description": "Termes inappropriés ou frauduleux détectés."})
    if CONTACT_IN_TEXT.search(texts):
        findings.append({"category": "CONTACT_IN_TEXT", "severity": "LOW",
                         "description": "Coordonnées ou liens dans le texte : utilisez la messagerie Y-Motors."})
    findings.append({"category": "IMAGES_NOT_ANALYZED", "severity": "INFO",
                     "description": "Analyse de repli : la cohérence des images n'a pas été examinée."})
    worst = max(SEVERITY[f["severity"]] for f in findings)
    coherence = "INCOHERENT" if worst >= SEVERITY["HIGH"] else ("PARTIAL" if worst >= SEVERITY["MEDIUM"] else "COHERENT")
    return {"analysis_status": "COMPLETED", "coherence": coherence, "findings": findings, "confidence": 0.6,
            "model_version": "local-rules-1"}
