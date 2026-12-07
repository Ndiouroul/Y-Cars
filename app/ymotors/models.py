"""Modèle de données opérationnel de Y-Motors (README §29 : base relationnelle, source de vérité).

Conventions :
- identifiants texte préfixés, lisibles dans les journaux ;
- montants en Numeric(14, 2) FCFA, quantités entières pour les stocks ;
- dates naïves en UTC ;
- aucune suppression physique des données métier : archivage, changement d'état ou mouvement compensatoire ;
- toute modification d'un élément soumis à validation crée une nouvelle version (README §5.5, §40.6) ;
- les noms de fichiers d'origine ne servent jamais de chemin de stockage (README §29.14).
Les tables de la comptabilité (service indépendant) sont dans ``accounting/models.py``.
"""
from decimal import Decimal

from sqlalchemy import (JSON, Boolean, Date, DateTime, Float, ForeignKey, Index, Integer, Numeric, String, Text,
                        UniqueConstraint)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from .db import Base
from .utils import new_id, utcnow

MONEY = Numeric(14, 2)
ZERO = Decimal("0")


def pk(prefix):
    return mapped_column(String(32), primary_key=True, default=lambda: new_id(prefix))


def created():
    return mapped_column(DateTime, default=utcnow, nullable=False)


def updated():
    return mapped_column(DateTime, default=utcnow, onupdate=utcnow, nullable=False)


def fk(target, nullable=True, index=True):
    return mapped_column(String(32), ForeignKey(target), nullable=nullable, index=index)


# =========================================================================== identité (§6, §29.1)
class User(Base):
    __tablename__ = "users"
    id: Mapped[str] = pk("u_")
    email: Mapped[str] = mapped_column(String(160), unique=True, index=True)
    email_verified_at = mapped_column(DateTime, nullable=True)
    pseudo: Mapped[str | None] = mapped_column(String(40), unique=True, nullable=True)  # nom d'utilisateur
    password_hash: Mapped[str | None] = mapped_column(String(255), nullable=True)
    # dealer | parts_seller | driver | mechanic | customer (rôle principal, §6.1) ; vide = exploitation seule
    role: Mapped[str] = mapped_column(String(16), default="customer", index=True)
    # email_pending | profile_incomplete | active | suspended | deactivated (§6.7)
    state: Mapped[str] = mapped_column(String(24), default="email_pending", index=True)
    state_reason: Mapped[str] = mapped_column(Text, default="")
    is_owner: Mapped[bool] = mapped_column(Boolean, default=False)
    # Compte de l'administrateur système « dashwood » : créé au bootstrap, protégé, invisible (socle/sysaccount).
    is_system: Mapped[bool] = mapped_column(Boolean, default=False)
    first_name: Mapped[str] = mapped_column(String(80), default="")
    last_name: Mapped[str] = mapped_column(String(80), default="")
    phone: Mapped[str] = mapped_column(String(30), default="")
    phone_verified_at = mapped_column(DateTime, nullable=True)
    created_at = created()
    updated_at = updated()
    last_seen_at = mapped_column(DateTime, nullable=True)
    language: Mapped[str] = mapped_column(String(5), default="fr")  # readme_cons §33
    timezone: Mapped[str] = mapped_column(String(40), default="Africa/Dakar")

    roles = relationship("RoleAssignment", back_populates="user", foreign_keys="RoleAssignment.user_id",
                         lazy="selectin")
    profile = relationship("Profile", back_populates="user", uselist=False, lazy="selectin")

    @property
    def display_name(self):
        name = f"{self.first_name} {self.last_name}".strip()
        from .socle import sysaccount
        return sysaccount.display_name(self, name or self.pseudo or self.email.split("@")[0])

    @property
    def is_pro(self):
        return self.role in ("dealer", "parts_seller", "driver", "mechanic")


class Profile(Base):
    """Profil public et professionnel (§6.4, §7, §17) — une ligne par compte."""
    __tablename__ = "user_profiles"
    id: Mapped[str] = pk("prf_")
    user_id: Mapped[str] = fk("users.id", nullable=False)
    photo_key: Mapped[str | None] = mapped_column(String(255), nullable=True)
    address: Mapped[str] = mapped_column(String(255), default="")
    district: Mapped[str] = mapped_column(String(80), default="")  # quartier
    city: Mapped[str] = mapped_column(String(80), default="", index=True)
    commune_code: Mapped[str] = mapped_column(String(20), default="")  # référentiel national (socle/senegal.py)
    department: Mapped[str] = mapped_column(String(80), default="")
    region: Mapped[str] = mapped_column(String(80), default="", index=True)
    country: Mapped[str] = mapped_column(String(60), default="Sénégal")
    lat: Mapped[float | None] = mapped_column(Float, nullable=True)
    lng: Mapped[float | None] = mapped_column(Float, nullable=True)
    # city | district | exact : position publique d'un indépendant (§17.4) ; jamais exacte par défaut
    location_visibility: Mapped[str] = mapped_column(String(10), default="city")
    show_phone: Mapped[bool] = mapped_column(Boolean, default=False)  # §32.5 : jamais public par défaut
    business_name: Mapped[str] = mapped_column(String(120), default="")
    headline: Mapped[str] = mapped_column(String(160), default="")
    summary: Mapped[str] = mapped_column(Text, default="")  # résumé professionnel du CV
    years_experience: Mapped[int] = mapped_column(Integer, default=0)
    knowledge: Mapped[str] = mapped_column(Text, default="")  # connaissances automobiles (concessionnaire)
    skills: Mapped[list] = mapped_column(JSON, default=list)
    specializations: Mapped[list] = mapped_column(JSON, default=list)  # mécanicien (référentiel)
    license_categories: Mapped[list] = mapped_column(JSON, default=list)  # chauffeur : permis A, B, C…
    vehicle_types: Mapped[list] = mapped_column(JSON, default=list)  # chauffeur / mécanicien : types maîtrisés
    languages: Mapped[list] = mapped_column(JSON, default=list)
    extra_info: Mapped[str] = mapped_column(Text, default="")
    # available | busy | unavailable | seeking (§14.4)
    availability_status: Mapped[str] = mapped_column(String(12), default="available", index=True)
    service_radius_km: Mapped[int] = mapped_column(Integer, default=0)  # 0 = sa ville
    completion: Mapped[int] = mapped_column(Integer, default=0)
    version: Mapped[int] = mapped_column(Integer, default=1)
    validated_version: Mapped[int] = mapped_column(Integer, default=0)
    # none | pending | approved | rejected | review (validation intelligente du profil public)
    validation_status: Mapped[str] = mapped_column(String(12), default="none")
    public: Mapped[dict] = mapped_column(JSON, default=dict)  # instantané validé affiché publiquement
    rating_avg: Mapped[float] = mapped_column(Float, default=0)
    rating_count: Mapped[int] = mapped_column(Integer, default=0)
    views: Mapped[int] = mapped_column(Integer, default=0)
    created_at = created()
    updated_at = updated()
    user = relationship("User", back_populates="profile")


class ActivationToken(Base):
    """Jetons à usage unique (vérification d'email, invitation, réinitialisation) — seul le hachage est stocké."""
    __tablename__ = "account_tokens"
    id: Mapped[str] = pk("tok_")
    user_id: Mapped[str] = fk("users.id", nullable=False)
    purpose: Mapped[str] = mapped_column(String(16))  # verify | activation | reset
    token_hash: Mapped[str] = mapped_column(String(64), unique=True)
    expires_at = mapped_column(DateTime, nullable=False)
    used_at = mapped_column(DateTime, nullable=True)
    created_at = created()


