"""Relations Y-Motors projetées dans ArangoDB (pile de données Cons : PostgreSQL + ArangoDB + SeaweedFS).

PostgreSQL reste la source de vérité ; ArangoDB reçoit une **projection des relations** entre entités, réconciliée
par le worker (socle.graph). Elle peut être reconstruite à tout moment (`rebuild`). Seuls des identifiants et des
attributs non sensibles sont copiés : jamais d'e-mail, de téléphone, de nom de personne, de secret ni de montant
de paiement.
"""
from ..db import Session
from ..models import (
    Booking, Part, PartShop, Quotation, Review, ServiceRequest,
    ServiceResponse, Shop, Subscription, User, Vehicle, VehicleShop)
from ..socle import graph as g
from ..socle.graph import Edge as E, Vertex as V

GRAPH = "ymotors"

VERTICES = [
    V("users", User, ('role', 'state')),
    V("shops", Shop, ('kind', 'slug', 'name', 'city', 'region', 'status')),
    V("vehicles", Vehicle, ('category', 'brand', 'model', 'manufacture_year', 'commercial_mode', 'status')),
    V("parts", Part, ('name', 'category', 'brand', 'status')),
    V("service_requests", ServiceRequest, ('number', 'service_type', 'city', 'status')),
    V("quotations", Quotation, ('number', 'status')),
    V("bookings", Booking, ('number', 'resource_type', 'status')),
    V("subscriptions", Subscription, ('status', 'start_date', 'end_date')),
]

EDGES = [
    E("owns_shop", Shop, "users", "owner_user_id", "shops", "id", ()),
    E("owns_vehicle", Vehicle, "users", "owner_user_id", "vehicles", "id", ()),
    E("owns_part", Part, "users", "owner_user_id", "parts", "id", ()),
    E("vehicle_in_shop", VehicleShop, "vehicles", "vehicle_id", "shops", "shop_id", ('availability_status',)),
    E("part_in_shop", PartShop, "parts", "part_id", "shops", "shop_id", ('availability_status',)),
    E("requested", ServiceRequest, "users", "customer_id", "service_requests", "id", ()),
    E("accepted_by", ServiceRequest, "service_requests", "id", "users", "accepted_provider_id", ()),
    E("responds", ServiceResponse, "users", "provider_id", "service_requests", "request_id", ('status',)),
    E("quotes", Quotation, "quotations", "id", "service_requests", "request_id", ()),
    E("quoted_by", Quotation, "quotations", "id", "users", "provider_id", ()),
    E("books", Booking, "users", "customer_id", "bookings", "id", ()),
    E("booked_with", Booking, "bookings", "id", "users", "provider_id", ()),
    E("booked_at", Booking, "bookings", "id", "shops", "shop_id", ()),
    E("reviews", Review, "users", "author_id", "users", "target_user_id", ('rating', 'status')),
    E("subscribed", Subscription, "users", "user_id", "subscriptions", "id", ()),
]


def sync():
    return g.scheduled(Session, GRAPH, VERTICES, EDGES)


def rebuild():
    return g.rebuild(Session, GRAPH, VERTICES, EDGES)


def stats():
    return g.stats(VERTICES, EDGES)


def neighbors(collection, key, depth=1):
    return g.neighbors(GRAPH, f"{collection}/{g.key(key)}", depth)


def export(dest_dir):
    return g.export(dest_dir, VERTICES, EDGES)
