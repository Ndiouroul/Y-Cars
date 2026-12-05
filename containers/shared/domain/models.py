"""SQLAlchemy modèles de données pour Y-Motors.

Modèle relationnel principal (PostgreSQL). Les entités ArangoDB sont
définies séparément dans containers/bootstrap/config/project.py.
"""
from __future__ import annotations

from datetime import datetime
from enum import Enum as PyEnum

from sqlalchemy import (
    Boolean,
    Column,
    DateTime,
    Enum as SqlEnum,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import declarative_base, relationship

Base = declarative_base()


class RoleType(PyEnum):
    """Rôles professionnels définis par le README."""
    DEALER = "dealer"
    PARTS_SELLER = "parts_seller"
    DRIVER = "driver"
    MECHANIC = "mechanic"
    ADMIN = "admin"


class AccountStatus(PyEnum):
    """États de compte du cycle de vie."""
    CREATED = "created"
    EMAIL_PENDING = "email_pending"
    EMAIL_VERIFIED = "email_verified"
    PROFILE_INCOMPLETE = "profile_incomplete"
    ACTIVE = "active"
    SUSPENDED = "suspended"
    DEACTIVATED = "deactivated"


class VehicleStatus(PyEnum):
    """Statuts d'un véhicule (chapitre 9.6)."""
    BROUILLON = "BROUILLON"
    INCOMPLETE = "INCOMPLETE"
    PENDING_VALIDATION = "PENDING_VALIDATION"
    VALIDATION_FAILED = "VALIDATION_FAILED"
    APPROVED = "APPROVED"
    PUBLISHED = "PUBLISHED"
    RESERVED = "RESERVED"
    SOLD = "SOLD"
    RENTED = "RENTED"
    UNAVAILABLE = "UNAVAILABLE"
    SUSPENDED = "SUSPENDED"
    ARCHIVED = "ARCHIVED"


class BookingStatus(PyEnum):
    """États d'une réservation (chapitre 22.3)."""
    REQUESTED = "REQUESTED"
    PENDING_CONFIRMATION = "PENDING_CONFIRMATION"
    CONFIRMED = "CONFIRMED"
    IN_PROGRESS = "IN_PROGRESS"
    COMPLETED = "COMPLETED"
    CANCELLED = "CANCELLED"
    EXPIRED = "EXPIRED"
    REJECTED = "REJECTED"


class User(Base):
    """Compte utilisateur principal."""

    __tablename__ = "users"

    id = Column(Integer, primary_key=True)
    email = Column(String(255), unique=True, nullable=False, index=True)
    username = Column(String(191), unique=True, nullable=False, index=True)
    password_hash = Column(Text, nullable=False)
    role = Column(SqlEnum(RoleType, native_enum=False), nullable=False, default=RoleType.DEALER)
    email_verified_at = Column(DateTime(timezone=True), nullable=True)
    account_status = Column(
        SqlEnum(AccountStatus, native_enum=False),
        nullable=False,
        default=AccountStatus.CREATED,
    )
    created_at = Column(DateTime(timezone=True), default=datetime.utcnow, nullable=False)
    updated_at = Column(
        DateTime(timezone=True), default=datetime.utcnow, onupdate=datetime.utcnow, nullable=False
    )

    profile = relationship("UserProfile", uselist=False, back_populates="user")
    vehicles = relationship("Vehicle", back_populates="owner")
    parts = relationship("Part", back_populates="owner")
    shops = relationship("Shop", back_populates="owner")
    subscriptions = relationship("Subscription", back_populates="user")
    messages = relationship("Message", back_populates="sender", foreign_keys="Message.sender_id")
    # evaluations_received removed: Evaluation.target_profile links to UserProfile, not User
    evaluations_sent = relationship("Evaluation", back_populates="author")
    notes = relationship("Note", back_populates="author")
    bookings_as_client = relationship("Booking", back_populates="client", foreign_keys="Booking.client_id")
    bookings_as_concessionnaire = relationship("Booking", back_populates="concessionnaire", foreign_keys="Booking.concessionnaire_id")
    conversation_links = relationship("ConversationParticipant", back_populates="user", cascade="all, delete-orphan")

    def __repr__(self) -> str:
        return f"<User {self.username} ({self.role})>"


class UserProfile(Base):
    """Profil utilisateur complet selon le rôle."""

    __tablename__ = "user_profiles"

    id = Column(Integer, primary_key=True)
    user_id = Column(Integer, ForeignKey("users.id"), unique=True, nullable=False)

    first_name = Column(String(150), nullable=True)
    last_name = Column(String(150), nullable=True)
    profile_photo_id = Column(Integer, ForeignKey("media_files.id"), nullable=True)
    phone = Column(String(64), nullable=True)
    address = Column(Text, nullable=True)
    city = Column(String(150), nullable=True)
    region = Column(String(150), nullable=True)
    country = Column(String(150), nullable=True)
    latitude = Column(Float, nullable=True)
    longitude = Column(Float, nullable=True)
    profile_completion = Column(Integer, nullable=False, default=0)  # alias README
    completion_rate = Column(Integer, nullable=False, default=0)
    profile_photo = Column(String(500), nullable=True)

    role_specific_data = Column(Text, nullable=True)  # JSON

    user = relationship("User", back_populates="profile")
    experiences = relationship("UserExperience", back_populates="profile", cascade="all, delete-orphan")
    formations = relationship("UserFormation", back_populates="profile", cascade="all, delete-orphan")
    evaluations = relationship("Evaluation", back_populates="target_profile")

    __table_args__ = (
        Index("ix_user_profiles_user_id", "user_id"),
    )

    def __repr__(self) -> str:
        return f"<UserProfile user_id={self.user_id}>"


class UserExperience(Base):
    """Expérience professionnelle dans le profil."""

    __tablename__ = "user_experiences"

    id = Column(Integer, primary_key=True)
    profile_id = Column(Integer, ForeignKey("user_profiles.id"), nullable=False)
    start_date = Column(DateTime(timezone=True), nullable=False)
    end_date = Column(DateTime(timezone=True), nullable=True)
    employer_name = Column(String(255), nullable=True)
    employer_phone = Column(String(64), nullable=True)
    position = Column(String(255), nullable=True)
    supervisor = Column(String(255), nullable=True)
    departure_reason = Column(Text, nullable=True)
    description = Column(Text, nullable=True)
    created_at = Column(DateTime(timezone=True), default=datetime.utcnow, nullable=False)

    __table_args__ = (
        Index("ix_user_experiences_profile_id", "profile_id"),
    )

    profile = relationship("UserProfile", back_populates="experiences")

    def __repr__(self) -> str:
        return f"<UserExperience profile_id={self.profile_id} pos={self.position}>"


class UserFormation(Base):
    """Formation dans le profil."""

    __tablename__ = "user_formations"

    id = Column(Integer, primary_key=True)
    profile_id = Column(Integer, ForeignKey("user_profiles.id"), nullable=False)
    title = Column(String(255), nullable=False)
    start_date = Column(DateTime(timezone=True), nullable=False)
    end_date = Column(DateTime(timezone=True), nullable=True)
    description = Column(Text, nullable=True)
    level = Column(String(100), nullable=True)
    created_at = Column(DateTime(timezone=True), default=datetime.utcnow, nullable=False)

    __table_args__ = (
        Index("ix_user_formations_profile_id", "profile_id"),
    )

    profile = relationship("UserProfile", back_populates="formations")

    def __repr__(self) -> str:
        return f"<UserFormation profile_id={self.profile_id} title={self.title}>"


# --- Véhicules ---


class Vehicle(Base):
    """Fiche véhicule telle que définie au chapitre 9 du README."""

    __tablename__ = "vehicles"

    id = Column(Integer, primary_key=True)
    owner_id = Column(Integer, ForeignKey("users.id"), nullable=False)
    shop_id = Column(Integer, ForeignKey("shops.id"), nullable=True)
    version = Column(Integer, nullable=False, default=1)

    # Formulaire 1 : informations générales
    vehicle_type = Column(String(100), nullable=False)
    brand = Column(String(100), nullable=False)
    model = Column(String(100), nullable=False)
    version_or_trim = Column(String(100), nullable=True)
    year_of_manufacture = Column(Integer, nullable=True)
    year_of_first_registration = Column(Integer, nullable=True)
    color = Column(String(50), nullable=True)
    body_type = Column(String(100), nullable=True)
    number_of_doors = Column(Integer, nullable=True)
    number_of_seats = Column(Integer, nullable=True)
    commercial_description = Column(Text, nullable=False)
    sale_mode = Column(String(20), nullable=False)  # "vente" ou "location"
    price = Column(Float, nullable=False)

    # Formulaire 2 : caractéristiques techniques
    motorization = Column(String(100), nullable=True)
    fuel_type = Column(String(50), nullable=True)
    displacement = Column(String(50), nullable=True)
    power = Column(String(50), nullable=True)
    transmission = Column(String(50), nullable=True)
    gearbox = Column(String(50), nullable=True)
    traction_type = Column(String(50), nullable=True)
    number_of_cylinders = Column(Integer, nullable=True)
    consumption = Column(Float, nullable=True)
    special_features = Column(Text, nullable=True)

    # État
    status = Column(SqlEnum(VehicleStatus, native_enum=False), nullable=False, default=VehicleStatus.BROUILLON)

    created_at = Column(DateTime(timezone=True), default=datetime.utcnow, nullable=False)
    updated_at = Column(
        DateTime(timezone=True), default=datetime.utcnow, onupdate=datetime.utcnow, nullable=False
    )

    owner = relationship("User", back_populates="vehicles")
    shop = relationship("Shop", back_populates="vehicles")
    photos = relationship("VehiclePhoto", back_populates="vehicle", cascade="all, delete-orphan")
    compatibilities = relationship("VehicleCompatibility", back_populates="vehicle", cascade="all, delete-orphan")
    bookings = relationship("Booking", back_populates="vehicle")

    __table_args__ = (
        Index("ix_vehicles_owner_id", "owner_id"),
        Index("ix_vehicles_status", "status"),
    )

    def __repr__(self) -> str:
        return f"<Vehicle id={self.id} {self.brand} {self.model} ({self.status})>"


class VehiclePhoto(Base):
    """Photo associée à un véhicule."""

    __tablename__ = "vehicle_photos"

    id = Column(Integer, primary_key=True)
    vehicle_id = Column(Integer, ForeignKey("vehicles.id"), nullable=False)
    url = Column(String(500), nullable=False)
    is_primary = Column(Boolean, nullable=False, default=False)
    display_order = Column(Integer, nullable=False, default=0)
    created_at = Column(DateTime(timezone=True), default=datetime.utcnow, nullable=False)

    __table_args__ = (
        Index("ix_vehicle_photos_vehicle_id", "vehicle_id"),
    )

    vehicle = relationship("Vehicle", back_populates="photos")

    def __repr__(self) -> str:
        return f"<VehiclePhoto vehicle_id={self.vehicle_id} primary={self.is_primary}>"


class VehicleCompatibility(Base):
    """Compatibilité véhicule pour pièces (chapitre 10.2)."""

    __tablename__ = "vehicle_compatibilities"

    id = Column(Integer, primary_key=True)
    vehicle_id = Column(Integer, ForeignKey("vehicles.id"), nullable=False)
    compatible_brand = Column(String(100), nullable=True)
    compatible_model = Column(String(100), nullable=True)
    compatible_year_start = Column(Integer, nullable=True)
    compatible_year_end = Column(Integer, nullable=True)
    motorization_filter = Column(String(100), nullable=True)
    created_at = Column(DateTime(timezone=True), default=datetime.utcnow, nullable=False)

    __table_args__ = (
        Index("ix_vehicle_compatibilities_vehicle_id", "vehicle_id"),
    )

    vehicle = relationship("Vehicle", back_populates="compatibilities")

    def __repr__(self) -> str:
        return f"<VehicleCompatibility vehicle_id={self.vehicle_id} brand={self.compatible_brand}>"


# --- Pièces détachées ---


class Part(Base):
    """Fiche pièce détachée telle que définie au chapitre 10."""

    __tablename__ = "parts"

    id = Column(Integer, primary_key=True)
    owner_id = Column(Integer, ForeignKey("users.id"), nullable=False)
    version = Column(Integer, nullable=False, default=1)

    name = Column(String(255), nullable=False)
    category = Column(String(100), nullable=False)
    part_type = Column(String(100), nullable=True)
    brand = Column(String(100), nullable=True)
    description = Column(Text, nullable=True)
    manufacturer_reference = Column(String(255), nullable=True)
    condition = Column(String(20), nullable=False)  # "neuf" ou "occasion"
    price = Column(Float, nullable=False)
    availability = Column(String(20), nullable=True)
    quantity = Column(Integer, nullable=False, default=1)
    status = Column(String(50), nullable=False, default="DRAFT")

    compatible_vehicles_json = Column(Text, nullable=True)

    photos = relationship("PartPhoto", back_populates="part", cascade="all, delete-orphan")
    shop_associations = relationship("PartShopAssociation", back_populates="part", cascade="all, delete-orphan")

    created_at = Column(DateTime(timezone=True), default=datetime.utcnow, nullable=False)
    updated_at = Column(
        DateTime(timezone=True), default=datetime.utcnow, onupdate=datetime.utcnow, nullable=False
    )

    owner = relationship("User", back_populates="parts")

    __table_args__ = (
        Index("ix_parts_owner_id", "owner_id"),
        Index("ix_parts_name", "name"),
    )

    def __repr__(self) -> str:
        return f"<Part id={self.id} {self.name} ({self.condition})>"


class PartPhoto(Base):
    """Photo associée à une pièce (max 5)."""

    __tablename__ = "part_photos"

    id = Column(Integer, primary_key=True)
    part_id = Column(Integer, ForeignKey("parts.id"), nullable=False)
    url = Column(String(500), nullable=False)
    is_primary = Column(Boolean, nullable=False, default=False)
    display_order = Column(Integer, nullable=False, default=0)
    created_at = Column(DateTime(timezone=True), default=datetime.utcnow, nullable=False)

    __table_args__ = (
        Index("ix_part_photos_part_id", "part_id"),
    )

    part = relationship("Part", back_populates="photos")

    def __repr__(self) -> str:
        return f"<PartPhoto part_id={self.part_id} primary={self.is_primary}>"


class PartShopAssociation(Base):
    """Association pièce-boutique (chapitre 10.4 et 8.5)."""

    __tablename__ = "part_shop_associations"

    id = Column(Integer, primary_key=True)
    part_id = Column(Integer, ForeignKey("parts.id"), nullable=False)
    shop_id = Column(Integer, ForeignKey("shops.id"), nullable=False)
    price_at_shop = Column(Float, nullable=True)
    stock_at_shop = Column(Integer, nullable=True)
    last_updated = Column(DateTime(timezone=True), default=datetime.utcnow, nullable=False)

    __table_args__ = (
        Index("ix_part_shop_associations_part_id", "part_id"),
        Index("ix_part_shop_associations_shop_id", "shop_id"),
        UniqueConstraint("part_id", "shop_id", name="uq_part_shop_unique"),
    )

    part = relationship("Part", back_populates="shop_associations")
    shop = relationship("Shop", back_populates="part_associations")

    def __repr__(self) -> str:
        return f"<PartShopAssociation part={self.part_id} shop={self.shop_id}>"


# --- Boutiques ---


class Shop(Base):
    """Boutique professionnelle (concessionnaire ou vendeur pièces)."""

    __tablename__ = "shops"

    id = Column(Integer, primary_key=True)
    owner_id = Column(Integer, ForeignKey("users.id"), nullable=False)
    name = Column(String(255), nullable=False)
    description = Column(Text, nullable=True)
    address = Column(Text, nullable=True)
    city = Column(String(150), nullable=True)
    region = Column(String(150), nullable=True)
    country = Column(String(150), nullable=True)
    phone_contact = Column(String(64), nullable=True)
    coordinates = Column(Text, nullable=True)
    opening_hours = Column(Text, nullable=True)
    status = Column(String(50), nullable=False, default="active")
    created_at = Column(DateTime(timezone=True), default=datetime.utcnow, nullable=False)
    updated_at = Column(
        DateTime(timezone=True), default=datetime.utcnow, onupdate=datetime.utcnow, nullable=False
    )

    owner = relationship("User", back_populates="shops")
    part_associations = relationship("PartShopAssociation", back_populates="shop", cascade="all, delete-orphan")
    vehicles = relationship("Vehicle", back_populates="shop", cascade="all, delete-orphan")

    __table_args__ = (
        Index("ix_shops_owner_id", "owner_id"),
    )

    def __repr__(self) -> str:
        return f"<Shop id={self.id} name={self.name}>"


# --- Forfaits / Abonnements ---


class Subscription(Base):
    """Abonnement forfaitaire telle que définie au chapitre 11."""

    __tablename__ = "subscriptions"

    id = Column(Integer, primary_key=True)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=False)
    package_type = Column(String(50), nullable=False)  # "concessionnaire" ou "pieces_seller"
    tier = Column(String(50), nullable=False)  # Classic, Extra, Supérieur, Premium, Diamond, Elite
    start_date = Column(DateTime(timezone=True), nullable=False)
    end_date = Column(DateTime(timezone=True), nullable=True)
    status = Column(String(20), nullable=False, default="active")
    quota_total = Column(Integer, nullable=False)
    quota_used = Column(Integer, nullable=False, default=0)
    quota_remaining = Column(Integer, nullable=False, default=0)
    shops_allowed = Column(Integer, nullable=False)
    created_at = Column(DateTime(timezone=True), default=datetime.utcnow, nullable=False)
    updated_at = Column(
        DateTime(timezone=True), default=datetime.utcnow, onupdate=datetime.utcnow, nullable=False
    )

    user = relationship("User", back_populates="subscriptions")

    __table_args__ = (
        Index("ix_subscriptions_user_id", "user_id"),
    )

    def __repr__(self) -> str:
        return f"<Subscription user_id={self.user_id} tier={self.tier}>"