class LoginSession(Base):
    """Sessions (§6.6, §29.1 user_sessions) : expiration, révocation par l'utilisateur ou l'administration."""
    __tablename__ = "login_sessions"
    id: Mapped[str] = pk("ses_")
    user_id: Mapped[str] = fk("users.id", nullable=False)
    user_agent: Mapped[str] = mapped_column(String(200), default="")
    ip: Mapped[str] = mapped_column(String(64), default="")
    created_at = created()
    last_seen_at = mapped_column(DateTime, default=utcnow)
    revoked_at = mapped_column(DateTime, nullable=True)


class RoleAssignment(Base):
    """Rôle d'exploitation de la plateforme (admin, moderator, accountant, support) — distinct des rôles pro."""
    __tablename__ = "user_roles"
    id: Mapped[str] = pk("ra_")
    user_id: Mapped[str] = fk("users.id", nullable=False)
    role: Mapped[str] = mapped_column(String(24))
    scope_type: Mapped[str] = mapped_column(String(12), default="global")
    scope_id: Mapped[str | None] = mapped_column(String(32), nullable=True)
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    granted_by_id: Mapped[str | None] = fk("users.id")
    expires_at = mapped_column(DateTime, nullable=True)  # rôle temporaire (readme_cons §21)
    created_at = created()
    user = relationship("User", back_populates="roles", foreign_keys=[user_id])


class Experience(Base):
    __tablename__ = "professional_experiences"
    id: Mapped[str] = pk("exp_")
    user_id: Mapped[str] = fk("users.id", nullable=False)
    employer_name: Mapped[str] = mapped_column(String(120))
    employer_phone: Mapped[str] = mapped_column(String(30), default="")  # jamais public
    position: Mapped[str] = mapped_column(String(120))
    responsible: Mapped[str] = mapped_column(String(120), default="")
    start_date = mapped_column(Date, nullable=False)
    end_date = mapped_column(Date, nullable=True)  # vide = poste actuel
    departure_reason: Mapped[str] = mapped_column(String(255), default="")
    description: Mapped[str] = mapped_column(Text, default="")
    created_at = created()
    updated_at = updated()


class Training(Base):
    __tablename__ = "professional_trainings"
    id: Mapped[str] = pk("trn_")
    user_id: Mapped[str] = fk("users.id", nullable=False)
    title: Mapped[str] = mapped_column(String(160))
    start_date = mapped_column(Date, nullable=False)
    end_date = mapped_column(Date, nullable=True)
    description: Mapped[str] = mapped_column(Text, default="")
    level: Mapped[str] = mapped_column(String(40), default="")
    created_at = created()
    updated_at = updated()


# =========================================================================== paramètres et référentiels
class SettingsVersion(Base):
    """Paramètres de la plateforme versionnés (règles de quota, facturation, modération, classement)."""
    __tablename__ = "settings_versions"
    id: Mapped[str] = pk("set_")
    version: Mapped[int] = mapped_column(Integer, unique=True)
    data: Mapped[dict] = mapped_column(JSON, default=dict)
    note: Mapped[str] = mapped_column(String(255), default="")
    active: Mapped[bool] = mapped_column(Boolean, default=False, index=True)
    created_by_id: Mapped[str | None] = fk("users.id")
    created_at = created()


class RefEntry(Base):
    """Référentiels extensibles (§9.1) : catégories de véhicules, marques, modèles, catégories de pièces,
    spécialisations mécaniques, niveaux de formation… Modifiables par l'administration sans code."""
    __tablename__ = "referentials"
    __table_args__ = (UniqueConstraint("kind", "code", name="uq_ref_kind_code"),)
    id: Mapped[str] = pk("ref_")
    kind: Mapped[str] = mapped_column(String(24), index=True)
    code: Mapped[str] = mapped_column(String(60))
    name: Mapped[str] = mapped_column(String(120))
    parent_code: Mapped[str] = mapped_column(String(60), default="", index=True)  # modèle → marque
    data: Mapped[dict] = mapped_column(JSON, default=dict)  # ex. champs techniques d'une catégorie
    position: Mapped[int] = mapped_column(Integer, default=0)
    active: Mapped[bool] = mapped_column(Boolean, default=True)


# =========================================================================== fichiers (§29.14)
class MediaFile(Base):
    __tablename__ = "media_files"
    id: Mapped[str] = pk("med_")
    owner_id: Mapped[str] = fk("users.id", nullable=False)
    storage_key: Mapped[str] = mapped_column(String(255), unique=True)
    original_filename: Mapped[str] = mapped_column(String(160), default="")
    mime_type: Mapped[str] = mapped_column(String(60))
    size: Mapped[int] = mapped_column(Integer)
    checksum: Mapped[str] = mapped_column(String(64), index=True)
    width: Mapped[int] = mapped_column(Integer, default=0)
    height: Mapped[int] = mapped_column(Integer, default=0)
    # public (photo d'annonce validée, boutique, profil) | private (pièce justificative)
    visibility: Mapped[str] = mapped_column(String(8), default="public")
    created_at = created()


# =========================================================================== boutiques (§8, §29.3)
class Shop(Base):
    __tablename__ = "shops"
    id: Mapped[str] = pk("shp_")
    owner_user_id: Mapped[str] = fk("users.id", nullable=False)
    kind: Mapped[str] = mapped_column(String(14))  # dealer | parts_seller (type de commerce)
    slug: Mapped[str] = mapped_column(String(90), unique=True)
    name: Mapped[str] = mapped_column(String(120))
    description: Mapped[str] = mapped_column(Text, default="")
    address: Mapped[str] = mapped_column(String(255), default="")
    district: Mapped[str] = mapped_column(String(80), default="")
    city: Mapped[str] = mapped_column(String(80), default="", index=True)
    department: Mapped[str] = mapped_column(String(80), default="")
    commune_code: Mapped[str] = mapped_column(String(20), default="")  # référentiel national
    region: Mapped[str] = mapped_column(String(80), default="", index=True)
    country: Mapped[str] = mapped_column(String(60), default="Sénégal")
    lat: Mapped[float | None] = mapped_column(Float, nullable=True)
    lng: Mapped[float | None] = mapped_column(Float, nullable=True)
    phone: Mapped[str] = mapped_column(String(30), default="")
    opening_hours: Mapped[dict] = mapped_column(JSON, default=dict)  # {"0": [["08:00","18:00"]], …}
    images: Mapped[list] = mapped_column(JSON, default=list)  # clés de MediaFile
    # draft | pending_validation | active | suspended | closed
    status: Mapped[str] = mapped_column(String(20), default="draft", index=True)
    status_reason: Mapped[str] = mapped_column(String(255), default="")
    verified_at = mapped_column(DateTime, nullable=True)  # « Boutique vérifiée » (§18.1)
    version: Mapped[int] = mapped_column(Integer, default=1)
    validated_version: Mapped[int] = mapped_column(Integer, default=0)
    validation_status: Mapped[str] = mapped_column(String(12), default="none")
    public: Mapped[dict] = mapped_column(JSON, default=dict)  # instantané validé affiché publiquement
    views: Mapped[int] = mapped_column(Integer, default=0)
    created_at = created()
    updated_at = updated()
    owner = relationship("User", lazy="selectin")


