"""Identité (§6, §32.1) : inscription, vérification d'email, connexion, sessions, réinitialisation, rôles.

Parcours d'inscription (§6.2 – §6.7) :
1. email, nom d'utilisateur, mot de passe (+ confirmation) et type de compte → compte « email_pending » ;
2. lien de vérification aléatoire, à durée limitée, à usage unique (seul son hachage est stocké),
   renouvelable — aucune réponse ne révèle si un email est déjà inscrit ;
3. clic sur le lien → email vérifié, compte « profile_incomplete », redirection vers le complément du profil ;
4. profil complété (services/profiles.py) → compte « active ».
Les comptes suspendus ou désactivés n'accèdent à aucune fonction protégée.
"""
import re
from datetime import timedelta

from flask import current_app
from sqlalchemy import func, or_, select
from werkzeug.security import check_password_hash, generate_password_hash

from ..db import Session
from ..models import ActivationToken, LoginSession, RoleAssignment, User
from ..utils import Conflict, DomainError, NotFound, clean_email, clean_phone, sha256, token, utcnow
from . import access, mailer
from .common import audit, emit

PSEUDO_RE = re.compile(r"^[a-zA-Z0-9_.-]{3,30}$")
STATES = {"email_pending": "Email à vérifier", "profile_incomplete": "Profil incomplet", "active": "Actif",
          "suspended": "Suspendu", "deactivated": "Désactivé"}
LOGIN_STATES = ("active", "profile_incomplete")


def validate_password(pwd, pwd2):
    pwd = pwd or ""
    if len(pwd) < 8 or not re.search(r"[A-Za-z]", pwd) or not re.search(r"\d", pwd):
        raise DomainError("Le mot de passe doit contenir au moins 8 caractères, dont des lettres et des chiffres.")
    if pwd != pwd2:
        raise DomainError("Les deux mots de passe ne correspondent pas.")


def user_by_login(identifier):
    ident = (identifier or "").strip().lower()
    if not ident:
        return None
    return Session.scalar(select(User).where(or_(func.lower(User.email) == ident, func.lower(User.pseudo) == ident)))


def issue_token(user, purpose, hours=None):
    raw = token(32)
    hours = hours or (current_app.config.get("ACTIVATION_TTL_HOURS", 72) if purpose == "activation" else 2)
    for old in Session.scalars(select(ActivationToken).where(ActivationToken.user_id == user.id,
                                                             ActivationToken.purpose == purpose,
                                                             ActivationToken.used_at.is_(None))):
        old.used_at = utcnow()  # un seul lien valide à la fois
    Session.add(ActivationToken(user_id=user.id, purpose=purpose, token_hash=sha256(raw),
                                expires_at=utcnow() + timedelta(hours=hours)))
    return raw


def get_token(raw, purpose):
    tok = Session.scalar(select(ActivationToken).where(ActivationToken.token_hash == sha256(raw or ""),
                                                       ActivationToken.purpose == purpose))
    if not tok or tok.used_at or tok.expires_at < utcnow():
        raise DomainError("Ce lien est invalide, déjà utilisé ou expiré. Demandez un nouveau lien.")
    return tok


def _send_link(user, raw, base_url, subject, intro):
    link = f"{base_url}/activation/{raw}"
    mailer.send_email(user.email, subject, "activation", link=link, role=intro, text=f"{subject} : {link}")


# ------------------------------------------------------------------ inscription (§6.2, §6.3)
def _send_verify(user, raw, base_url):
    link = f"{base_url}/verification/{raw}"
    mailer.send_email(user.email, "Vérifiez votre adresse email Y-Motors", "activation", link=link,
                      role=access.ACCOUNT_ROLES.get(user.role, "Compte Y-Motors"),
                      text=f"Vérifiez votre adresse email : {link}")


def register(email, username, password, password2, role, base_url):
    """Création du compte (non vérifié) et envoi du lien. Renvoie (user | None, created).

    Un email déjà inscrit ne provoque aucune erreur visible (pas d'énumération) : si le compte attend encore
    sa vérification, un nouveau lien lui est envoyé ; sinon rien ne se passe. Le nom d'utilisateur, public,
    peut en revanche être signalé comme déjà pris (§6.2 : unicité vérifiée)."""
    email = clean_email(email)
    username = (username or "").strip()
    if role not in access.ACCOUNT_ROLES:
        raise DomainError("Choisissez un type de compte.")
    if not PSEUDO_RE.match(username):
        raise DomainError("Nom d'utilisateur : 3 à 30 caractères (lettres, chiffres, . _ -).")
    validate_password(password, password2)
    existing = user_by_login(email)
    if existing:
        if existing.state == "email_pending":
            _send_verify(existing, issue_token(existing, "verify"), base_url)
        return None, False
    if Session.scalar(select(User.id).where(func.lower(User.pseudo) == username.lower())):
        raise Conflict("Ce nom d'utilisateur est déjà pris.")
    user = User(email=email, pseudo=username, password_hash=generate_password_hash(password), role=role,
                state="email_pending")
    Session.add(user)
    Session.flush()
    _send_verify(user, issue_token(user, "verify"), base_url)
    audit(user, "account.created", "user", user.id, after={"role": role})
    emit("account.created", user.id, user_id=user.id, role=role)
    return user, True


