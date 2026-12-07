"""Profils (§6.4, §7) : complément du profil, CV dynamique, expériences, formations, confidentialité.

- le compte devient « actif » quand les informations générales obligatoires sont renseignées ;
- le profil public d'un professionnel est un instantané validé (§19.2) : une modification crée une version,
  l'ancien instantané reste affiché jusqu'à la nouvelle décision ;
- les numéros (y compris ceux des employeurs) et la position exacte ne sont jamais publics par défaut (§17.4,
  §32.5) ; la position affichée suit le paramètre de visibilité ;
- export et suppression des données personnelles (§32.5) : la suppression anonymise le compte et retire ses
  publications, l'historique comptable et d'audit restant conservé.
"""
import json
import math
from datetime import date

from sqlalchemy import select

from ..db import Session
from ..models import (Booking, Experience, Favorite, Message, Part, Profile, Review, Shop, Training, User, Vehicle)
from ..utils import DomainError, NotFound, clean_phone, utcnow
from . import access, validation
from .common import apply_territory, audit, emit

AVAILABILITY = {"available": "Disponible", "busy": "Occupé", "unavailable": "Indisponible",
                "seeking": "En recherche de missions"}
VISIBILITY = {"city": "Ville uniquement", "district": "Quartier", "exact": "Position exacte"}
REQUIRED = {"first_name": "Prénom", "last_name": "Nom", "address": "Adresse complète", "city": "Commune",
            "region": "Région", "country": "Pays", "phone": "Téléphone"}


def get(user):
    if user.profile is None:
        p = Profile(user_id=user.id)
        Session.add(p)
        Session.flush()
        Session.refresh(user)
    return user.profile


def missing(user):
    p = get(user)
    values = {"first_name": user.first_name, "last_name": user.last_name, "phone": user.phone,
              "address": p.address, "city": p.city, "region": p.region, "country": p.country}
    out = [label for k, label in REQUIRED.items() if not (values.get(k) or "").strip()]
    if user.is_pro and not p.photo_key:
        out.append("Photo de profil")
    return out


def is_complete(user):
    return not missing(user)


def completion(user):
    """Indicateur de complétion (§6.4) : informations générales + éléments propres au rôle."""
    p = get(user)
    checks = [bool(user.first_name), bool(user.last_name), bool(user.phone), bool(p.address), bool(p.city),
              bool(p.region), bool(p.country), bool(p.photo_key)]
    if user.role in ("driver", "mechanic", "dealer"):
        checks += [bool(p.summary), bool(p.years_experience),
                   bool(Session.scalar(select(Experience.id).where(Experience.user_id == user.id).limit(1))),
                   bool(Session.scalar(select(Training.id).where(Training.user_id == user.id).limit(1)))]
    if user.role == "driver":
        checks.append(bool(p.license_categories))
    if user.role == "mechanic":
        checks += [bool(p.specializations), bool(p.skills)]
    if user.role == "dealer":
        checks.append(bool(p.knowledge))
    return int(round(100 * sum(checks) / len(checks)))


def _list(value, limit=20):
    if isinstance(value, (list, tuple)):
        items = value
    else:
        items = (value or "").replace(";", ",").split(",")
    return [x.strip()[:60] for x in items if x and x.strip()][:limit]


def _float(value, lo, hi, field):
    if value in (None, ""):
        return None
    try:
        f = float(str(value).replace(",", "."))
    except ValueError:
        raise DomainError(f"{field} invalide.")
    if not lo <= f <= hi or math.isnan(f):
        raise DomainError(f"{field} hors limites.")
    return f