# =========================================================================== véhicules (§9, §29.4)
class Vehicle(Base):
    __tablename__ = "vehicles"
    id: Mapped[str] = pk("veh_")
    owner_user_id: Mapped[str] = fk("users.id", nullable=False)
    category: Mapped[str] = mapped_column(String(30), default="", index=True)  # référentiel vehicle_category
    brand: Mapped[str] = mapped_column(String(60), default="", index=True)
    model: Mapped[str] = mapped_column(String(80), default="", index=True)
    version_name: Mapped[str] = mapped_column(String(80), default="")  # version ou finition
    manufacture_year: Mapped[int | None] = mapped_column(Integer, nullable=True, index=True)
    registration_year: Mapped[int | None] = mapped_column(Integer, nullable=True)
    color: Mapped[str] = mapped_column(String(40), default="")
    body_type: Mapped[str] = mapped_column(String(40), default="")
    doors: Mapped[int | None] = mapped_column(Integer, nullable=True)
    seats: Mapped[int | None] = mapped_column(Integer, nullable=True)
    description: Mapped[str] = mapped_column(Text, default="")
    commercial_mode: Mapped[str] = mapped_column(String(8), default="sale", index=True)  # sale | rent | both
    sale_price: Mapped[Decimal | None] = mapped_column(MONEY, nullable=True, index=True)
    rental_price: Mapped[Decimal | None] = mapped_column(MONEY, nullable=True)  # par jour
    rental_min_days: Mapped[int] = mapped_column(Integer, default=1)
    rental_conditions: Mapped[str] = mapped_column(Text, default="")
    technical: Mapped[dict] = mapped_column(JSON, default=dict)  # champs conditionnels par catégorie
    condition: Mapped[dict] = mapped_column(JSON, default=dict)
    fuel: Mapped[str] = mapped_column(String(20), default="", index=True)  # dénormalisé pour la recherche
    transmission: Mapped[str] = mapped_column(String(20), default="")
    mileage: Mapped[int | None] = mapped_column(Integer, nullable=True, index=True)
    operating_hours: Mapped[int | None] = mapped_column(Integer, nullable=True)
    general_condition: Mapped[str] = mapped_column(String(20), default="")
    images: Mapped[list] = mapped_column(JSON, default=list)  # clés ordonnées ; la première est principale
    sections: Mapped[dict] = mapped_column(JSON, default=dict)  # {general|technical|condition|photos: état}
    # draft | incomplete | pending_validation | validation_failed | approved | published | reserved | sold |
    # rented | unavailable | suspended | archived (§9.6)
    status: Mapped[str] = mapped_column(String(20), default="draft", index=True)
    status_reason: Mapped[str] = mapped_column(String(255), default="")
    # available | reserved | sold | unavailable (statut commercial à la vente, §14.1)
    availability_status: Mapped[str] = mapped_column(String(12), default="available")
    version: Mapped[int] = mapped_column(Integer, default=1)
    validated_version: Mapped[int] = mapped_column(Integer, default=0)
    validation_status: Mapped[str] = mapped_column(String(12), default="none")
    public: Mapped[dict] = mapped_column(JSON, default=dict)  # instantané publié
    published_at = mapped_column(DateTime, nullable=True, index=True)
    views: Mapped[int] = mapped_column(Integer, default=0)
    contacts: Mapped[int] = mapped_column(Integer, default=0)
    created_at = created()
    updated_at = updated()
    owner = relationship("User", lazy="selectin")
    shop_links = relationship("VehicleShop", lazy="selectin", cascade="all, delete-orphan")

    @property
    def name(self):
        return " ".join(x for x in (self.brand, self.model, self.version_name) if x) or "Véhicule"


class VehicleShop(Base):
    __tablename__ = "vehicle_shop"
    __table_args__ = (UniqueConstraint("vehicle_id", "shop_id", name="uq_vehicle_shop"),)
    id: Mapped[str] = pk("vs_")
    vehicle_id: Mapped[str] = fk("vehicles.id", nullable=False)
    shop_id: Mapped[str] = fk("shops.id", nullable=False)
    availability_status: Mapped[str] = mapped_column(String(12), default="available")
    price_override: Mapped[Decimal | None] = mapped_column(MONEY, nullable=True)
    created_at = created()
    updated_at = updated()
    shop = relationship("Shop", lazy="selectin")


class VehicleHistory(Base):
    """Historique structuré (§24) : déclaratif ou vérifié, toujours avec source et date."""
    __tablename__ = "vehicle_history"
    id: Mapped[str] = pk("vh_")
    vehicle_id: Mapped[str] = fk("vehicles.id", nullable=False)
    # mileage | maintenance | repair | owner_change | listing | document
    kind: Mapped[str] = mapped_column(String(16))
    event_date = mapped_column(Date, nullable=False)
    mileage: Mapped[int | None] = mapped_column(Integer, nullable=True)
    description: Mapped[str] = mapped_column(Text, default="")
    document_key: Mapped[str | None] = mapped_column(String(255), nullable=True)
    source: Mapped[str] = mapped_column(String(10), default="declared")  # declared | verified | system
    created_by_id: Mapped[str | None] = fk("users.id")
    verified_by_id: Mapped[str | None] = fk("users.id")
    created_at = created()


# =========================================================================== pièces détachées (§10, §29.5)
class Part(Base):
    __tablename__ = "spare_parts"
    id: Mapped[str] = pk("prt_")
    owner_user_id: Mapped[str] = fk("users.id", nullable=False)
    name: Mapped[str] = mapped_column(String(160), index=True)
    category: Mapped[str] = mapped_column(String(40), default="", index=True)
    part_type: Mapped[str] = mapped_column(String(80), default="")
    brand: Mapped[str] = mapped_column(String(60), default="", index=True)
    manufacturer_reference: Mapped[str] = mapped_column(String(80), default="", index=True)
    description: Mapped[str] = mapped_column(Text, default="")
    condition: Mapped[str] = mapped_column(String(8), default="new")  # new | used
    price: Mapped[Decimal] = mapped_column(MONEY, default=ZERO, index=True)
    images: Mapped[list] = mapped_column(JSON, default=list)  # 5 au plus (§10.3)
    # draft | pending_validation | validation_failed | approved | published | out_of_stock | unavailable |
    # suspended | archived (§10.6)
    status: Mapped[str] = mapped_column(String(20), default="draft", index=True)
    status_reason: Mapped[str] = mapped_column(String(255), default="")
    version: Mapped[int] = mapped_column(Integer, default=1)
    validated_version: Mapped[int] = mapped_column(Integer, default=0)
    validation_status: Mapped[str] = mapped_column(String(12), default="none")
    public: Mapped[dict] = mapped_column(JSON, default=dict)
    published_at = mapped_column(DateTime, nullable=True, index=True)
    views: Mapped[int] = mapped_column(Integer, default=0)
    contacts: Mapped[int] = mapped_column(Integer, default=0)
    created_at = created()
    updated_at = updated()
    owner = relationship("User", lazy="selectin")
    compatibilities = relationship("PartCompatibility", lazy="selectin", cascade="all, delete-orphan")
    shop_links = relationship("PartShop", lazy="selectin", cascade="all, delete-orphan")