# --- Messages / Messagerie ---


class Conversation(Base):
    """Conversation de messagerie interne."""

    __tablename__ = "conversations"

    id = Column(Integer, primary_key=True)
    context_type = Column(String(50), nullable=True)  # vehicle, part, shop, profile, booking, etc.
    context_id = Column(Integer, nullable=True)
    created_at = Column(DateTime(timezone=True), default=datetime.utcnow, nullable=False)
    updated_at = Column(
        DateTime(timezone=True), default=datetime.utcnow, onupdate=datetime.utcnow, nullable=False
    )

    participant_links = relationship("ConversationParticipant", back_populates="conversation", cascade="all, delete-orphan")
    messages = relationship("Message", back_populates="conversation", cascade="all, delete-orphan")

    __table_args__ = (
        Index("ix_conversations_context", "context_type", "context_id"),
    )

    def __repr__(self) -> str:
        return f"<Conversation id={self.id} ctx={self.context_type}>"


class ConversationParticipant(Base):
    """Participant à une conversation (table d'association many-to-many)."""

    __tablename__ = "conversation_participants"

    id = Column(Integer, primary_key=True)
    conversation_id = Column(Integer, ForeignKey("conversations.id"), nullable=False)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=False)
    role_in_conversation = Column(String(50), nullable=True)
    created_at = Column(DateTime(timezone=True), default=datetime.utcnow, nullable=False)

    __table_args__ = (
        UniqueConstraint("conversation_id", "user_id", name="uq_conv_participant"),
        Index("ix_conversation_participants_conversation_id", "conversation_id"),
    )

    conversation = relationship("Conversation", back_populates="participant_links")
    user = relationship("User", back_populates="conversation_links")

    def __repr__(self) -> str:
        return f"<ConversationParticipant conv={self.conversation_id} user={self.user_id}>"


