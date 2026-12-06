"""Données de démonstration (développement et recette uniquement — refusé en production par la CLI et la config).

Idempotent : un compte de démonstration déjà présent n'est pas recréé.
Sécurité : aucun mot de passe connu n'est codé en dur. Les comptes reçoivent le mot de passe de la variable
SEED_DEMO_PASSWORD si elle est définie (12 caractères au moins) ; sinon ils n'ont pas de mot de passe
utilisable et l'accès passe par « Mot de passe oublié ». Les adresses utilisent le domaine réservé
example.invalid : aucun courriel réel ne peut partir vers un tiers.
Les annonces passent par le vrai circuit de publication (quota, frais, événements comptables).
"""
import os

from flask import current_app
from sqlalchemy import select
from werkzeug.security import generate_password_hash

from .db import Session
from .models import Part, PartCompatibility, PartShop, Profile, Shop, User, Vehicle, VehicleShop
from .services import parts as parts_svc, profiles, shops as shops_svc, subscriptions, vehicles as vehicles_svc
from .utils import money, slugify, utcnow

DOMAIN = "example.invalid"
HOURS = {str(d): [["08:00", "18:30"]] for d in range(6)}

PEOPLE = [
    ("demo_concession", "dealer", "Awa", "Ndiaye", "Dakar Auto Prestige", "Concessionnaire véhicules d'occasion",
     "Dakar", "Plateau", 14.6928, -17.4467),
    ("demo_pieces", "parts_seller", "Moussa", "Diallo", "Pièces Auto Colobane", "Pièces moteur, freinage et filtration",
     "Dakar", "Colobane", 14.6937, -17.4441),
    ("demo_chauffeur", "driver", "Ibrahima", "Sarr", "", "Chauffeur VTC et poids lourd, 12 ans d'expérience",
     "Dakar", "Mermoz", 14.7105, -17.4734),
    ("demo_mecanicien", "mechanic", "Fatou", "Faye", "", "Mécanicienne diesel et climatisation",
     "Thiès", "Grand Thiès", 14.7910, -16.9359),
    ("demo_client", "customer", "Cheikh", "Ba", "", "", "Dakar", "Point E", 14.6970, -17.4600),
]

VEHICLES = [
    ("voiture", "Toyota", "Corolla", "1.6 VVT-i", 2016, 98000, "essence", "automatique", "sale", 8_500_000, None),
    ("voiture", "Hyundai", "Tucson", "2.0 CRDi", 2019, 64000, "diesel", "automatique", "both", 14_900_000, 45_000),
    ("utilitaire", "Toyota", "HiAce", "Commuter", 2014, 210000, "diesel", "manuelle", "rent", None, 60_000),
    ("moto", "Yamaha", "NMAX", "125", 2021, 12000, "essence", "automatique", "sale", 1_650_000, None),
]

PARTS = [
    ("Plaquettes de frein avant", "freinage", "Bosch", "0 986 494 254", 18_000, 12,
     [("Toyota", "Corolla", 2008, 2018)]),
    ("Filtre à huile", "filtration", "Mann", "W 68/3", 4_500, 40, [("Toyota", "Corolla", 2005, 2020),
                                                                 ("Toyota", "Yaris", 2006, 2020)]),
    ("Kit de distribution", "moteur", "Gates", "K015603XS", 65_000, 3, [("Peugeot", "308", 2008, 2015)]),
]


def _password_hash():
    raw = os.getenv("SEED_DEMO_PASSWORD") or ""
    return generate_password_hash(raw) if len(raw) >= 12 else None


def _person(pseudo, role, first, last, business, headline, city, district, lat, lng, pwd_hash):
    user = Session.scalar(select(User).where(User.pseudo == pseudo))
    if user:
        return user, False
    user = User(email=f"{pseudo}@{DOMAIN}", pseudo=pseudo, password_hash=pwd_hash, role=role, state="active",
                first_name=first, last_name=last, phone="+221770000000", email_verified_at=utcnow())
    Session.add(user)
    Session.flush()
    p = Profile(user_id=user.id, address=f"{district}, {city}", district=district, city=city, region=city,
                lat=lat, lng=lng, business_name=business, headline=headline, years_experience=8,
                summary="Profil de démonstration Y-Motors.", languages=["Français", "Wolof"],
                license_categories=["B", "C"] if role == "driver" else [],
                specializations=["diesel", "climatisation"] if role == "mechanic" else [],
                vehicle_types=["voiture", "utilitaire"] if role in ("driver", "mechanic") else [],
                service_radius_km=30 if role in ("driver", "mechanic") else 0)
    Session.add(p)
    Session.flush()
    Session.refresh(user)
    if user.is_pro:
        p.public = profiles.snapshot(user)
        p.validated_version, p.validation_status = p.version, "approved"
    p.completion = profiles.completion(user)
    return user, True