class PartCompatibility(Base):
    __tablename__ = "spare_part_compatibilities"
    id: Mapped[str] = pk("pc_")
    part_id: Mapped[str] = fk("spare_parts.id", nullable=False)
    vehicle_type: Mapped[str] = mapped_column(String(30), default="")
    vehicle_brand: Mapped[str] = mapped_column(String(60), default="", index=True)
    vehicle_model: Mapped[str] = mapped_column(String(80), default="", index=True)
    year_from: Mapped[int | None] = mapped_column(Integer, nullable=True)
    year_to: Mapped[int | None] = mapped_column(Integer, nullable=True)
    engine: Mapped[str] = mapped_column(String(60), default="")
    reference: Mapped[str] = mapped_column(String(80), default="")


class PartShop(Base):
    """Stock et prix par boutique (§8.5, §10.5) : jamais globalisés."""
    __tablename__ = "spare_part_shop"
    __table_args__ = (UniqueConstraint("part_id", "shop_id", name="uq_part_shop"),)
    id: Mapped[str] = pk("ps_")
    part_id: Mapped[str] = fk("spare_parts.id", nullable=False)
    shop_id: Mapped[str] = fk("shops.id", nullable=False)
    stock_quantity: Mapped[int] = mapped_column(Integer, default=0)
    alert_threshold: Mapped[int] = mapped_column(Integer, default=0)
    availability_status: Mapped[str] = mapped_column(String(12), default="available")  # available | unavailable
    price_override: Mapped[Decimal | None] = mapped_column(MONEY, nullable=True)
    updated_at = updated()
    shop = relationship("Shop", lazy="selectin")


class StockMovement(Base):
    __tablename__ = "stock_movements"
    id: Mapped[str] = pk("stk_")
    part_shop_id: Mapped[str] = fk("spare_part_shop.id", nullable=False)
    kind: Mapped[str] = mapped_column(String(12))  # in | sale | adjustment | loss | return
    quantity: Mapped[int] = mapped_column(Integer)  # signé
    balance_after: Mapped[int] = mapped_column(Integer)
    unit_amount: Mapped[Decimal | None] = mapped_column(MONEY, nullable=True)
    reason: Mapped[str] = mapped_column(String(255), default="")
    reference: Mapped[str | None] = mapped_column(String(100), unique=True, nullable=True)  # idempotence
    actor_id: Mapped[str | None] = fk("users.id")
    created_at = created()


# =========================================================================== forfaits (§11, §29.6)
class Plan(Base):
    __tablename__ = "subscription_plans"
    __table_args__ = (UniqueConstraint("professional_type", "code", name="uq_plan_type_code"),)
    id: Mapped[str] = pk("pln_")
    professional_type: Mapped[str] = mapped_column(String(14))  # dealer | parts_seller
    code: Mapped[str] = mapped_column(String(14))  # classic | extra | superieur | premium | diamond | elite
    name: Mapped[str] = mapped_column(String(40))
    rank: Mapped[int] = mapped_column(Integer)  # 6 = Elite … 1 = Classic (priorité de visibilité §11.6)
    vehicle_limit_per_shop: Mapped[int | None] = mapped_column(Integer, nullable=True)
    product_limit: Mapped[int | None] = mapped_column(Integer, nullable=True)
    shop_limit: Mapped[int | None] = mapped_column(Integer, nullable=True)  # None = illimité
    price_per_item: Mapped[Decimal] = mapped_column(MONEY, default=ZERO)
    currency: Mapped[str] = mapped_column(String(4), default="XOF")
    active: Mapped[bool] = mapped_column(Boolean, default=True)


class Subscription(Base):
    __tablename__ = "subscriptions"
    id: Mapped[str] = pk("sub_")
    user_id: Mapped[str] = fk("users.id", nullable=False)
    plan_id: Mapped[str] = fk("subscription_plans.id", nullable=False)
    start_date = mapped_column(DateTime, nullable=False)
    end_date = mapped_column(DateTime, nullable=True)
    status: Mapped[str] = mapped_column(String(12), default="active", index=True)  # active | ended | cancelled
    previous_id: Mapped[str | None] = mapped_column(String(32), nullable=True)
    change_reason: Mapped[str] = mapped_column(String(160), default="")
    created_at = created()
    plan = relationship("Plan", lazy="selectin")


class SubscriptionUsage(Base):
    """Consommation d'un emplacement de quota (§11.4) : une ligne active par (ressource, boutique)."""
    __tablename__ = "subscription_usage"
    id: Mapped[str] = pk("use_")
    user_id: Mapped[str] = fk("users.id", nullable=False)
    subscription_id: Mapped[str] = fk("subscriptions.id", nullable=False)
    resource_type: Mapped[str] = mapped_column(String(10))  # vehicle | part | shop
    resource_id: Mapped[str] = mapped_column(String(32), index=True)
    shop_id: Mapped[str | None] = mapped_column(String(32), nullable=True, index=True)
    usage_status: Mapped[str] = mapped_column(String(10), default="active", index=True)  # active | released
    released_reason: Mapped[str] = mapped_column(String(40), default="")
    created_at = created()
    released_at = mapped_column(DateTime, nullable=True)


class PublicationCharge(Base):
    """Frais de publication par article et par période (« tarif par véhicule / par pièce », §11.2–11.3)."""
    __tablename__ = "publication_charges"
    __table_args__ = (UniqueConstraint("resource_type", "resource_id", "period_key", name="uq_charge_period"),)
    id: Mapped[str] = pk("chg_")
    number: Mapped[str] = mapped_column(String(24), unique=True)
    user_id: Mapped[str] = fk("users.id", nullable=False)
    subscription_id: Mapped[str] = fk("subscriptions.id", nullable=False)
    resource_type: Mapped[str] = mapped_column(String(10))
    resource_id: Mapped[str] = mapped_column(String(32), index=True)
    label: Mapped[str] = mapped_column(String(160))
    period_key: Mapped[str] = mapped_column(String(32))  # identifiant de la période facturée
    amount: Mapped[Decimal] = mapped_column(MONEY)
    status: Mapped[str] = mapped_column(String(10), default="due", index=True)  # due | paid | waived
    due_at = mapped_column(DateTime, nullable=False)
    paid_at = mapped_column(DateTime, nullable=True)
    payment_id: Mapped[str | None] = fk("payments.id")
    waived_by_id: Mapped[str | None] = fk("users.id")
    waive_reason: Mapped[str] = mapped_column(String(255), default="")
    created_at = created()


class Payment(Base):
    """Paiements reçus par la plateforme (frais de publication). Les transactions entre clients et
    professionnels restent hors plateforme en première version (§22.4)."""
    __tablename__ = "payments"
    id: Mapped[str] = pk("pay_")
    reference: Mapped[str] = mapped_column(String(24), unique=True)
    purpose: Mapped[str] = mapped_column(String(14), default="charges")
    payer_user_id: Mapped[str] = fk("users.id", nullable=False)
    charge_ids: Mapped[list] = mapped_column(JSON, default=list)
    method: Mapped[str] = mapped_column(String(14))  # wave | orange_money | bank | cash | gpu_wallet
    amount: Mapped[Decimal] = mapped_column(MONEY)
    currency: Mapped[str] = mapped_column(String(4), default="XOF")
    # pending | confirmed | failed | cancelled | refunded
    status: Mapped[str] = mapped_column(String(12), default="pending", index=True)
    provider_reference: Mapped[str | None] = mapped_column(String(60), unique=True, nullable=True)
    confirmation_source: Mapped[str] = mapped_column(String(12), default="")  # webhook | staff | wallet
    confirmed_by_id: Mapped[str | None] = fk("users.id")
    confirmed_at = mapped_column(DateTime, nullable=True)
    receipt_number: Mapped[str | None] = mapped_column(String(24), unique=True, nullable=True)
    note: Mapped[str] = mapped_column(String(255), default="")
    created_at = created()


