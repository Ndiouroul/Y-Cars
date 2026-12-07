"""Recherche (§12) : cinq domaines, compréhension de la saisie libre, filtres, proximité et classement.

Classement (§11.6, §12.7) : les éléments non pertinents sont d'abord écartés (pertinence < ``min_relevance``,
quel que soit le forfait) ; les résultats sont ensuite groupés par priorité commerciale du forfait
(Elite > Diamond > Premium > Supérieur > Extra > Classic) et, au sein d'un même forfait, triés par un score
pondéré (pertinence, disponibilité, proximité, qualité, fraîcheur) paramétrable. Les chauffeurs et mécaniciens
n'ont pas de forfait : seul le score s'applique.
"""
import math
import re
import unicodedata
from datetime import timedelta
from decimal import Decimal

from sqlalchemy import or_, select

from ..db import Session
from ..models import Part, PartCompatibility, Profile, SearchLog, Shop, User, Vehicle
from ..utils import utcnow
from . import referentials, settings as app_settings, subscriptions

DOMAINS = {"buy": "Acheter un véhicule", "rent": "Louer un véhicule", "parts": "Pièces détachées",
           "drivers": "Chauffeurs", "mechanics": "Mécaniciens"}
SORTS = {"relevance": "Pertinence", "price_asc": "Prix croissant", "price_desc": "Prix décroissant",
         "recent": "Plus récents", "distance": "Distance", "rating": "Mieux notés"}


def norm(text):
    text = unicodedata.normalize("NFKD", str(text or "")).encode("ascii", "ignore").decode().lower()
    return re.sub(r"[^a-z0-9.]+", " ", text).strip()


def _esc(value):
    return str(value).replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def _place(obj):
    """Localité complète d'une boutique : commune, département et région."""
    return " ".join(x for x in (obj.city, getattr(obj, "department", ""), obj.region) if x)