def resend_verification(identifier, base_url):
    user = user_by_login(identifier)
    if user and user.state == "email_pending":
        _send_verify(user, issue_token(user, "verify"), base_url)


def verify_email(raw):
    """Étape 3 : jeton vérifié puis invalidé ; le compte passe à « profil incomplet »."""
    tok = get_token(raw, "verify")
    user = Session.get(User, tok.user_id)
    tok.used_at = utcnow()
    if user.state == "email_pending":
        user.state = "profile_incomplete"
    user.email_verified_at = user.email_verified_at or utcnow()
    audit(user, "account.email_verified", "user", user.id)
    emit("account.email_verified", user.id, user_id=user.id)
    return user


def invite_user(email, base_url, intro, first_name="", last_name=""):
    """Compte d'exploitation invité : lien d'activation, identifiants choisis par la personne elle-même."""
    email = clean_email(email)
    user = user_by_login(email)
    if user is None:
        user = User(email=email, state="email_pending", role="customer", first_name=(first_name or "")[:80],
                    last_name=(last_name or "")[:80])
        Session.add(user)
        Session.flush()
        raw = issue_token(user, "activation")
        _send_link(user, raw, base_url, "Votre accès Y-Motors", intro)
    elif user.state in ("deactivated", "suspended"):
        raise Conflict("Ce compte n'est pas actif.")
    return user


def get_activation(raw):
    tok = get_token(raw, "activation")
    return tok, Session.get(User, tok.user_id)


def activate(raw, pseudo, password, password2, phone=None):
    """Invitation : email prouvé par le lien, identifiants choisis par la personne."""
    tok, user = get_activation(raw)
    pseudo = (pseudo or "").strip()
    if not PSEUDO_RE.match(pseudo):
        raise DomainError("Nom d'utilisateur : 3 à 30 caractères (lettres, chiffres, . _ -).")
    if Session.scalar(select(User.id).where(func.lower(User.pseudo) == pseudo.lower(), User.id != user.id)):
        raise Conflict("Ce nom d'utilisateur est déjà pris.")
    validate_password(password, password2)
    user.pseudo, user.password_hash = pseudo, generate_password_hash(password)
    user.email_verified_at = utcnow()
    if phone:
        user.phone = clean_phone(phone, required=True)
    user.state = "profile_incomplete" if not (user.first_name and user.last_name) else "active"
    tok.used_at = utcnow()
    audit(user, "account.activated", "user", user.id)
    emit("account.activated", user.id, user_id=user.id)
    return user


def user_by_pseudo(pseudo):
    ident = (pseudo or "").strip().lower()
    if not ident:
        return None
    return Session.scalar(select(User).where(func.lower(User.pseudo) == ident))


def authenticate(identifier, password):
    """Connexion par nom d'utilisateur (pseudo) uniquement ; l'email ne sert qu'aux liens de validation."""
    user = user_by_pseudo(identifier)
    if not user or not user.password_hash or not check_password_hash(user.password_hash, password or ""):
        raise DomainError("Identifiant ou mot de passe incorrect.")
    if user.state == "email_pending":
        raise DomainError("Vérifiez d'abord votre adresse email (un nouveau lien peut vous être envoyé).")
    if user.state not in LOGIN_STATES:
        raise DomainError("Ce compte n'est pas actif. Contactez le support Y-Motors.")
    user.last_seen_at = utcnow()
    return user


def open_session(user, ip, agent):
    """Nouvelle session ; un appareil jamais vu déclenche une alerte de connexion (§21.2)."""
    agent, ip = (agent or "")[:200], (ip or "")[:64]
    known = Session.scalar(select(LoginSession.id).where(LoginSession.user_id == user.id,
                                                         LoginSession.user_agent == agent).limit(1))
    s = LoginSession(user_id=user.id, ip=ip, user_agent=agent)
    Session.add(s)
    Session.flush()
    audit(user, "account.login", "login_session", s.id)
    if not known and Session.scalar(select(func.count()).select_from(LoginSession)
                                    .where(LoginSession.user_id == user.id)) > 1:
        from .common import notify
        notify(user.id, "security", "Nouvelle connexion à votre compte",
               "Une connexion depuis un nouvel appareil a eu lieu. Si ce n'était pas vous, révoquez-la et "
               "changez votre mot de passe.", link="/compte/securite", email=True)
    return s