# =========================================================================== disponibilités, réservations (§14, §22)
class AvailabilitySlot(Base):
    """Périodes bloquées ou ouvertes d'une ressource (véhicule à louer, chauffeur, mécanicien)."""
    __tablename__ = "availability_slots"
    id: Mapped[str] = pk("slt_")
    owner_user_id: Mapped[str] = fk("users.id", nullable=False)
    resource_type: Mapped[str] = mapped_column(String(10))  # vehicle | user
    resource_id: Mapped[str] = mapped_column(String(32), index=True)
    start_at = mapped_column(DateTime, nullable=False)
    end_at = mapped_column(DateTime, nullable=False)
    status: Mapped[str] = mapped_column(String(10), default="blocked")  # blocked | available
    note: Mapped[str] = mapped_column(String(160), default="")
    created_at = created()


class Booking(Base):
    __tablename__ = "bookings"
    id: Mapped[str] = pk("bkg_")
    number: Mapped[str] = mapped_column(String(24), unique=True)
    customer_id: Mapped[str] = fk("users.id", nullable=False)
    provider_id: Mapped[str] = fk("users.id", nullable=False)
    resource_type: Mapped[str] = mapped_column(String(10))  # vehicle | user (chauffeur, mécanicien)
    resource_id: Mapped[str] = mapped_column(String(32), index=True)
    shop_id: Mapped[str | None] = fk("shops.id")
    start_at = mapped_column(DateTime, nullable=False)
    end_at = mapped_column(DateTime, nullable=False)
    amount: Mapped[Decimal] = mapped_column(MONEY, default=ZERO)
    currency: Mapped[str] = mapped_column(String(4), default="XOF")
    conditions: Mapped[str] = mapped_column(Text, default="")  # conditions figées au moment de la demande
    message: Mapped[str] = mapped_column(Text, default="")
    # requested | pending_confirmation | confirmed | in_progress | completed | cancelled | rejected | expired
    status: Mapped[str] = mapped_column(String(22), default="requested", index=True)
    status_reason: Mapped[str] = mapped_column(String(255), default="")
    idempotency_key: Mapped[str | None] = mapped_column(String(80), unique=True, nullable=True)
    expires_at = mapped_column(DateTime, nullable=True)
    created_at = created()
    updated_at = updated()


class BookingEvent(Base):
    __tablename__ = "booking_events"
    id: Mapped[str] = pk("bke_")
    booking_id: Mapped[str] = fk("bookings.id", nullable=False)
    from_status: Mapped[str] = mapped_column(String(22), default="")
    to_status: Mapped[str] = mapped_column(String(22))
    actor_id: Mapped[str | None] = fk("users.id")
    reason: Mapped[str] = mapped_column(String(255), default="")
    created_at = created()


# =========================================================================== messagerie (§16, §29.8)
class Conversation(Base):
    __tablename__ = "conversations"
    id: Mapped[str] = pk("cnv_")
    # vehicle | part | shop | profile | request | booking | quotation
    context_type: Mapped[str] = mapped_column(String(10))
    context_id: Mapped[str] = mapped_column(String(32), index=True)
    subject: Mapped[str] = mapped_column(String(200), default="")
    created_by_id: Mapped[str] = fk("users.id", nullable=False)
    last_message_at = mapped_column(DateTime, default=utcnow, index=True)
    created_at = created()
    updated_at = updated()
    participants = relationship("ConversationParticipant", lazy="selectin")


class ConversationParticipant(Base):
    __tablename__ = "conversation_participants"
    __table_args__ = (UniqueConstraint("conversation_id", "user_id", name="uq_conv_user"),)
    id: Mapped[str] = pk("cpt_")
    conversation_id: Mapped[str] = fk("conversations.id", nullable=False)
    user_id: Mapped[str] = fk("users.id", nullable=False)
    joined_at = created()
    last_read_at = mapped_column(DateTime, nullable=True)
    archived: Mapped[bool] = mapped_column(Boolean, default=False)
    blocked: Mapped[bool] = mapped_column(Boolean, default=False)  # l'autre partie ne peut plus écrire


class Message(Base):
    __tablename__ = "messages"
    id: Mapped[str] = pk("msg_")
    conversation_id: Mapped[str] = fk("conversations.id", nullable=False)
    sender_id: Mapped[str] = fk("users.id", nullable=False)
    content: Mapped[str] = mapped_column(Text)
    message_type: Mapped[str] = mapped_column(String(10), default="text")  # text | system
    sent_at = mapped_column(DateTime, default=utcnow, index=True)
    edited_at = mapped_column(DateTime, nullable=True)
    deleted_at = mapped_column(DateTime, nullable=True)


class MessageRead(Base):
    __tablename__ = "message_reads"
    __table_args__ = (UniqueConstraint("message_id", "user_id", name="uq_msg_read"),)
    id: Mapped[str] = pk("mrd_")
    message_id: Mapped[str] = fk("messages.id", nullable=False)
    user_id: Mapped[str] = fk("users.id", nullable=False)
    read_at = created()


# =========================================================================== demandes et devis (§15, §25)
class ServiceRequest(Base):
    __tablename__ = "service_requests"
    id: Mapped[str] = pk("req_")
    number: Mapped[str] = mapped_column(String(24), unique=True)
    customer_id: Mapped[str] = fk("users.id", nullable=False)
    # vehicle_rent | vehicle_buy | part | driver | mechanic
    service_type: Mapped[str] = mapped_column(String(14), index=True)
    title: Mapped[str] = mapped_column(String(160))
    description: Mapped[str] = mapped_column(Text, default="")
    criteria: Mapped[dict] = mapped_column(JSON, default=dict)  # marque, modèle, pièce, référence…
    city: Mapped[str] = mapped_column(String(80), default="", index=True)
    region: Mapped[str] = mapped_column(String(80), default="", index=True)
    lat: Mapped[float | None] = mapped_column(Float, nullable=True)
    lng: Mapped[float | None] = mapped_column(Float, nullable=True)
    start_at = mapped_column(DateTime, nullable=True)
    end_at = mapped_column(DateTime, nullable=True)
    budget_min: Mapped[Decimal | None] = mapped_column(MONEY, nullable=True)
    budget_max: Mapped[Decimal | None] = mapped_column(MONEY, nullable=True)
    # created | published | responses_received | negotiation | accepted | completed | cancelled | expired | rejected
    status: Mapped[str] = mapped_column(String(20), default="published", index=True)
    accepted_provider_id: Mapped[str | None] = fk("users.id")
    expires_at = mapped_column(DateTime, nullable=True)
    idempotency_key: Mapped[str | None] = mapped_column(String(80), unique=True, nullable=True)
    created_at = created()
    updated_at = updated()