class Message(Base):
    """Message de la messagerie interne (chapitre 16)."""

    __tablename__ = "messages"

    id = Column(Integer, primary_key=True)
    conversation_id = Column(Integer, ForeignKey("conversations.id"), nullable=False)
    sender_id = Column(Integer, ForeignKey("users.id"), nullable=False)
    recipient_id = Column(Integer, ForeignKey("users.id"), nullable=True)
    content = Column(Text, nullable=False)
    message_type = Column(String(50), nullable=True)  # text, image, system, etc.
    created_at = Column(DateTime(timezone=True), default=datetime.utcnow, nullable=False)
    read_by_recipient = Column(Boolean, nullable=False, default=False)

    __table_args__ = (
        Index("ix_messages_conversation_id", "conversation_id"),
        Index("ix_messages_sender_id", "sender_id"),
    )

    conversation = relationship("Conversation", back_populates="messages")
    sender = relationship("User", back_populates="messages", foreign_keys=[sender_id])

    def __repr__(self) -> str:
        return f"<Message id={self.id} conv={self.conversation_id}>"


# --- Évaluations / Réputation ---


class Evaluation(Base):
    """Évaluation d'un professionnel (chapitre 18)."""

    __tablename__ = "evaluations"

    id = Column(Integer, primary_key=True)
    author_id = Column(Integer, ForeignKey("users.id"), nullable=False)
    target_profile_id = Column(Integer, ForeignKey("user_profiles.id"), nullable=False)
    context_type = Column(String(50), nullable=False)
    rating = Column(Integer, nullable=False)
    title = Column(String(255), nullable=True)
    comment = Column(Text, nullable=True)
    context_vehicle_id = Column(Integer, ForeignKey("vehicles.id"), nullable=True)
    context_part_id = Column(Integer, ForeignKey("parts.id"), nullable=True)
    context_shop_id = Column(Integer, ForeignKey("shops.id"), nullable=True)
    created_at = Column(DateTime(timezone=True), default=datetime.utcnow, nullable=False)

    __table_args__ = (
        Index("ix_evaluations_target_profile", "target_profile_id"),
        Index("ix_evaluations_author", "author_id"),
    )

    author = relationship("User", back_populates="evaluations_sent")
    target_profile = relationship("UserProfile", back_populates="evaluations")

    def __repr__(self) -> str:
        return f"<Evaluation target={self.target_profile_id} rating={self.rating}>"


