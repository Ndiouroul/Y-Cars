"""Schéma de bootstrap propre à y-cars (reconstruction).

⚠️  Hypothèse : noms de collections, arêtes et topics déduits du domaine.
À confirmer avec les sources réelles.
"""
from __future__ import annotations

from .schema import ArangoSchema, EdgeDefinition, GraphDefinition

# Laisser None tant qu'un alembic.ini réel n'est pas présent.
ALEMBIC_INI: str | None = None

ARANGO_SCHEMA = ArangoSchema(
    collections=('clients', 'chauffeurs', 'concessionnaires', 'livreurs', 'mecaniciens', 'vehicules', 'pieces', 'annonces',),
    edge_collections=('possede', 'vend', 'intervient', 'compatible_avec', 'livre', 'note',),
    graphs=(
        GraphDefinition(
            name='marketplace',
            edges=(
                EdgeDefinition('vend', ('concessionnaires',), ('vehicules',)),
                EdgeDefinition('possede', ('clients',), ('vehicules',)),
                EdgeDefinition('intervient', ('mecaniciens',), ('vehicules',)),
                EdgeDefinition('compatible_avec', ('pieces',), ('vehicules',)),
                EdgeDefinition('livre', ('livreurs',), ('annonces',)),
                EdgeDefinition('note', ('clients',), ('concessionnaires',))
            ),
        ),
    ),
)

BUCKETS = ('y-cars-images', 'y-cars-qr', 'y-cars-documents',)
TOPICS = ('vehicle.created', 'vehicle.updated', 'order.created', 'payment.completed',)