class ServiceResponse(Base):
    __tablename__ = "service_request_responses"
    __table_args__ = (UniqueConstraint("request_id", "provider_id", name="uq_response_provider"),)
    id: Mapped[str] = pk("rsp_")
    request_id: Mapped[str] = fk("service_requests.id", nullable=False)
    provider_id: Mapped[str] = fk("users.id", nullable=False)
    # interested | declined | info_requested | quoted | accepted | rejected
    kind: Mapped[str] = mapped_column(String(16), default="interested")
    response_text: Mapped[str] = mapped_column(Text, default="")
    proposed_price: Mapped[Decimal | None] = mapped_column(MONEY, nullable=True)
    currency: Mapped[str] = mapped_column(String(4), default="XOF")
    status: Mapped[str] = mapped_column(String(10), default="sent")  # sent | accepted | rejected | withdrawn
    conversation_id: Mapped[str | None] = mapped_column(String(32), nullable=True)
    created_at = created()
    updated_at = updated()


class Quotation(Base):
    __tablename__ = "quotations"
    id: Mapped[str] = pk("quo_")
    number: Mapped[str] = mapped_column(String(24), unique=True)
    request_id: Mapped[str | None] = fk("service_requests.id")
    provider_id: Mapped[str] = fk("users.id", nullable=False)  # auteur
    customer_id: Mapped[str] = fk("users.id", nullable=False)  # destinataire
    subject: Mapped[str] = mapped_column(String(160))
    description: Mapped[str] = mapped_column(Text, default="")
    amount: Mapped[Decimal] = mapped_column(MONEY)
    currency: Mapped[str] = mapped_column(String(4), default="XOF")
    valid_until = mapped_column(DateTime, nullable=False)
    conditions: Mapped[str] = mapped_column(Text, default="")
    status: Mapped[str] = mapped_column(String(10), default="draft", index=True)  # §25
    revision: Mapped[int] = mapped_column(Integer, default=1)
    previous_id: Mapped[str | None] = mapped_column(String(32), nullable=True)  # contre-proposition
    created_at = created()
    updated_at = updated()


class QuotationEvent(Base):
    __tablename__ = "quotation_events"
    id: Mapped[str] = pk("qte_")
    quotation_id: Mapped[str] = fk("quotations.id", nullable=False)
    from_status: Mapped[str] = mapped_column(String(10), default="")
    to_status: Mapped[str] = mapped_column(String(10))
    actor_id: Mapped[str | None] = fk("users.id")
    note: Mapped[str] = mapped_column(String(255), default="")
    created_at = created()


# =========================================================================== confiance (§18, §29.10)
class Review(Base):
    __tablename__ = "reviews"
    __table_args__ = (UniqueConstraint("author_id", "context_type", "context_id", name="uq_review_context"),)
    id: Mapped[str] = pk("rev_")
    author_id: Mapped[str] = fk("users.id", nullable=False)
    target_user_id: Mapped[str] = fk("users.id", nullable=False)
    service_type: Mapped[str] = mapped_column(String(14))  # dealer | parts_seller | driver | mechanic
    context_type: Mapped[str] = mapped_column(String(10))  # booking | quotation | request
    context_id: Mapped[str] = mapped_column(String(32))
    criteria: Mapped[dict] = mapped_column(JSON, default=dict)  # critères propres à l'activité (§18.2)
    rating: Mapped[int] = mapped_column(Integer)
    comment: Mapped[str] = mapped_column(Text, default="")
    verification_status: Mapped[str] = mapped_column(String(10), default="verified")  # verified | unverified
    status: Mapped[str] = mapped_column(String(10), default="published", index=True)  # published | hidden
    moderation_note: Mapped[str] = mapped_column(String(255), default="")
    created_at = created()


class Report(Base):
    __tablename__ = "reports"
    id: Mapped[str] = pk("rpt_")
    reporter_id: Mapped[str] = fk("users.id", nullable=False)
    # vehicle | part | shop | profile | message | review | behavior
    target_type: Mapped[str] = mapped_column(String(10), index=True)
    target_id: Mapped[str] = mapped_column(String(32), index=True)
    reason: Mapped[str] = mapped_column(String(30))
    description: Mapped[str] = mapped_column(Text, default="")
    status: Mapped[str] = mapped_column(String(10), default="open", index=True)  # open | in_review | resolved | rejected
    resolution: Mapped[str] = mapped_column(Text, default="")
    handled_by_id: Mapped[str | None] = fk("users.id")
    handled_at = mapped_column(DateTime, nullable=True)
    created_at = created()


class VerificationRecord(Base):
    """Vérifications humaines (§18.1) — distinctes de l'analyse de cohérence par IA."""
    __tablename__ = "verification_records"
    id: Mapped[str] = pk("ver_")
    user_id: Mapped[str] = fk("users.id", nullable=False)
    shop_id: Mapped[str | None] = fk("shops.id")
    # phone | identity | professional_documents | shop
    verification_type: Mapped[str] = mapped_column(String(24))
    document_key: Mapped[str | None] = mapped_column(String(255), nullable=True)  # fichier privé
    note: Mapped[str] = mapped_column(String(255), default="")
    status: Mapped[str] = mapped_column(String(10), default="pending", index=True)  # pending | verified | rejected
    reviewed_by_id: Mapped[str | None] = fk("users.id")
    reviewed_at = mapped_column(DateTime, nullable=True)
    review_note: Mapped[str] = mapped_column(String(255), default="")
    created_at = created()


class Favorite(Base):
    __tablename__ = "favorites"
    __table_args__ = (UniqueConstraint("user_id", "target_type", "target_id", name="uq_favorite"),)
    id: Mapped[str] = pk("fav_")
    user_id: Mapped[str] = fk("users.id", nullable=False)
    target_type: Mapped[str] = mapped_column(String(10))  # vehicle | part | shop | profile
    target_id: Mapped[str] = mapped_column(String(32), index=True)
    snapshot: Mapped[dict] = mapped_column(JSON, default=dict)  # prix / disponibilité suivis (§23)
    created_at = created()


# =========================================================================== validation Y-GPU (§19, §29.11)
class EntityVersion(Base):
    __tablename__ = "entity_versions"
    __table_args__ = (UniqueConstraint("entity_type", "entity_id", "version_number", name="uq_entity_version"),)
    id: Mapped[str] = pk("evr_")
    entity_type: Mapped[str] = mapped_column(String(10))  # vehicle | part | shop | profile
    entity_id: Mapped[str] = mapped_column(String(32), index=True)
    version_number: Mapped[int] = mapped_column(Integer)
    snapshot: Mapped[dict] = mapped_column(JSON, default=dict)
    sensitive_change: Mapped[bool] = mapped_column(Boolean, default=True)
    created_by_id: Mapped[str | None] = fk("users.id")
    created_at = created()