# --- Réservations / Transactions ---


class Booking(Base):
    """Réservation de véhicule (chapitre 22)."""

    __tablename__ = "bookings"

    id = Column(Integer, primary_key=True)
    vehicle_id = Column(Integer, ForeignKey("vehicles.id"), nullable=False)
    client_id = Column(Integer, ForeignKey("users.id"), nullable=False)
    concessionnaire_id = Column(Integer, ForeignKey("users.id"), nullable=False)
    status = Column(SqlEnum(BookingStatus, native_enum=False), nullable=False, default=BookingStatus.REQUESTED)
    start_date = Column(DateTime(timezone=True), nullable=False)
    end_date = Column(DateTime(timezone=True), nullable=False)
    price = Column(Float, nullable=False)
    created_at = Column(DateTime(timezone=True), default=datetime.utcnow, nullable=False)
    updated_at = Column(
        DateTime(timezone=True), default=datetime.utcnow, onupdate=datetime.utcnow, nullable=False
    )

    vehicle = relationship("Vehicle", back_populates="bookings")
    client = relationship("User", foreign_keys=[client_id], back_populates="bookings_as_client")
    concessionnaire = relationship(
        "User", foreign_keys=[concessionnaire_id], back_populates="bookings_as_concessionnaire"
    )

    __table_args__ = (
        Index("ix_bookings_vehicle_id", "vehicle_id"),
        Index("ix_bookings_status", "status"),
    )

    def __repr__(self) -> str:
        return f"<Booking id={self.id} vehicle={self.vehicle_id} status={self.status}>"