def update(user, form, files=None):
    """Complément / modification du profil ; renvoie le profil. Passe le compte à « actif » si complet."""
    access.require_perm(user, "profile.edit")
    p = get(user)
    before = snapshot(user)
    user.first_name = (form.get("first_name") or "").strip()[:80]
    user.last_name = (form.get("last_name") or "").strip()[:80]
    if form.get("phone") is not None:
        phone = clean_phone(form.get("phone"), required=False) if form.get("phone") else ""
        if phone != user.phone:
            user.phone, user.phone_verified_at = phone, None
    if form.get("commune_code") is not None:  # localisation par le référentiel national
        apply_territory(p, form)
    for f in ("address", "district", "country", "business_name", "headline"):
        if form.get(f) is not None:
            setattr(p, f, (form.get(f) or "").strip()[:255 if f == "address" else 160])
    for f in ("summary", "knowledge", "extra_info"):
        if form.get(f) is not None:
            setattr(p, f, (form.get(f) or "").strip()[:4000])
    p.lat = _float(form.get("lat"), -90, 90, "Latitude")
    p.lng = _float(form.get("lng"), -180, 180, "Longitude")
    if form.get("location_visibility") in VISIBILITY:
        p.location_visibility = form["location_visibility"]
    p.show_phone = form.get("show_phone") == "1"
    if form.get("years_experience") not in (None, ""):
        try:
            p.years_experience = max(0, min(70, int(form.get("years_experience"))))
        except ValueError:
            raise DomainError("Durée d'expérience invalide.")
    getlist = getattr(form, "getlist", None)
    for f in ("skills", "specializations", "license_categories", "vehicle_types", "languages"):
        raw = getlist(f) if getlist and len(getlist(f)) > 1 else form.get(f)
        if raw is not None:
            setattr(p, f, _list(raw))
    if form.get("service_radius_km") not in (None, ""):
        try:
            p.service_radius_km = max(0, min(500, int(form.get("service_radius_km"))))
        except ValueError:
            raise DomainError("Rayon d'intervention invalide.")
    if files and files.get("photo") and files["photo"].filename:
        from . import media
        p.photo_key = media.save(files["photo"], user, "profiles", user.id, min_size=(120, 120), max_mb=5)
    p.completion = completion(user)
    if user.state == "profile_incomplete" and is_complete(user):
        user.state = "active"
        emit("account.activated", user.id, user_id=user.id, role=user.role)
    changed = [k for k, v in snapshot(user).items() if before.get(k) != v]
    if changed:
        submit_for_validation(user, changed)
    audit(user, "profile.updated", "profile", p.id, after={"fields": ",".join(changed)[:200]})
    return p


def set_availability(user, status):
    access.require_perm(user, "availability.manage")
    if status not in AVAILABILITY:
        raise DomainError("Statut invalide.")
    p = get(user)
    p.availability_status = status
    emit("profile.availability.changed", p.id, user_id=user.id, status=status)
    return p


# ------------------------------------------------------------------ expériences et formations (§7, §29.2)
def _date(value, field, required=True):
    if not value:
        if required:
            raise DomainError(f"{field} requise.")
        return None
    try:
        d = date.fromisoformat(str(value)[:10])
    except ValueError:
        raise DomainError(f"{field} invalide.")
    if d > date.today():
        raise DomainError(f"{field} dans le futur.")
    return d


def save_experience(user, form, exp_id=None):
    access.require_perm(user, "cv.manage")
    exp = access.owned(user, Session.get(Experience, exp_id), "user_id") if exp_id else Experience(user_id=user.id)
    exp.employer_name = (form.get("employer_name") or "").strip()[:120]
    exp.position = (form.get("position") or "").strip()[:120]
    if len(exp.employer_name) < 2 or len(exp.position) < 2:
        raise DomainError("Employeur et poste requis.")
    exp.employer_phone = clean_phone(form.get("employer_phone"), required=False) if form.get("employer_phone") else ""
    exp.responsible = (form.get("responsible") or "").strip()[:120]
    exp.start_date = _date(form.get("start_date"), "Date de début")
    exp.end_date = _date(form.get("end_date"), "Date de fin", required=False)
    if exp.end_date and exp.end_date < exp.start_date:
        raise DomainError("La date de fin précède la date de début.")
    exp.departure_reason = (form.get("departure_reason") or "").strip()[:255]
    exp.description = (form.get("description") or "").strip()[:3000]
    if not exp_id:
        Session.add(exp)
    Session.flush()
    _cv_changed(user)
    return exp


def delete_experience(user, exp_id):
    access.require_perm(user, "cv.manage")
    Session.delete(access.owned(user, Session.get(Experience, exp_id), "user_id"))
    Session.flush()
    _cv_changed(user)


