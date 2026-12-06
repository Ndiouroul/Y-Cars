"""Rendu de toutes les pages par rôle : aucune erreur de gabarit, droits d'accès respectés."""
import pytest
from sqlalchemy import select

from ymotors.db import Session
from ymotors.models import Part, Shop, Vehicle

from .conftest import login, make_staff

PUBLIC = ["/", "/recherche/buy", "/recherche/rent", "/recherche/parts", "/recherche/drivers", "/recherche/mechanics",
          "/recherche/buy?q=toyota+automatique+moins+de+10+millions+dakar", "/recherche/parts?q=filtre",
          "/forfaits", "/comparer", "/assistant", "/connexion", "/inscription", "/mot-de-passe/oublie",
          "/verification/renvoyer", "/sante"]
ACCOUNT = ["/compte/profil", "/compte/securite", "/compte/notifications", "/compte/gpu", "/messages",
           "/messages?archives=1", "/reservations", "/demandes", "/demandes/nouvelle", "/devis", "/favoris", "/a-evaluer"]
PRO = ["/pro/", "/pro/demandes", "/pro/comptabilite", "/pro/statistiques", "/pro/evaluations", "/pro/appareils",
       "/compte/verifications"]
DEALER = ["/pro/boutiques", "/pro/boutiques/nouvelle", "/pro/vehicules", "/pro/vehicules/nouveau", "/pro/forfait",
          "/pro/disponibilites", "/compte/cv"]
SELLER = ["/pro/boutiques", "/pro/pieces", "/pro/pieces/nouvelle", "/pro/stocks", "/pro/forfait"]
INDEP = ["/pro/disponibilites", "/compte/cv"]
ADMIN = ["/admin/", "/admin/validations", "/admin/annonces", "/admin/annonces?type=part", "/admin/boutiques",
         "/admin/signalements", "/admin/evaluations", "/admin/verifications", "/admin/referentiels",
         "/admin/referentiels?kind=model", "/admin/parametres", "/admin/paiements", "/admin/comptabilite",
         "/admin/equipe", "/admin/comptes", "/admin/audit", "/admin/observabilite"]


def _ok(client, urls):
    for url in urls:
        r = client.get(url)
        assert r.status_code == 200, (url, r.status_code, r.data[:400])


def test_public_pages(client, world):
    v = Session.scalar(select(Vehicle).where(Vehicle.status == "published"))
    p = Session.scalar(select(Part).where(Part.status == "published"))
    s = Session.scalar(select(Shop).where(Shop.status == "active"))
    _ok(client, PUBLIC + [f"/vehicules/{v.id}", f"/pieces/{p.id}", f"/boutiques/{s.slug}", "/p/demo_chauffeur",
                          "/p/demo_mecanicien", "/p/demo_concession"])
    assert client.get("/p/demo_client").status_code == 404
    assert client.get("/recherche").status_code == 302
    r = client.get("/recherche/buy")
    assert b"Toyota" in r.data and b"Corolla" in r.data


@pytest.mark.parametrize("pseudo,extra", [("demo_concession", DEALER), ("demo_pieces", SELLER),
                                          ("demo_chauffeur", INDEP), ("demo_mecanicien", INDEP)])
def test_pro_pages(client, world, pseudo, extra):
    login(client, pseudo)
    _ok(client, ACCOUNT + PRO + extra)
    if pseudo == "demo_concession":
        v = Session.scalar(select(Vehicle).where(Vehicle.owner_user_id == world[pseudo].id))
        for sec in ("general", "technical", "condition", "photos", "shops", "history", "actions"):
            _ok(client, [f"/pro/vehicules/{v.id}?section={sec}"])
        _ok(client, [f"/pro/boutiques/{Session.scalar(select(Shop.id).where(Shop.owner_user_id == world[pseudo].id))}"])
    if pseudo == "demo_pieces":
        p = Session.scalar(select(Part).where(Part.owner_user_id == world[pseudo].id))
        _ok(client, [f"/pro/pieces/{p.id}"])
    assert client.get("/admin/").status_code in (403, 404)


def test_customer_pages_and_forbidden_pro(client, world):
    login(client, "demo_client")
    _ok(client, ACCOUNT)
    for url in ("/pro/", "/pro/vehicules", "/admin/"):
        assert client.get(url).status_code in (302, 403, 404), url


def test_admin_pages(client, world):
    make_staff("admin@test.local", "admin")
    login(client, "admin@test.local")
    _ok(client, ADMIN)


def test_anonymous_redirects(client, world):
    for url in ("/compte/profil", "/messages", "/pro/", "/admin/"):
        r = client.get(url)
        assert r.status_code in (302, 401, 403, 404), url