# --- Notes / Signalements (chapitre 18.4) ---


class Note(Base):
    """Note ou signalement (chapitre 18.4)."""

    __tablename__ = "notes"

    id = Column(Integer, primary_key=True)
    author_id = Column(Integer, ForeignKey("users.id"), nullable=False)
    target_type = Column(String(50), nullable=False)  # vehicle, part, shop, profile, booking
    target_id = Column(Integer, nullable=True)
    content = Column(Text, nullable=False)
    created_at = Column(DateTime(timezone=True), default=datetime.utcnow, nullable=False)

    __table_args__ = (
        Index("ix_notes_author", "author_id"),
    )

    author = relationship("User", back_populates="notes")

    def __repr__(self) -> str:
        return f"<Note id={self.id} target={self.target_type}>"


# --- Tokens & sessions (chapitre 6) ---


class EmailVerificationToken(Base):
    __tablename__ = "email_verification_tokens"

    id = Column(Integer, primary_key=True)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=False)
    token_hash = Column(String(255), nullable=False, unique=True)
    expires_at = Column(DateTime(timezone=True), nullable=False)
    used_at = Column(DateTime(timezone=True), nullable=True)


class UserSession(Base):
    __tablename__ = "user_sessions"

    id = Column(Integer, primary_key=True)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=False)
    session_token_hash = Column(String(255), nullable=False, unique=True)
    expires_at = Column(DateTime(timezone=True), nullable=False)
    revoked_at = Column(DateTime(timezone=True), nullable=True)