def save_training(user, form, trn_id=None):
    access.require_perm(user, "cv.manage")
    t = access.owned(user, Session.get(Training, trn_id), "user_id") if trn_id else Training(user_id=user.id)
    t.title = (form.get("title") or "").strip()[:160]
    if len(t.title) < 2:
        raise DomainError("Intitulé requis.")
    t.start_date = _date(form.get("start_date"), "Date de début")
    t.end_date = _date(form.get("end_date"), "Date de fin", required=False)
    if t.end_date and t.end_date < t.start_date:
        raise DomainError("La date de fin précède la date de début.")
    t.description = (form.get("description") or "").strip()[:3000]
    t.level = (form.get("level") or "").strip()[:40]
    if not trn_id:
        Session.add(t)
    Session.flush()
    _cv_changed(user)
    return t


def delete_training(user, trn_id):
    access.require_perm(user, "cv.manage")
    Session.delete(access.owned(user, Session.get(Training, trn_id), "user_id"))
    Session.flush()
    _cv_changed(user)


def experiences(user_id):
    return Session.scalars(select(Experience).where(Experience.user_id == user_id)
                           .order_by(Experience.start_date.desc())).all()


def trainings(user_id):
    return Session.scalars(select(Training).where(Training.user_id == user_id)
                           .order_by(Training.start_date.desc())).all()


def _cv_changed(user):
    get(user).completion = completion(user)
    submit_for_validation(user, ["cv"])


# ------------------------------------------------------------------ instantané et validation (§19.2)
def snapshot(user):
    p = get(user)
    return {"first_name": user.first_name, "last_name": user.last_name, "photo_key": p.photo_key,
            "business_name": p.business_name, "headline": p.headline, "summary": p.summary,
            "years_experience": p.years_experience, "knowledge": p.knowledge, "skills": list(p.skills or []),
            "specializations": list(p.specializations or []), "license_categories": list(p.license_categories or []),
            "vehicle_types": list(p.vehicle_types or []), "languages": list(p.languages or []),
            "extra_info": p.extra_info, "city": p.city, "district": p.district, "region": p.region,
            "country": p.country,
            "experiences": [{"employer": e.employer_name, "position": e.position, "responsible": e.responsible,
                             "start": e.start_date.isoformat(), "end": e.end_date.isoformat() if e.end_date else None,
                             "departure_reason": e.departure_reason, "description": e.description}
                            for e in experiences(user.id)],
            "trainings": [{"title": t.title, "level": t.level, "start": t.start_date.isoformat(),
                           "end": t.end_date.isoformat() if t.end_date else None, "description": t.description}
                          for t in trainings(user.id)]}


def submit_for_validation(user, changed):
    """Profils professionnels publics : nouvelle version et demande de validation (si le compte est actif)."""
    if not user.is_pro:
        return
    p = get(user)
    validation.record_version("profile", p, user, snapshot(user), changed=None)
    if user.state == "active":
        validation.submit("profile", p, user.id, "UPDATE" if p.validated_version else "CREATE")


def load(entity_id):
    return Session.get(Profile, entity_id)


def owner_link(profile):
    return "/pro/profil"


def validation_payload(profile):
    user = profile.user
    snap = snapshot(user)
    texts = [snap["headline"], snap["summary"], snap["knowledge"], snap["extra_info"]] + \
        [f"{e['position']} chez {e['employer']} : {e['description']}" for e in snap["experiences"]] + \
        [f"{t['title']} ({t['level']}) : {t['description']}" for t in snap["trainings"]]
    return {"owner_type": user.role, "data": {k: v for k, v in snap.items() if k != "photo_key"},
            "description": snap["summary"], "texts": [t for t in texts if t],
            "images": [snap["photo_key"]] if snap["photo_key"] else [],
            "publication": {"public_profile": True, "role": user.role}}


def local_checks(profile):
    user, findings = profile.user, []
    exps = experiences(user.id)
    if exps:
        span = (date.today() - min(e.start_date for e in exps)).days / 365.25
        if profile.years_experience and profile.years_experience > span + 5 and profile.years_experience > 3:
            findings.append({"category": "EXPERIENCE_DURATION_MISMATCH", "severity": "MEDIUM",
                             "description": f"{profile.years_experience} ans déclarés, expériences sur {span:.0f} ans."})
    current = [e for e in exps if e.end_date is None]
    if len(current) > 2:
        findings.append({"category": "OVERLAPPING_EXPERIENCES", "severity": "LOW",
                         "description": "Plusieurs postes actuels simultanés."})
    if not profile.photo_key:
        findings.append({"category": "MISSING_PHOTO", "severity": "MEDIUM", "description": "Pas de photo de profil."})
    if user.role == "driver" and not profile.license_categories:
        findings.append({"category": "MISSING_LICENSE", "severity": "MEDIUM",
                         "description": "Aucune catégorie de permis déclarée."})
    return findings


