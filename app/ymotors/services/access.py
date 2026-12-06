"""Contrôle d'accès RBAC (§32.2), vérifié côté serveur à chaque action.

Deux familles indépendantes :
- rôle principal du compte (§6.1) : dealer, parts_seller, driver, mechanic, ou customer (client) ;
  chaque rôle reçoit une liste explicite de permissions ;
- rôles d'exploitation de la plateforme (globaux, séparés et tracés) : admin, moderator, accountant, support.

Propriété : un professionnel n'agit que sur ses propres boutiques, annonces et profil. Une ressource
étrangère répond « introuvable » (404) plutôt que « interdit », pour ne pas révéler son existence.
"""
from ..utils import DomainError, Forbidden, NotFound, utcnow

PRO_ROLES = {"dealer": "Concessionnaire", "parts_seller": "Vendeur de pièces détachées",
             "driver": "Chauffeur", "mechanic": "Mécanicien"}
ACCOUNT_ROLES = {**PRO_ROLES, "customer": "Client"}
ROLES = {"admin": "Administration", "moderator": "Modération et validation", "accountant": "Comptabilité",
         "support": "Support"}
ROLE_SCOPES = {r: ("global",) for r in ROLES}

PERMISSIONS = {
    "profile.edit": "Gérer son profil", "cv.manage": "Expériences et formations",
    "shops.manage": "Créer et gérer des boutiques", "vehicles.manage": "Publier des véhicules",
    "parts.manage": "Publier des pièces détachées", "stock.manage": "Gérer les stocks",
    "bookings.provide": "Recevoir des réservations", "requests.respond": "Répondre aux demandes",
    "requests.create": "Publier des demandes", "bookings.request": "Réserver",
    "reviews.write": "Évaluer après une prestation", "subscription.manage": "Gérer son forfait",
    "accounting.view": "Comptabilité de son activité", "devices.manage": "Appareils de gestion locale",
    "messages.use": "Messagerie", "availability.manage": "Gérer ses disponibilités",
}
_COMMON = ["profile.edit", "messages.use", "requests.create", "bookings.request", "reviews.write"]
ROLE_PERMISSIONS = {
    "dealer": _COMMON + ["cv.manage", "shops.manage", "vehicles.manage", "bookings.provide", "requests.respond",
                         "subscription.manage", "accounting.view", "devices.manage", "availability.manage"],
    "parts_seller": _COMMON + ["shops.manage", "parts.manage", "stock.manage", "requests.respond",
                               "subscription.manage", "accounting.view", "devices.manage"],
    "driver": _COMMON + ["cv.manage", "bookings.provide", "requests.respond", "accounting.view", "devices.manage",
                         "availability.manage"],
    "mechanic": _COMMON + ["cv.manage", "bookings.provide", "requests.respond", "accounting.view", "devices.manage",
                           "availability.manage"],
    "customer": _COMMON,
}
# Demandes diffusées à chaque rôle professionnel (§15.2 : respect des catégories).
REQUEST_AUDIENCE = {"vehicle_rent": "dealer", "vehicle_buy": "dealer", "part": "parts_seller",
                    "driver": "driver", "mechanic": "mechanic"}


def active_roles(user):
    if not user:
        return []
    now = utcnow()
    return [r for r in user.roles if r.active and (r.expires_at is None or r.expires_at > now)]


def role_names(user):
    return {r.role for r in active_roles(user)}


def has_role(user, *roles):
    return bool(role_names(user) & set(roles))


def is_staff(user):
    return bool(role_names(user))


def require(condition, message="Action non autorisée."):
    if not condition:
        raise Forbidden(message)


def can_moderate(user):
    return has_role(user, "admin", "moderator")


def can_finance(user):
    return has_role(user, "admin", "accountant")


def operational(user):
    """Compte utilisable pour agir (le profil incomplet peut seulement compléter son profil)."""
    return bool(user and user.state == "active")


def can(user, perm):
    if not user or user.state not in ("active", "profile_incomplete"):
        return False
    if user.state == "profile_incomplete" and perm not in ("profile.edit", "cv.manage"):
        return False
    return perm in ROLE_PERMISSIONS.get(user.role, ())


def require_perm(user, perm):
    if not user:
        raise Forbidden("Connexion requise.")
    if user.state == "profile_incomplete" and perm not in ("profile.edit", "cv.manage"):
        raise DomainError("Complétez d'abord votre profil.")
    if not can(user, perm):
        raise Forbidden("Votre type de compte ne permet pas cette action.")


def owned(user, obj, field="owner_user_id"):
    """Ressource appartenant à la personne, sinon « introuvable » (pas d'énumération)."""
    if obj is None or getattr(obj, field, None) != getattr(user, "id", None):
        raise NotFound("Élément introuvable.")
    return obj