# --- Disponibilités (chapitre 14) ---


class AvailabilitySlot(Base):
    __tablename__ = "availability_slots"

    id = Column(Integer, primary_key=True)
    owner_user_id = Column(Integer, ForeignKey("users.id"), nullable=False)
    resource_type = Column(String(50), nullable=False)  # vehicle, part, driver, mechanic
    resource_id = Column(Integer, nullable=True)
    start_at = Column(DateTime(timezone=True), nullable=False)
    end_at = Column(DateTime(timezone=True), nullable=False)
    availability_status = Column(String(50), nullable=False, default="available")


# --- Demandes, réponses, devis (chapitres 15 & 25) ---


class ServiceRequest(Base):
    __tablename__ = "service_requests"

    id = Column(Integer, primary_key=True)
    customer_id = Column(Integer, ForeignKey("users.id"), nullable=False)
    service_type = Column(String(50), nullable=False)
    description = Column(Text, nullable=False)
    location = Column(Text, nullable=True)
    start_at = Column(DateTime(timezone=True), nullable=True)
    end_at = Column(DateTime(timezone=True), nullable=True)
    budget_min = Column(Float, nullable=True)
    budget_max = Column(Float, nullable=True)
    status = Column(String(50), nullable=False, default="CREATED")
    created_at = Column(DateTime(timezone=True), default=datetime.utcnow, nullable=False)