def _shop(owner, name, city, district, lat, lng):
    shop = Shop(owner_user_id=owner.id, kind=owner.role, slug=slugify(f"{name}-{owner.pseudo}", "boutique")[:90],
                name=name, description=f"{name} — boutique de démonstration.", address=f"Avenue principale, {district}",
                district=district, city=city, region=city, lat=lat, lng=lng, phone="+221330000000",
                opening_hours=HOURS, status="active")
    Session.add(shop)
    Session.flush()
    shop.public = shops_svc.snapshot(shop)
    shop.validated_version, shop.validation_status = shop.version, "approved"
    return shop


def _approved(entity):
    entity.validated_version, entity.validation_status, entity.status = entity.version, "approved", "approved"


def seed_demo():
    if current_app.config.get("ENV") == "production":
        raise RuntimeError("Données de démonstration interdites en production.")
    pwd = _password_hash()
    users, created = {}, 0
    for row in PEOPLE:
        user, new = _person(*row, pwd)
        users[row[1]] = user
        created += int(new)
    if not created:
        return "Données de démonstration déjà présentes."

    dealer, seller = users["dealer"], users["parts_seller"]
    subscriptions.current(seller)
    subscriptions.current(dealer)
    subscriptions.change_plan(dealer, "extra", "Démonstration")  # Classic : 2 véhicules par boutique
    d_shop = _shop(dealer, "Dakar Auto Prestige", "Dakar", "Plateau", 14.6928, -17.4467)
    p_shop = _shop(seller, "Pièces Auto Colobane", "Dakar", "Colobane", 14.6937, -17.4441)

    for cat, brand, model, version, year, km, fuel, gearbox, mode, sale, rent in VEHICLES:
        v = Vehicle(owner_user_id=dealer.id, category=cat, brand=brand, model=model, version_name=version,
                    manufacture_year=year, registration_year=year, color="Gris", seats=5,
                    description=f"{brand} {model} {year}, entretien suivi, véhicule de démonstration.",
                    commercial_mode=mode, sale_price=money(sale) if sale else None,
                    rental_price=money(rent) if rent else None, rental_min_days=1,
                    technical={"fuel": fuel, "gearbox": gearbox}, condition={"general": "bon"}, fuel=fuel,
                    transmission=gearbox, mileage=km, general_condition="bon",
                    sections={k: "validated" for k in vehicles_svc.SECTIONS})
        Session.add(v)
        Session.flush()
        Session.add(VehicleShop(vehicle_id=v.id, shop_id=d_shop.id))
        Session.flush()
        Session.refresh(v)
        _approved(v)
        vehicles_svc.publish(dealer, v, system=True)

    for name, cat, brand, ref, price, stock, compat in PARTS:
        p = Part(owner_user_id=seller.id, name=name, category=cat, part_type=name.split()[0], brand=brand, manufacturer_reference=ref,
                 description=f"{name} {brand}, pièce neuve de démonstration.", condition="new", price=money(price))
        Session.add(p)
        Session.flush()
        for b, m, y1, y2 in compat:
            Session.add(PartCompatibility(part_id=p.id, vehicle_type="voiture", vehicle_brand=b, vehicle_model=m,
                                          year_from=y1, year_to=y2))
        Session.add(PartShop(part_id=p.id, shop_id=p_shop.id, stock_quantity=stock, alert_threshold=2))
        Session.flush()
        Session.refresh(p)
        _approved(p)
        parts_svc.publish(seller, p, system=True)

    Session.flush()
    access = "mot de passe SEED_DEMO_PASSWORD" if pwd else "« Mot de passe oublié » (SEED_DEMO_PASSWORD non défini)"
    return (f"{created} comptes de démonstration ({', '.join(r[0] for r in PEOPLE)}), 2 boutiques, "
            f"{len(VEHICLES)} véhicules et {len(PARTS)} pièces publiés. Accès : {access}.")