def session_valid(session_id, user_id):
    """Expiration absolue et d'inactivité (§6.6) ; révocation par l'utilisateur ou l'administration."""
    s = Session.get(LoginSession, session_id or "")
    if not s or s.user_id != user_id or s.revoked_at:
        return False
    cfg = current_app.config
    now = utcnow()
    if (now - s.created_at).total_seconds() > cfg.get("SESSION_MAX_DAYS", 30) * 86400 or \
            (now - (s.last_seen_at or s.created_at)).total_seconds() > cfg.get("SESSION_IDLE_DAYS", 7) * 86400:
        s.revoked_at = now
        return False
    if (utcnow() - (s.last_seen_at or s.created_at)).total_seconds() > 60:
        s.last_seen_at = utcnow()
    return True


def revoke_session(user, session_id):
    s = Session.get(LoginSession, session_id or "")
    if not s or s.user_id != user.id:
        raise NotFound("Appareil introuvable.")
    s.revoked_at = s.revoked_at or utcnow()
    audit(user, "account.session_revoked", "login_session", s.id)


def sessions(user):
    return Session.scalars(select(LoginSession).where(LoginSession.user_id == user.id,
                                                      LoginSession.revoked_at.is_(None))
                           .order_by(LoginSession.last_seen_at.desc())).all()


def request_password_reset(identifier, base_url):
    """Réponse identique que le compte existe ou non (pas d'énumération)."""
    user = user_by_login(identifier)
    if user and user.state in LOGIN_STATES and user.password_hash:
        raw = issue_token(user, "reset")
        link = f"{base_url}/mot-de-passe/reinitialiser/{raw}"
        mailer.send_email(user.email, "Réinitialisation de votre mot de passe Y-Motors", "reset", link=link,
                          text=f"Réinitialisez votre mot de passe : {link}")


def reset_password(raw, password, password2):
    tok = get_token(raw, "reset")
    validate_password(password, password2)
    user = Session.get(User, tok.user_id)
    user.password_hash = generate_password_hash(password)
    tok.used_at = utcnow()
    for s in sessions(user):  # toutes les sessions sont fermées
        s.revoked_at = utcnow()
    audit(user, "account.password_reset", "user", user.id)
    return user


def change_password(user, current, password, password2):
    if not check_password_hash(user.password_hash or "", current or ""):
        raise DomainError("Mot de passe actuel incorrect.")
    validate_password(password, password2)
    user.password_hash = generate_password_hash(password)
    audit(user, "account.password_changed", "user", user.id)


# ------------------------------------------------------------------ comptes d'exploitation
def ensure_owner(config):
    email = (config.get("OWNER_EMAIL") or "").strip().lower()
    if not email or not config.get("OWNER_PASSWORD"):
        return None
    user = user_by_login(email)
    if user is None:
        user = User(email=email, pseudo=(config.get("OWNER_PSEUDO") or None), state="active", is_owner=True,
                    role="customer",
                    password_hash=generate_password_hash(config["OWNER_PASSWORD"]),
                    first_name=(config.get("OWNER_NAME") or "")[:80], phone=config.get("OWNER_PHONE") or "",
                    email_verified_at=utcnow())
        Session.add(user)
        Session.flush()
        Session.add(RoleAssignment(user_id=user.id, role="admin"))
    else:
        user.is_owner = True
    return user


def invite_staff(actor, email, role, scope_type, scope_id, base_url, expires_at=None):
    access.require(access.has_role(actor, "admin"), "Seul un administrateur invite des équipes.")
    if role not in access.ROLES:
        raise DomainError("Rôle inconnu.")
    if scope_type not in access.ROLE_SCOPES[role]:
        raise DomainError("Périmètre incompatible avec ce rôle.")
    if scope_type == "global":
        scope_id = None
    else:
        raise DomainError("Les rôles de la plateforme sont globaux.")
    email = clean_email(email)
    user = user_by_login(email)
    created = user is None
    if created:
        user = User(email=email, state="email_pending", role="customer")
        Session.add(user)
        Session.flush()
    elif user.state in ("deactivated", "suspended"):
        raise Conflict("Ce compte n'est pas actif.")
    if any(r.role == role and r.scope_id == scope_id and r in access.active_roles(user) for r in user.roles):
        raise Conflict("Ce rôle est déjà attribué.")
    if expires_at is not None and expires_at <= utcnow():
        raise DomainError("La date d'expiration doit être dans le futur.")
    Session.add(RoleAssignment(user_id=user.id, role=role, scope_type=scope_type, scope_id=scope_id,
                               granted_by_id=actor.id, expires_at=expires_at))
    if created:
        raw = issue_token(user, "activation")
        _send_link(user, raw, base_url, "Votre accès à l'administration Y-Motors", access.ROLES[role])
    audit(actor, "staff.role_granted", "user", user.id, after={"role": role, "scope": scope_id or "global"})
    return user