def on_decision(profile, decision, req):
    if decision == "approved":
        profile.public = {**snapshot(profile.user), "version": req.entity_version, "approved_at": utcnow().isoformat()}


# ------------------------------------------------------------------ profil public (§7.3 CV dynamique)
def public_location(profile):
    if profile.location_visibility == "exact":
        return {"label": ", ".join(x for x in (profile.district, profile.city) if x), "lat": profile.lat,
                "lng": profile.lng}
    if profile.location_visibility == "district":
        return {"label": ", ".join(x for x in (profile.district, profile.city) if x), "lat": None, "lng": None}
    return {"label": profile.city or profile.region, "lat": None, "lng": None}


def public_profile(username):
    user = Session.scalar(select(User).where(User.pseudo == (username or "")))
    if not user or user.state != "active" or not user.is_pro or not user.profile or not user.profile.public:
        raise NotFound("Profil introuvable.")
    return user


def is_listed(user):
    return bool(user and user.state == "active" and user.is_pro and user.profile and user.profile.public)


# ------------------------------------------------------------------ données personnelles (§32.5)
def export_data(user):
    p = get(user)
    data = {"compte": {"email": user.email, "nom_utilisateur": user.pseudo, "role": user.role, "etat": user.state,
                       "cree_le": user.created_at.isoformat()},
            "profil": {**snapshot(user), "telephone": user.phone, "adresse": p.address, "lat": p.lat, "lng": p.lng},
            "boutiques": [s.name for s in Session.scalars(select(Shop).where(Shop.owner_user_id == user.id))],
            "vehicules": [f"{v.brand} {v.model}" for v in Session.scalars(select(Vehicle).where(Vehicle.owner_user_id == user.id))],
            "pieces": [x.name for x in Session.scalars(select(Part).where(Part.owner_user_id == user.id))],
            "reservations": [b.number for b in Session.scalars(select(Booking).where(
                (Booking.customer_id == user.id) | (Booking.provider_id == user.id)))],
            "avis_rediges": [r.comment for r in Session.scalars(select(Review).where(Review.author_id == user.id))],
            "favoris": [f"{f.target_type}:{f.target_id}" for f in Session.scalars(select(Favorite).where(Favorite.user_id == user.id))],
            "messages_envoyes": Session.query(Message).filter(Message.sender_id == user.id).count()}
    audit(user, "account.data_exported", "user", user.id)
    return json.dumps(data, ensure_ascii=False, indent=2, default=str)


def delete_account(user, password):
    """Suppression demandée par la personne : anonymisation, publications retirées, sessions fermées."""
    from werkzeug.security import check_password_hash
    if not check_password_hash(user.password_hash or "", password or ""):
        raise DomainError("Mot de passe incorrect.")
    from . import identity, parts, shops, vehicles
    for v in Session.scalars(select(Vehicle).where(Vehicle.owner_user_id == user.id, Vehicle.status != "archived")):
        vehicles.set_status(v, "archived", "Compte supprimé", system=True)
    for x in Session.scalars(select(Part).where(Part.owner_user_id == user.id, Part.status != "archived")):
        parts.set_status(x, "archived", "Compte supprimé", system=True)
    for s in Session.scalars(select(Shop).where(Shop.owner_user_id == user.id, Shop.status != "closed")):
        shops.set_status(s, "closed", "Compte supprimé")
    p = get(user)
    for f in ("address", "district", "summary", "knowledge", "extra_info", "headline", "business_name"):
        setattr(p, f, "")
    p.photo_key, p.lat, p.lng, p.public, p.skills = None, None, None, {}, []
    for e in experiences(user.id):
        Session.delete(e)
    for t in trainings(user.id):
        Session.delete(t)
    anon = f"supprime-{user.id[-10:]}"
    user.email, user.pseudo, user.first_name, user.last_name, user.phone = f"{anon}@supprime.invalid", anon, "", "", ""
    user.password_hash, user.state, user.state_reason = None, "deactivated", "Suppression demandée par l'utilisateur"
    for s in identity.sessions(user):
        s.revoked_at = utcnow()
    audit(user, "account.deleted", "user", user.id)
    emit("account.deleted", user.id, user_id=user.id)
