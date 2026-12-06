"""API /api/v1 : authentification par jeton, mêmes contrôles d'appartenance que le web."""
from sqlalchemy import select

from ymotors.db import Session
from ymotors.models import Vehicle

from .conftest import DEMO_PWD


def token(client, login):
    r = client.post("/api/v1/auth/login", json={"identifier": login, "password": DEMO_PWD})
    assert r.status_code == 200, r.data[:300]
    return {"Authorization": f"Bearer {r.get_json()['data']['token']}"}


def test_api_requests_quotes_reviews(client, world):
    cust, mech, drv = token(client, "demo_client"), token(client, "demo_mecanicien"), token(client, "demo_chauffeur")
    assert client.get("/api/v1/requests").status_code == 403  # sans jeton
    r = client.post("/api/v1/requests", headers={**cust, "Idempotency-Key": "api-req-1"},
                    json={"service_type": "mechanic", "title": "Vidange moteur", "city": "Thiès", "region": "Thiès"})
    assert r.status_code == 201, r.data[:300]
    rid = r.get_json()["data"]["id"]
    again = client.post("/api/v1/requests", headers={**cust, "Idempotency-Key": "api-req-1"},
                        json={"service_type": "mechanic", "title": "Vidange moteur", "city": "Thiès", "region": "Thiès"})
    assert again.get_json()["data"]["id"] == rid
    assert any(x["id"] == rid for x in client.get("/api/v1/requests/received", headers=mech).get_json()["data"])
    assert client.get(f"/api/v1/requests/{rid}", headers=drv).status_code == 404  # hors audience
    assert client.post(f"/api/v1/requests/{rid}/responses", headers=mech,
                       json={"kind": "quoted", "text": "Demain matin", "price": "20000"}).status_code == 201
    q = client.post("/api/v1/quotes", headers=mech, json={"request_id": rid, "subject": "Vidange", "amount": "20000"})
    assert q.status_code == 201, q.data[:300]
    qid = q.get_json()["data"]["id"]
    assert client.post(f"/api/v1/quotes/{qid}/accept", headers=drv).status_code == 404
    assert client.post(f"/api/v1/quotes/{qid}/accept", headers=cust).get_json()["data"]["status"] == "accepted"
    detail = client.get(f"/api/v1/requests/{rid}", headers=cust).get_json()["data"]
    assert detail["responses"][0]["provider"] == "demo_mecanicien"
    from ymotors.services.trust import CRITERIA
    rev = client.post("/api/v1/reviews", headers=cust, json={"context_type": "quotation", "context_id": qid,
                                                             **{f"c_{k}": 4 for k in CRITERIA["mechanic"]}})
    assert rev.status_code == 201, rev.data[:300]
    assert client.get("/api/v1/users/demo_mecanicien/reviews").get_json()["data"]["count"] == 1


def test_api_favorites_reports_and_foreign_vehicle(client, world):
    cust, seller = token(client, "demo_client"), token(client, "demo_pieces")
    v = Session.scalar(select(Vehicle).where(Vehicle.status == "published", Vehicle.model == "Corolla"))
    assert client.post("/api/v1/favorites", headers=cust,
                       json={"target_type": "vehicle", "target_id": v.id}).get_json()["data"]["following"]
    assert client.get("/api/v1/favorites", headers=cust).get_json()["data"][0]["snapshot"]["title"] == "Toyota Corolla"
    assert client.post("/api/v1/reports", headers=cust, json={"target_type": "vehicle", "target_id": v.id,
                                                              "reason": "fraud"}).status_code in (201, 400)
    # Un autre compte ne modifie jamais l'annonce
    r = client.patch(f"/api/v1/vehicles/{v.id}", headers=seller, json={"description": "Piraté"})
    assert r.status_code in (403, 404, 405)
    Session.expire_all()
    assert "Piraté" not in Session.get(Vehicle, v.id).description