TIMEZONES = ("Africa/Dakar", "Africa/Abidjan", "Africa/Bamako", "Africa/Conakry", "Africa/Nouakchott",
             "Africa/Banjul", "Africa/Lagos", "Africa/Casablanca", "Europe/Paris", "Europe/London",
             "America/New_York", "UTC")


def set_regional(user, language, timezone, languages_config):
    """Langue et fuseau préférés (readme_cons §33) ; stockage interne toujours en UTC."""
    from ..socle import regional
    if language not in regional.available(languages_config):
        raise DomainError("Langue non disponible.")
    if timezone not in TIMEZONES:
        raise DomainError("Fuseau horaire non pris en charge.")
    before = {"language": user.language, "timezone": user.timezone}
    user.language, user.timezone = language, timezone
    audit(user, "account.regional_updated", "user", user.id, before=before,
          after={"language": language, "timezone": timezone})


def revoke_role(actor, assignment_id):
    access.require(access.has_role(actor, "admin"), "Réservé à l'administration.")
    ra = Session.get(RoleAssignment, assignment_id or "")
    if not ra or not ra.active:
        raise NotFound("Rôle introuvable.")
    if ra.user_id == actor.id and ra.role == "admin":
        raise DomainError("Vous ne pouvez pas retirer votre propre rôle d'administrateur.")
    ra.active = False
    audit(actor, "staff.role_revoked", "user", ra.user_id, before={"role": ra.role})


def set_account_state(actor, user_id, state, reason):
    access.require(access.has_role(actor, "admin", "support"), "Réservé à l'administration.")
    user = Session.get(User, user_id or "")
    if not user:
        raise NotFound("Compte introuvable.")
    if state not in ("active", "suspended", "deactivated"):
        raise DomainError("État invalide.")
    if len((reason or "").strip()) < 5:
        raise DomainError("Motif obligatoire.")
    if user.id == actor.id:
        raise DomainError("Vous ne pouvez pas modifier votre propre compte.")
    before = user.state
    if state == "active" and not user.email_verified_at:
        raise DomainError("L'adresse email de ce compte n'est pas vérifiée.")
    if state == "active" and before in ("suspended", "deactivated"):
        from .profiles import is_complete
        state = "active" if is_complete(user) else "profile_incomplete"
    user.state, user.state_reason = state, reason.strip()
    if state != "active":
        for s in sessions(user):
            s.revoked_at = utcnow()
    audit(actor, f"account.{state}", "user", user.id, {"state": before}, {"state": state}, reason)
    emit(f"account.{state}", user.id, user_id=user.id)
    return user


# ------------------------------------------------------------------ jetons d'API (§30.1, application mobile)
API_TOKEN_DAYS = 30


def issue_api_token(user, name="API"):
    from ..models import ApiToken
    raw = "ymt_" + token(32)
    t = ApiToken(user_id=user.id, name=(name or "API")[:80], token_hash=sha256(raw),
                 expires_at=utcnow() + timedelta(days=API_TOKEN_DAYS))
    Session.add(t)
    Session.flush()
    audit(user, "api_token.issued", "api_token", t.id)
    return t, raw  # jeton renvoyé une seule fois


def api_user(raw):
    """Jeton → (jeton, compte) ; refusé si expiré, révoqué ou si le compte n'est plus utilisable."""
    from ..models import ApiToken
    if not raw or not raw.startswith("ymt_"):
        return None, None
    t = Session.scalar(select(ApiToken).where(ApiToken.token_hash == sha256(raw)))
    if not t or t.revoked_at or t.expires_at < utcnow():
        return None, None
    user = Session.get(User, t.user_id)
    if not user or user.state not in LOGIN_STATES:
        return None, None
    if not t.last_used_at or (utcnow() - t.last_used_at).total_seconds() > 60:
        t.last_used_at = utcnow()
    return t, user


def revoke_api_token(user, token_id):
    from ..models import ApiToken
    t = Session.get(ApiToken, token_id or "")
    if not t or t.user_id != user.id:
        raise NotFound("Jeton introuvable.")
    t.revoked_at = t.revoked_at or utcnow()
    audit(user, "api_token.revoked", "api_token", t.id)


def api_tokens(user):
    from ..models import ApiToken
    return Session.scalars(select(ApiToken).where(ApiToken.user_id == user.id, ApiToken.revoked_at.is_(None),
                                                  ApiToken.expires_at > utcnow())
                           .order_by(ApiToken.created_at.desc())).all()