def haversine(lat1, lng1, lat2, lng2):
    if None in (lat1, lng1, lat2, lng2):
        return None
    r = 6371.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp, dl = math.radians(lat2 - lat1), math.radians(lng2 - lng1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return round(2 * r * math.asin(min(1, math.sqrt(a))), 1)


# ------------------------------------------------------------------ compréhension de la saisie (§12.2, §20)
_NUM = r"(\d+(?:[.,]\d+)?)\s*(millions?|m|k|mille|000)?"


def _amount(num, unit):
    v = float(num.replace(",", "."))
    unit = (unit or "").lower()
    if unit.startswith("million") or unit == "m":
        v *= 1_000_000
    elif unit in ("k", "mille"):
        v *= 1_000
    elif unit == "000":
        v *= 1_000
    return int(v)


def parse_query(text):
    """« Toyota automatique diesel moins de 8 millions à Dakar après 2015 » → critères structurés."""
    raw = norm(text)
    out, rest = {}, " " + raw + " "
    m = re.search(r"(?:moins de|max(?:imum)?|jusqu a|budget|<)\s*" + _NUM + r"\s*(?:f|fcfa|cfa|xof)?", rest)
    if m:
        out["price_max"] = _amount(m.group(1), m.group(2))
        rest = rest.replace(m.group(0), " ")
    m = re.search(r"(?:plus de|min(?:imum)?|a partir de|>)\s*" + _NUM + r"\s*(?:f|fcfa|cfa|xof)?", rest)
    if m and "km" not in m.group(0):
        out["price_min"] = _amount(m.group(1), m.group(2))
        rest = rest.replace(m.group(0), " ")
    m = re.search(r"(?:apres|depuis|a partir de|plus recent que)\s*((?:19|20)\d\d)", rest)
    if m:
        out["year_min"] = int(m.group(1))
        rest = rest.replace(m.group(0), " ")
    m = re.search(r"(?:avant|plus ancien que)\s*((?:19|20)\d\d)", rest)
    if m:
        out["year_max"] = int(m.group(1))
        rest = rest.replace(m.group(0), " ")
    m = re.search(r"(?:moins de)\s*(\d+)\s*(?:000)?\s*km", rest)
    if m:
        km = int(m.group(1))
        out["mileage_max"] = km * 1000 if km < 1000 else km
        rest = rest.replace(m.group(0), " ")
    for word, key, value in (("automatique", "gearbox", "automatique"), ("manuelle", "gearbox", "manuelle"),
                             ("diesel", "fuel", "diesel"), ("essence", "fuel", "essence"),
                             ("hybride", "fuel", "hybride"), ("electrique", "fuel", "electrique"),
                             ("occasion", "condition", "used"), ("neuve", "condition", "new"),
                             ("neuf", "condition", "new")):
        if f" {word} " in rest:
            out[key] = value
            rest = rest.replace(f" {word} ", " ")
    for word, domain in (("louer", "rent"), ("location", "rent"), ("acheter", "buy"), ("vendre", "buy"),
                         ("piece", "parts"), ("pieces", "parts"), ("chauffeur", "drivers"),
                         ("mecanicien", "mechanics"), ("garage", "mechanics"), ("reparer", "mechanics")):
        if f" {word} " in rest:
            out.setdefault("domain", domain)
            rest = rest.replace(f" {word} ", " ")
    brands = {norm(e.name): e.name for e in referentials.entries("brand")}
    for b_norm, b_name in sorted(brands.items(), key=lambda kv: -len(kv[0])):
        if f" {b_norm} " in rest:
            out["brand"] = b_name
            rest = rest.replace(f" {b_norm} ", " ")
            break
    cats = {norm(e.name): e.code for e in referentials.entries("vehicle_category")}
    for c_norm, code in cats.items():
        if c_norm and f" {c_norm} " in rest:
            out["category"] = code
            rest = rest.replace(f" {c_norm} ", " ")
    m = re.search(r"\b(?:a|au|dans|sur|vers|pres de)\s+([a-z][a-z \-]{2,30}?)\s*$", rest.strip())
    if m:
        out["city"] = m.group(1).strip().title()
        rest = rest.replace(m.group(0), " ")
    stop = {"je", "cherche", "recherche", "un", "une", "des", "de", "du", "le", "la", "les", "pour", "avec", "et",
            "voiture", "vehicule", "a", "au", "en", "qui", "est", "ma", "mon", "veux", "voudrais", "besoin",
            "fcfa", "f", "cfa", "pas", "cher", "bon", "etat"}
    out["terms"] = [w for w in rest.split() if w not in stop and len(w) > 1][:8]
    return out


# ------------------------------------------------------------------ score
def _relevance(fields, terms):
    if not terms:
        return 1.0
    hay = norm(" ".join(str(f or "") for f in fields))
    words = set(hay.split())
    hits = sum(1 for t in terms if t in words or (len(t) > 3 and t in hay))
    return hits / len(terms)


def _recency(dt, days):
    if not dt:
        return 0
    age = (utcnow() - dt).days
    return max(0.0, 1 - age / max(1, days))


def _rank(items, sort, cfg, plan_ranking=True):
    """items : dicts {score parts…, rank, price, published, distance, rating}."""
    w = cfg["weights"]
    for it in items:
        it["score"] = round(sum(w.get(k, 0) * it.get(k, 0) for k in w), 4)
    if sort == "price_asc":
        key = lambda it: (it["price"] is None, it["price"] or 0)  # noqa: E731
    elif sort == "price_desc":
        key = lambda it: -(it["price"] or 0)  # noqa: E731
    elif sort == "recent":
        key = lambda it: -(it["published"].timestamp() if it["published"] else 0)  # noqa: E731
    elif sort == "distance":
        key = lambda it: (it["distance"] is None, it["distance"] or 0)  # noqa: E731
    elif sort == "rating":
        key = lambda it: -(it.get("rating_value") or 0)  # noqa: E731
    else:
        key = lambda it: -it["score"]  # noqa: E731
    # Le forfait reste le premier critère de regroupement quel que soit le tri secondaire (§11.6).
    if plan_ranking:
        return sorted(items, key=lambda it: (-it["rank"], key(it)))
    return sorted(items, key=key)


def _page(items, page, size):
    total = len(items)
    page = max(1, int(page or 1))
    return {"items": items[(page - 1) * size: page * size], "total": total, "page": page,
            "pages": max(1, math.ceil(total / size))}


def _coord(f):
    try:
        return float(f) if f not in (None, "") else None
    except ValueError:
        return None


def _num(v):
    try:
        return Decimal(str(v).replace(" ", "")) if v not in (None, "") else None
    except Exception:  # noqa: BLE001
        return None


def criteria_from(args):
    """Fusionne la saisie libre et les filtres explicites (les filtres explicites priment)."""
    crit = parse_query(args.get("q", "")) if args.get("q") else {"terms": []}
    for key in ("brand", "model", "category", "fuel", "gearbox", "city", "region", "condition", "part_category",
                "reference", "compat_brand", "compat_model", "specialization", "license", "vehicle_type"):
        if args.get(key):
            crit[key] = str(args.get(key))[:80]
    for key in ("price_min", "price_max", "year_min", "year_max", "mileage_max", "compat_year", "min_rating",
                "radius_km", "min_experience"):
        if args.get(key) not in (None, ""):
            try:
                crit[key] = int(float(str(args.get(key)).replace(" ", "")))
            except ValueError:
                pass
    crit["lat"], crit["lng"] = _coord(args.get("lat")), _coord(args.get("lng"))
    crit["available_only"] = args.get("available") == "1"
    crit["verified_only"] = args.get("verified") == "1"
    return crit


def search(domain, args, log=True):
    if domain not in DOMAINS:
        domain = "buy"
    cfg = app_settings.current()["ranking"]
    crit = criteria_from(args)
    sort = args.get("sort") if args.get("sort") in SORTS else "relevance"
    fn = {"buy": _vehicles, "rent": _vehicles, "parts": _parts, "drivers": _people, "mechanics": _people}[domain]
    items = fn(domain, crit, cfg)
    items = [it for it in items if it["relevance"] >= cfg["min_relevance"]]
    if crit.get("radius_km") and crit.get("lat") is not None:
        items = [it for it in items if it["distance"] is not None and it["distance"] <= crit["radius_km"]]
    ranked = _rank(items, sort, cfg, plan_ranking=domain in ("buy", "rent", "parts"))
    result = _page(ranked, args.get("page"), int(cfg["page_size"]))
    result.update({"domain": domain, "criteria": crit, "sort": sort})
    if log:
        Session.add(SearchLog(domain=domain, terms=" ".join(crit.get("terms") or [])[:160]
                              or (crit.get("brand") or crit.get("category") or "")[:160], results=result["total"]))
    return result


def _distance_parts(crit, lat, lng, radius=None):
    d = haversine(crit.get("lat"), crit.get("lng"), lat, lng)
    if d is None:
        return None, 0.3
    reach = float(radius or crit.get("radius_km") or 50)
    return d, max(0.0, 1 - d / max(1.0, reach * 2))


# ------------------------------------------------------------------ véhicules
def _vehicles(domain, crit, cfg):
    q = select(Vehicle).join(User, User.id == Vehicle.owner_user_id).where(
        User.state == "active", Vehicle.status.in_(("published", "reserved", "rented")))
    q = q.where(Vehicle.commercial_mode.in_(("sale", "both") if domain == "buy" else ("rent", "both")))
    if crit.get("brand"):
        q = q.where(Vehicle.brand.ilike(_esc(crit["brand"]), escape="\\"))
    if crit.get("model"):
        q = q.where(Vehicle.model.ilike(f"%{_esc(crit['model'])}%", escape="\\"))
    if crit.get("category"):
        q = q.where(Vehicle.category == crit["category"])
    if crit.get("fuel"):
        q = q.where(Vehicle.fuel == crit["fuel"])
    if crit.get("gearbox"):
        q = q.where(Vehicle.transmission == crit["gearbox"])
    if crit.get("year_min"):
        q = q.where(Vehicle.manufacture_year >= crit["year_min"])
    if crit.get("year_max"):
        q = q.where(Vehicle.manufacture_year <= crit["year_max"])
    if crit.get("mileage_max"):
        q = q.where(Vehicle.mileage <= crit["mileage_max"])
    price_col = Vehicle.sale_price if domain == "buy" else Vehicle.rental_price
    if crit.get("price_max"):
        q = q.where(price_col <= crit["price_max"])
    if crit.get("price_min"):
        q = q.where(price_col >= crit["price_min"])
    if crit.get("available_only"):
        q = q.where(Vehicle.status == "published")
    rows = Session.scalars(q.order_by(Vehicle.published_at.desc()).limit(int(cfg["max_candidates"]))).all()
    ranks = subscriptions.ranks([v.owner_user_id for v in rows])
    from . import trust
    ratings = trust.ratings_for([v.owner_user_id for v in rows])
    items = []
    for v in rows:
        shops = [l.shop for l in v.shop_links if l.shop.status == "active"]
        if not shops:
            continue
        if crit.get("city") and not any(norm(crit["city"]) in norm(_place(s)) for s in shops):
            continue
        if crit.get("region") and not any(norm(crit["region"]) == norm(s.region) for s in shops):
            continue
        if crit.get("verified_only") and not any(s.verified_at for s in shops):
            continue
        pub = v.public or {}
        best = None
        for s in shops:
            d, prox = _distance_parts(crit, s.lat, s.lng)
            if best is None or (d is not None and (best[0] is None or d < best[0])):
                best = (d, prox, s)
        rank, plan_code = ranks.get(v.owner_user_id, (0, ""))
        rating = ratings.get(v.owner_user_id, (0, 0))
        items.append({
            "kind": "vehicle", "obj": v, "shop": best[2], "rank": rank, "plan": plan_code,
            "relevance": _relevance([pub.get("brand"), pub.get("model"), pub.get("version_name"), pub.get("description"),
                                     pub.get("color"), pub.get("body_type"), v.category, best[2].city],
                                    crit.get("terms")),
            "availability": 1.0 if v.status == "published" else 0.3, "proximity": best[1], "distance": best[0],
            "quality": min(1.0, len(pub.get("images") or []) / 6) * 0.6 + (rating[0] / 5) * 0.4,
            "recency": _recency(v.published_at, cfg["recency_days"]),
            "price": v.sale_price if domain == "buy" else v.rental_price, "published": v.published_at,
            "rating_value": rating[0]})
    return items


# ------------------------------------------------------------------ pièces
def _parts(domain, crit, cfg):
    q = select(Part).join(User, User.id == Part.owner_user_id).where(
        User.state == "active", Part.status.in_(("published", "out_of_stock")))
    if crit.get("part_category"):
        q = q.where(Part.category == crit["part_category"])
    if crit.get("reference"):
        ref = f"%{_esc(crit['reference'])}%"
        q = q.where(or_(Part.manufacturer_reference.ilike(ref, escape="\\"),
                        Part.compatibilities.any(PartCompatibility.reference.ilike(ref, escape="\\"))))
    compat_brand = crit.get("compat_brand") or crit.get("brand")
    if compat_brand:
        q = q.where(or_(Part.brand.ilike(_esc(compat_brand), escape="\\"),
                        Part.compatibilities.any(PartCompatibility.vehicle_brand.ilike(_esc(compat_brand), escape="\\"))))
    if crit.get("compat_model"):
        q = q.where(Part.compatibilities.any(PartCompatibility.vehicle_model.ilike(f"%{_esc(crit['compat_model'])}%", escape="\\")))
    if crit.get("compat_year"):
        y = crit["compat_year"]
        q = q.where(Part.compatibilities.any(
            or_(PartCompatibility.year_from.is_(None), PartCompatibility.year_from <= y)
            & or_(PartCompatibility.year_to.is_(None), PartCompatibility.year_to >= y)))
    if crit.get("condition") in ("new", "used"):
        q = q.where(Part.condition == crit["condition"])
    if crit.get("price_max"):
        q = q.where(Part.price <= crit["price_max"])
    if crit.get("price_min"):
        q = q.where(Part.price >= crit["price_min"])
    if crit.get("available_only"):
        q = q.where(Part.status == "published")
    rows = Session.scalars(q.order_by(Part.published_at.desc()).limit(int(cfg["max_candidates"]))).all()
    ranks = subscriptions.ranks([p.owner_user_id for p in rows])
    from . import trust
    ratings = trust.ratings_for([p.owner_user_id for p in rows])
    items = []
    for p in rows:
        links = [l for l in p.shop_links if l.shop.status == "active"]
        if not links:
            continue
        if crit.get("city") and not any(norm(crit["city"]) in norm(_place(l.shop)) for l in links):
            continue
        if crit.get("verified_only") and not any(l.shop.verified_at for l in links):
            continue
        pub = p.public or {}
        best = None
        for l in links:
            d, prox = _distance_parts(crit, l.shop.lat, l.shop.lng)
            in_stock = l.stock_quantity > 0 and l.availability_status == "available"
            cand = (d, prox, l, in_stock)
            if best is None or (in_stock and not best[3]) or (in_stock == best[3] and d is not None
                                                              and (best[0] is None or d < best[0])):
                best = cand
        rank, plan_code = ranks.get(p.owner_user_id, (0, ""))
        rating = ratings.get(p.owner_user_id, (0, 0))
        compat = " ".join(f"{c.get('brand')} {c.get('model')} {c.get('reference')}" for c in pub.get("compatibilities") or [])
        items.append({
            "kind": "part", "obj": p, "shop": best[2].shop, "link": best[2], "rank": rank, "plan": plan_code,
            "relevance": _relevance([pub.get("name"), pub.get("part_type"), pub.get("brand"),
                                     pub.get("manufacturer_reference"), pub.get("description"), compat, p.category],
                                    crit.get("terms")),
            "availability": 1.0 if best[3] else 0.1, "proximity": best[1], "distance": best[0],
            "quality": min(1.0, len(pub.get("images") or []) / 3) * 0.6 + (rating[0] / 5) * 0.4,
            "recency": _recency(p.published_at, cfg["recency_days"]),
            "price": best[2].price_override or p.price, "published": p.published_at, "rating_value": rating[0]})
    return items


# ------------------------------------------------------------------ chauffeurs et mécaniciens (§12.5, §12.6)
def _people(domain, crit, cfg):
    role = "driver" if domain == "drivers" else "mechanic"
    q = select(Profile).join(User, User.id == Profile.user_id).where(
        User.role == role, User.state == "active", Profile.validated_version > 0)
    if crit.get("available_only"):
        q = q.where(Profile.availability_status.in_(("available", "seeking")))
    if crit.get("city"):
        like = f"%{_esc(crit['city'])}%"  # localité : commune, département ou région (référentiel national)
        q = q.where(or_(Profile.city.ilike(like, escape="\\"), Profile.department.ilike(like, escape="\\"),
                        Profile.region.ilike(like, escape="\\")))
    if crit.get("region"):
        q = q.where(Profile.region.ilike(_esc(crit["region"]), escape="\\"))
    if crit.get("min_experience"):
        q = q.where(Profile.years_experience >= crit["min_experience"])
    if crit.get("min_rating"):
        q = q.where(Profile.rating_avg >= crit["min_rating"])
    rows = Session.scalars(q.limit(int(cfg["max_candidates"]))).all()
    items = []
    for p in rows:
        pub = p.public or {}
        if crit.get("license") and crit["license"] not in (pub.get("license_categories") or []):
            continue
        if crit.get("specialization") and crit["specialization"] not in (pub.get("specializations") or []):
            continue
        if crit.get("vehicle_type") and crit["vehicle_type"] not in (pub.get("vehicle_types") or []):
            continue
        if crit.get("verified_only") and not p.user.phone_verified_at:
            continue
        lat, lng = (p.lat, p.lng)  # position exacte jamais exposée : seule la distance arrondie l'est
        d, prox = _distance_parts(crit, lat, lng, radius=p.service_radius_km or None)
        if d is not None and p.service_radius_km and d > p.service_radius_km + 5 and crit.get("lat") is not None:
            prox *= 0.5  # hors de sa zone d'intervention déclarée
        items.append({
            "kind": role, "obj": p, "user": p.user, "rank": 0, "plan": "",
            "relevance": _relevance([pub.get("headline"), pub.get("summary"), " ".join(pub.get("skills") or []),
                                     " ".join(pub.get("specializations") or []), " ".join(pub.get("vehicle_types") or []),
                                     pub.get("city"), pub.get("knowledge")], crit.get("terms")),
            "availability": {"available": 1.0, "seeking": 1.0, "busy": 0.4}.get(p.availability_status, 0.0),
            "proximity": prox, "distance": None if d is None else (round(d) if p.location_visibility == "exact"
                                                                    else max(1, round(d / 5) * 5)),
            "quality": min(1.0, (p.rating_avg or 0) / 5 * 0.6 + min(p.years_experience or 0, 15) / 15 * 0.4),
            "recency": _recency(p.updated_at, cfg["recency_days"]), "price": None, "published": p.updated_at,
            "rating_value": p.rating_avg})
    return items


# ------------------------------------------------------------------ comparaison et statistiques
def compare(vehicle_ids):
    vs = [Session.get(Vehicle, vid) for vid in list(dict.fromkeys(vehicle_ids))[:4]]
    return [v for v in vs if v and v.status in ("published", "reserved", "rented") and v.public]


def top_terms(days=30, limit=15):
    since = utcnow() - timedelta(days=days)
    from sqlalchemy import func
    return Session.execute(select(SearchLog.domain, SearchLog.terms, func.count()).where(
        SearchLog.created_at >= since, SearchLog.terms != "").group_by(SearchLog.domain, SearchLog.terms)
        .order_by(func.count().desc()).limit(limit)).all()


def zero_result_terms(days=30, limit=15):
    since = utcnow() - timedelta(days=days)
    from sqlalchemy import func
    return Session.execute(select(SearchLog.domain, SearchLog.terms, func.count()).where(
        SearchLog.created_at >= since, SearchLog.results == 0, SearchLog.terms != "")
        .group_by(SearchLog.domain, SearchLog.terms).order_by(func.count().desc()).limit(limit)).all()


__all__ = ["DOMAINS", "SORTS", "Shop"]