class ServiceRequestResponse(Base):
    __tablename__ = "service_request_responses"

    id = Column(Integer, primary_key=True)
    request_id = Column(Integer, ForeignKey("service_requests.id"), nullable=False)
    provider_id = Column(Integer, ForeignKey("users.id"), nullable=False)
    response_text = Column(Text, nullable=True)
    proposed_price = Column(Float, nullable=True)
    currency = Column(String(10), nullable=True, default="XOF")
    status = Column(String(50), nullable=False, default="SENT")
    created_at = Column(DateTime(timezone=True), default=datetime.utcnow, nullable=False)


class Quotation(Base):
    __tablename__ = "quotations"

    id = Column(Integer, primary_key=True)
    request_id = Column(Integer, ForeignKey("service_requests.id"), nullable=False)
    provider_id = Column(Integer, ForeignKey("users.id"), nullable=False)
    amount = Column(Float, nullable=False)
    currency = Column(String(10), nullable=True, default="XOF")
    description = Column(Text, nullable=True)
    valid_until = Column(DateTime(timezone=True), nullable=True)
    status = Column(String(50), nullable=False, default="DRAFT")


# --- Confiance / réputation (chapitre 18) ---


class Review(Base):
    __tablename__ = "reviews"

    id = Column(Integer, primary_key=True)
    author_id = Column(Integer, ForeignKey("users.id"), nullable=False)
    target_user_id = Column(Integer, ForeignKey("users.id"), nullable=False)
    service_type = Column(String(50), nullable=True)
    context_id = Column(Integer, nullable=True)
    rating = Column(Integer, nullable=False)
    comment = Column(Text, nullable=True)
    verification_status = Column(String(50), nullable=True)
    created_at = Column(DateTime(timezone=True), default=datetime.utcnow, nullable=False)


class Report(Base):
    __tablename__ = "reports"

    id = Column(Integer, primary_key=True)
    reporter_id = Column(Integer, ForeignKey("users.id"), nullable=False)
    target_type = Column(String(50), nullable=False)
    target_id = Column(Integer, nullable=True)
    reason = Column(String(255), nullable=False)
    description = Column(Text, nullable=True)
    status = Column(String(50), nullable=False, default="OPEN")
    created_at = Column(DateTime(timezone=True), default=datetime.utcnow, nullable=False)


class VerificationRecord(Base):
    __tablename__ = "verification_records"

    id = Column(Integer, primary_key=True)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=False)
    verification_type = Column(String(50), nullable=False)
    document_reference = Column(String(500), nullable=True)
    verification_status = Column(String(50), nullable=False, default="PENDING")
    reviewed_by = Column(Integer, ForeignKey("users.id"), nullable=True)
    reviewed_at = Column(DateTime(timezone=True), nullable=True)


# --- Validation Y-GPU (chapitre 19) ---


