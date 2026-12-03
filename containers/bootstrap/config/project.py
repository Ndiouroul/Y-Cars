"""Schéma de bootstrap propre à Y-Motors.

Collections/graphes ArangoDB et topics Kafka alignés sur le README.
"""
from __future__ import annotations

from .schema import ArangoSchema, EdgeDefinition, GraphDefinition

# Laisser None tant qu'un alembic.ini réel n'est pas présent.
ALEMBIC_INI: str | None = None

ARANGO_SCHEMA = ArangoSchema(
    collections=(
        "users",
        "profiles",
        "shops",
        "vehicles",
        "parts",
        "service_requests",
        "conversations",
        "reviews",
    ),
    edge_collections=(
        "owns_shop",
        "owns_vehicle",
        "owns_part",
        "lists_in_shop",
        "compatible_with",
        "requested_by",
        "responded_by",
        "reviewed",
    ),
    graphs=(
        GraphDefinition(
            name="ymotors_marketplace",
            edges=(
                EdgeDefinition("owns_shop", ("users",), ("shops",)),
                EdgeDefinition("owns_vehicle", ("users",), ("vehicles",)),
                EdgeDefinition("owns_part", ("users",), ("parts",)),
                EdgeDefinition("lists_in_shop", ("shops",), ("vehicles", "parts")),
                EdgeDefinition("compatible_with", ("parts",), ("vehicles",)),
                EdgeDefinition("requested_by", ("users",), ("service_requests",)),
                EdgeDefinition("responded_by", ("users",), ("service_requests",)),
                EdgeDefinition("reviewed", ("users",), ("users", "shops", "vehicles", "parts")),
            ),
        ),
    ),
)

BUCKETS = ("y-motors-images", "y-motors-documents", "y-motors-qr")
TOPICS = (
    "vehicle.created",
    "vehicle.updated",
    "vehicle.validation.requested",
    "vehicle.validation.completed",
    "part.created",
    "part.updated",
    "booking.created",
    "booking.updated",
    "notification.created",
    "payment.completed",
)