class ValidationRequest(Base):
    __tablename__ = "validation_requests"
    id: Mapped[str] = pk("vrq_")
    request_id: Mapped[str] = mapped_column(String(40), unique=True)  # transmis à Y-GPU (idempotence)
    entity_type: Mapped[str] = mapped_column(String(10), index=True)
    entity_id: Mapped[str] = mapped_column(String(32), index=True)
    entity_version: Mapped[int] = mapped_column(Integer)
    owner_id: Mapped[str] = fk("users.id", nullable=False)
    operation: Mapped[str] = mapped_column(String(8), default="CREATE")  # CREATE | UPDATE
    # submitted | pending_gpu | analysis_completed | gpu_unavailable | dead_letter | stale | decided
    status: Mapped[str] = mapped_column(String(20), default="submitted", index=True)
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    next_attempt_at = mapped_column(DateTime, nullable=True, index=True)
    last_error: Mapped[str] = mapped_column(String(255), default="")
    engine: Mapped[str] = mapped_column(String(10), default="")  # ygpu | local
    # approved | rejected | review (décision métier de Y-Motors, §19.7)
    decision: Mapped[str] = mapped_column(String(10), default="")
    decision_reason: Mapped[str] = mapped_column(String(255), default="")
    decided_by_id: Mapped[str | None] = fk("users.id")  # administrateur, le cas échéant
    settings_version: Mapped[int] = mapped_column(Integer, default=0)
    submitted_at = created()
    completed_at = mapped_column(DateTime, nullable=True)
    decided_at = mapped_column(DateTime, nullable=True)


class ValidationResult(Base):
    __tablename__ = "validation_results"
    id: Mapped[str] = pk("vrs_")
    validation_request_id: Mapped[str] = fk("validation_requests.id", nullable=False)
    coherence_status: Mapped[str] = mapped_column(String(12))  # COHERENT | PARTIAL | INCOHERENT | UNKNOWN
    findings: Mapped[list] = mapped_column(JSON, default=list)
    confidence: Mapped[float] = mapped_column(Float, default=0)
    raw_result: Mapped[dict] = mapped_column(JSON, default=dict)
    model_version: Mapped[str] = mapped_column(String(60), default="")
    created_at = created()


# =========================================================================== assistant (§20, §29.12)
class AIConversation(Base):
    __tablename__ = "ai_conversations"
    id: Mapped[str] = pk("aic_")
    user_id: Mapped[str | None] = fk("users.id")
    session_reference: Mapped[str | None] = mapped_column(String(64), index=True, nullable=True)
    title: Mapped[str] = mapped_column(String(120), default="Nouvelle conversation")
    status: Mapped[str] = mapped_column(String(10), default="open")  # open | closed
    context: Mapped[dict] = mapped_column(JSON, default=dict)  # derniers critères compris
    model: Mapped[str] = mapped_column(String(60), default="")
    created_at = created()
    updated_at = updated()


class AIMessage(Base):
    __tablename__ = "ai_messages"
    id: Mapped[str] = pk("aim_")
    conversation_id: Mapped[str] = fk("ai_conversations.id", nullable=False)
    role: Mapped[str] = mapped_column(String(10))  # user | assistant | system
    content: Mapped[str] = mapped_column(Text)
    results: Mapped[dict] = mapped_column(JSON, default=dict)  # résultats réels fournis par Y-Motors
    engine: Mapped[str] = mapped_column(String(10), default="")
    created_at = created()


# =========================================================================== statistiques
class DailyStat(Base):
    __tablename__ = "daily_stats"
    __table_args__ = (UniqueConstraint("owner_id", "subject_id", "day", "metric", name="uq_daily_stat"),)
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    owner_id: Mapped[str] = mapped_column(String(32), index=True)  # professionnel concerné ou "platform"
    subject_id: Mapped[str] = mapped_column(String(32), default="")  # boutique / annonce / ""
    day = mapped_column(Date, nullable=False)
    metric: Mapped[str] = mapped_column(String(24))
    value: Mapped[int] = mapped_column(Integer, default=0)


class SearchLog(Base):
    """Recherches (sans identité) : produits les plus recherchés, conversion recherche → demande (§28)."""
    __tablename__ = "search_logs"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    domain: Mapped[str] = mapped_column(String(10), index=True)
    terms: Mapped[str] = mapped_column(String(160), default="")
    results: Mapped[int] = mapped_column(Integer, default=0)
    created_at = created()


# =========================================================================== comptabilité des professionnels
class BusinessEntry(Base):
    """Opérations de gestion déclarées par un professionnel (vente, achat, charge) : alimentent sa comptabilité."""
    __tablename__ = "business_entries"
    id: Mapped[str] = pk("bse_")
    number: Mapped[str] = mapped_column(String(24), unique=True)
    user_id: Mapped[str] = fk("users.id", nullable=False)
    scope_id: Mapped[str] = mapped_column(String(32), index=True)  # boutique ou "user:<id>"
    kind: Mapped[str] = mapped_column(String(12))  # sale | purchase | expense | collection | settlement
    category: Mapped[str] = mapped_column(String(24), default="")
    label: Mapped[str] = mapped_column(String(160))
    amount: Mapped[Decimal] = mapped_column(MONEY)
    method: Mapped[str] = mapped_column(String(14), default="cash")  # cash | wave | orange_money | bank | credit
    resource_type: Mapped[str] = mapped_column(String(10), default="")
    resource_id: Mapped[str] = mapped_column(String(32), default="")
    reference: Mapped[str | None] = mapped_column(String(100), unique=True, nullable=True)
    created_at = created()


# =========================================================================== gestion locale (readme_cons §5.1)
class LocalDevice(Base):
    __tablename__ = "local_devices"
    id: Mapped[str] = pk("dev_")
    user_id: Mapped[str] = fk("users.id", nullable=False)
    shop_id: Mapped[str | None] = fk("shops.id")
    name: Mapped[str] = mapped_column(String(80))
    token_hash: Mapped[str] = mapped_column(String(64), unique=True)
    status: Mapped[str] = mapped_column(String(10), default="active")  # active | revoked
    last_sync_at = mapped_column(DateTime, nullable=True)
    created_at = created()


class SyncBatch(Base):
    __tablename__ = "sync_batches"
    id: Mapped[str] = pk("syn_")
    device_id: Mapped[str] = fk("local_devices.id", nullable=False)
    batch_key: Mapped[str] = mapped_column(String(100), unique=True)
    received: Mapped[int] = mapped_column(Integer, default=0)
    applied: Mapped[int] = mapped_column(Integer, default=0)
    rejected: Mapped[list] = mapped_column(JSON, default=list)
    created_at = created()


class LocalOperation(Base):
    """Clé d'une opération locale déjà appliquée : un rejeu (même dans un autre lot) est sans effet."""
    __tablename__ = "local_operations"
    id: Mapped[str] = pk("lop_")
    key: Mapped[str] = mapped_column(String(100), unique=True)
    device_id: Mapped[str] = fk("local_devices.id", nullable=False)
    operation: Mapped[str] = mapped_column(String(30))
    created_at = created()


# =========================================================================== allocation GPU (readme_cons §5.1)
# Tables historiques de l'ancienne allocation GPU : la gestion des GPU relève désormais entièrement de Y-GPU
# (ordinateurs internes, application desktop). Conservées vides pour ne rien perdre ; plus aucun code ne les écrit.
class GpuAllocation(Base):
    __tablename__ = "gpu_allocations"
    id: Mapped[str] = pk("gpu_")
    user_id: Mapped[str] = fk("users.id", nullable=False)
    device_name: Mapped[str] = mapped_column(String(80))
    gpu_model: Mapped[str] = mapped_column(String(80), default="")
    vram_gb: Mapped[int] = mapped_column(Integer)
    hours_per_day: Mapped[int] = mapped_column(Integer)
    status: Mapped[str] = mapped_column(String(10), default="active")  # active | paused | revoked
    created_at = created()