class ValidationRequest(Base):
    __tablename__ = "validation_requests"

    id = Column(Integer, primary_key=True)
    entity_type = Column(String(50), nullable=False)
    entity_id = Column(Integer, nullable=False)
    entity_version = Column(Integer, nullable=False, default=1)
    request_id = Column(String(100), nullable=False, unique=True)
    payload_reference = Column(String(500), nullable=True)
    status = Column(String(50), nullable=False, default="PENDING_GPU_VALIDATION")
    submitted_at = Column(DateTime(timezone=True), default=datetime.utcnow, nullable=False)
    completed_at = Column(DateTime(timezone=True), nullable=True)


class ValidationResult(Base):
    __tablename__ = "validation_results"

    id = Column(Integer, primary_key=True)
    validation_request_id = Column(Integer, ForeignKey("validation_requests.id"), nullable=False)
    coherence_status = Column(String(50), nullable=True)
    findings = Column(Text, nullable=True)  # JSON
    confidence = Column(Float, nullable=True)
    raw_result = Column(Text, nullable=True)  # JSON
    model_version = Column(String(100), nullable=True)
    created_at = Column(DateTime(timezone=True), default=datetime.utcnow, nullable=False)


class EntityVersion(Base):
    __tablename__ = "entity_versions"

    id = Column(Integer, primary_key=True)
    entity_type = Column(String(50), nullable=False)
    entity_id = Column(Integer, nullable=False)
    version_number = Column(Integer, nullable=False)
    snapshot_reference = Column(String(500), nullable=True)
    created_at = Column(DateTime(timezone=True), default=datetime.utcnow, nullable=False)
    created_by = Column(Integer, ForeignKey("users.id"), nullable=True)


# --- Assistant IA (chapitre 20) ---


class AIConversation(Base):
    __tablename__ = "ai_conversations"

    id = Column(Integer, primary_key=True)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=True)
    session_reference = Column(String(255), nullable=True)
    created_at = Column(DateTime(timezone=True), default=datetime.utcnow, nullable=False)
    updated_at = Column(DateTime(timezone=True), default=datetime.utcnow, onupdate=datetime.utcnow, nullable=False)


class AIMessage(Base):
    __tablename__ = "ai_messages"

    id = Column(Integer, primary_key=True)
    conversation_id = Column(Integer, ForeignKey("ai_conversations.id"), nullable=False)
    role = Column(String(20), nullable=False)  # user, assistant, system
    content = Column(Text, nullable=False)
    created_at = Column(DateTime(timezone=True), default=datetime.utcnow, nullable=False)


# --- Notifications (chapitre 21) ---


class Notification(Base):
    __tablename__ = "notifications"

    id = Column(Integer, primary_key=True)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=False)
    type = Column(String(100), nullable=False)
    title = Column(String(255), nullable=False)
    content = Column(Text, nullable=True)
    payload = Column(Text, nullable=True)  # JSON
    read_at = Column(DateTime(timezone=True), nullable=True)
    created_at = Column(DateTime(timezone=True), default=datetime.utcnow, nullable=False)


# --- Fichiers (chapitre 29.14) ---


class MediaFile(Base):
    __tablename__ = "media_files"

    id = Column(Integer, primary_key=True)
    owner_id = Column(Integer, ForeignKey("users.id"), nullable=True)
    storage_key = Column(String(500), nullable=False, unique=True)
    original_filename = Column(String(255), nullable=True)
    mime_type = Column(String(100), nullable=True)
    size = Column(Integer, nullable=True)
    checksum = Column(String(128), nullable=True)
    created_at = Column(DateTime(timezone=True), default=datetime.utcnow, nullable=False)


# --- Audit (chapitre 29.15) ---


class AuditLog(Base):
    __tablename__ = "audit_logs"

    id = Column(Integer, primary_key=True)
    actor_id = Column(Integer, ForeignKey("users.id"), nullable=True)
    action = Column(String(100), nullable=False)
    entity_type = Column(String(100), nullable=False)
    entity_id = Column(Integer, nullable=True)
    before_data = Column(Text, nullable=True)  # JSON
    after_data = Column(Text, nullable=True)  # JSON
    ip_address = Column(String(64), nullable=True)
    created_at = Column(DateTime(timezone=True), default=datetime.utcnow, nullable=False)