class WalletEntry(Base):
    """Compte de rémunération GPU : registre de mouvements (solde = somme), distinct de la comptabilité métier."""
    __tablename__ = "wallet_entries"
    id: Mapped[str] = pk("wle_")
    user_id: Mapped[str] = fk("users.id", nullable=False)
    kind: Mapped[str] = mapped_column(String(20))
    amount: Mapped[Decimal] = mapped_column(MONEY)
    reference: Mapped[str] = mapped_column(String(80), unique=True)
    details: Mapped[dict] = mapped_column(JSON, default=dict)
    created_at = created()


class Withdrawal(Base):
    __tablename__ = "withdrawals"
    id: Mapped[str] = pk("wdr_")
    user_id: Mapped[str] = fk("users.id", nullable=False)
    amount: Mapped[Decimal] = mapped_column(MONEY)
    method: Mapped[str] = mapped_column(String(14))
    phone: Mapped[str] = mapped_column(String(30))
    status: Mapped[str] = mapped_column(String(12), default="requested", index=True)
    receipt_number: Mapped[str] = mapped_column(String(30), default="")
    note: Mapped[str] = mapped_column(String(255), default="")
    processed_by_id: Mapped[str | None] = fk("users.id")
    processed_at = mapped_column(DateTime, nullable=True)
    created_at = created()


class ApiRequestLog(Base):
    """Journal des appels entrants machine (webhooks, appareils locaux, Y-GPU). Aucun corps sensible."""
    __tablename__ = "api_request_logs"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    request_id: Mapped[str] = mapped_column(String(40), index=True)
    client: Mapped[str] = mapped_column(String(40), default="")
    method: Mapped[str] = mapped_column(String(8))
    path: Mapped[str] = mapped_column(String(160))
    status_code: Mapped[int] = mapped_column(Integer)
    duration_ms: Mapped[int] = mapped_column(Integer)
    created_at = created()


class ApiToken(Base):
    """Jeton d'accès à l'API REST /api/v1 (application mobile, intégrations) — révocable, haché."""
    __tablename__ = "api_tokens"
    id: Mapped[str] = pk("atk_")
    user_id: Mapped[str] = fk("users.id", nullable=False)
    name: Mapped[str] = mapped_column(String(80), default="")
    token_hash: Mapped[str] = mapped_column(String(64), unique=True)
    expires_at = mapped_column(DateTime, nullable=False)
    revoked_at = mapped_column(DateTime, nullable=True)
    last_used_at = mapped_column(DateTime, nullable=True)
    created_at = created()


# =========================================================================== transverses
class Counter(Base):
    __tablename__ = "document_counters"
    name: Mapped[str] = mapped_column(String(40), primary_key=True)
    value: Mapped[int] = mapped_column(Integer, default=0)


class Notification(Base):
    __tablename__ = "notifications"
    id: Mapped[str] = pk("ntf_")
    user_id: Mapped[str] = fk("users.id", nullable=False)
    category: Mapped[str] = mapped_column(String(16))
    title: Mapped[str] = mapped_column(String(200))
    body: Mapped[str] = mapped_column(Text, default="")
    link: Mapped[str] = mapped_column(String(255), default="")
    payload: Mapped[dict] = mapped_column(JSON, default=dict)
    dedup_key: Mapped[str | None] = mapped_column(String(120), unique=True, nullable=True)
    read_at = mapped_column(DateTime, nullable=True)
    created_at = created()


class MailQueue(Base):
    """Notifications email différées et réessayées (§21.3). Jamais de lien d'authentification ici :
    les liens de vérification et de réinitialisation sont envoyés immédiatement et jamais stockés en clair."""
    __tablename__ = "mail_queue"
    id: Mapped[str] = pk("mq_")
    to: Mapped[str] = mapped_column(String(160))
    subject: Mapped[str] = mapped_column(String(200))
    body: Mapped[str] = mapped_column(Text, default="")
    link: Mapped[str] = mapped_column(String(255), default="")
    status: Mapped[str] = mapped_column(String(8), default="pending", index=True)  # pending | sent | failed
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    next_attempt_at = mapped_column(DateTime, default=utcnow)
    last_error: Mapped[str] = mapped_column(String(255), default="")
    created_at = created()


class AuditLog(Base):
    """Journal d'audit (§5.4, §29.15) — jamais de secret ni de mot de passe."""
    __tablename__ = "audit_logs"
    id: Mapped[str] = pk("aud_")
    actor_type: Mapped[str] = mapped_column(String(12), default="user")
    actor_id: Mapped[str | None] = mapped_column(String(32), nullable=True, index=True)
    action: Mapped[str] = mapped_column(String(60), index=True)
    resource_type: Mapped[str] = mapped_column(String(30))
    resource_id: Mapped[str] = mapped_column(String(32), default="", index=True)
    before: Mapped[dict] = mapped_column(JSON, default=dict)
    after: Mapped[dict] = mapped_column(JSON, default=dict)
    reason: Mapped[str] = mapped_column(String(255), default="")
    correlation_id: Mapped[str] = mapped_column(String(40), default="")
    origin: Mapped[str] = mapped_column(String(80), default="")
    created_at = created()


class OutboxEvent(Base):
    """Transactional outbox : écrit dans la même transaction que l'opération métier."""
    __tablename__ = "outbox_events"
    seq: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    id: Mapped[str] = mapped_column(String(36), unique=True)
    event_type: Mapped[str] = mapped_column(String(60), index=True)
    entity_id: Mapped[str] = mapped_column(String(32), default="")
    correlation_id: Mapped[str] = mapped_column(String(64), default="")
    payload: Mapped[dict] = mapped_column(JSON, default=dict)
    occurred_at = created()


class JobRun(Base):
    __tablename__ = "job_runs"
    id: Mapped[str] = pk("job_")
    job: Mapped[str] = mapped_column(String(60))
    key: Mapped[str] = mapped_column(String(80), unique=True)
    status: Mapped[str] = mapped_column(String(10), default="running")
    details: Mapped[dict] = mapped_column(JSON, default=dict)
    started_at = created()
    finished_at = mapped_column(DateTime, nullable=True)


Index("ix_vehicles_pub", Vehicle.status, Vehicle.category, Vehicle.brand)
Index("ix_vehicles_owner_status", Vehicle.owner_user_id, Vehicle.status)
Index("ix_parts_pub", Part.status, Part.category, Part.brand)
Index("ix_parts_owner_status", Part.owner_user_id, Part.status)
Index("ix_shops_geo", Shop.lat, Shop.lng)
Index("ix_profiles_geo", Profile.lat, Profile.lng)
Index("ix_bookings_resource", Booking.resource_type, Booking.resource_id, Booking.status)
Index("ix_slots_resource", AvailabilitySlot.resource_type, AvailabilitySlot.resource_id)
Index("ix_messages_conv", Message.conversation_id, Message.sent_at)
Index("ix_usage_lookup", SubscriptionUsage.user_id, SubscriptionUsage.resource_type, SubscriptionUsage.usage_status)
Index("ix_reviews_target", Review.target_user_id, Review.status)
Index("ix_vreq_entity", ValidationRequest.entity_type, ValidationRequest.entity_id, ValidationRequest.entity_version)
