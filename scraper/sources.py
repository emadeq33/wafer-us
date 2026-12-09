"""Offer sources for Wafer US: Flipp's public flyer search, one source per city ZIP.

Each source returns raw offers (see wafer.py). Only items with a real shelf/flyer price are kept:
BOGO, "$X off", "starting at" and case (wholesale) prices are skipped, never guessed.
"""
import base64
import datetime
import functools
import json
import os
import pathlib
import re
import time
import urllib.parse
import urllib.request

DOCS = pathlib.Path(__file__).resolve().parent.parent / "docs"
SEARCH = "https://backflipp.wishabi.com/flipp/items/search?locale=en-us&postal_code={zip}&q={q}"
UA = {"User-Agent": "Mozilla/5.0 (wafer-us daily price check)"}

QUERIES = [
    "milk", "eggs", "butter", "cheese", "yogurt", "bread", "chicken breast", "ground beef", "bacon",
    "pork chops", "salmon", "shrimp", "bananas", "apples", "strawberries", "potatoes", "tomatoes",
    "onions", "avocados", "lettuce", "grapes", "oranges", "rice", "pasta", "cereal", "flour", "sugar",
    "coffee", "peanut butter", "olive oil", "soup", "water", "soda", "orange juice", "chips", "cookies",
    "crackers", "ice cream", "paper towels", "toilet paper", "laundry detergent", "dish soap",
    "trash bags", "shampoo", "toothpaste", "body wash", "deodorant", "monster energy", "celsius", "red bull",
]

_MULTI = re.compile(r"(\d+)\s*(?:/|for\b)", re.I)
_SKIP_PRE = re.compile(r"buy|get|free|off|save|starting|up to|as low|each with|limit", re.I)
_SKIP_POST = re.compile(r"\boff\b|\bcs\b|\bcase\b|rebate|after", re.I)
_PER_LB = re.compile(r"(^|/|\b)lbs?\b", re.I)


def _date(iso):
    return datetime.datetime.fromisoformat(iso.replace("Z", "+00:00"))


def item_offer(it, merchants, now, utc):
    """One Flipp search item as a raw offer, or None when it has no comparable price.

    merchants: Flipp merchant_id -> store id; now: aware UTC datetime; utc: city's standard UTC offset in hours.
    """
    store = merchants.get(it.get("merchant_id"))
    price, name = it.get("current_price"), (it.get("name") or "").strip()
    if not store or not name or not price or price <= 0:
        return None
    if not it.get("valid_from") or not it.get("valid_to") or not _date(it["valid_from"]) <= now <= _date(it["valid_to"]):
        return None  # next week's ad, or already over
    pre, post = it.get("pre_price_text") or "", it.get("post_price_text") or ""
    m = _MULTI.search(pre)
    n = int(m.group(1)) if m else 1
    if (_SKIP_PRE.search(pre) and not m) or _SKIP_POST.search(post) or not 0 < n <= 20:
        return None
    # Standard offset is enough: ads end at 23:59 local, so the date is right in and out of DST.
    until = (_date(it["valid_to"]) + datetime.timedelta(hours=utc)).date().isoformat()
    was = it.get("original_price")
    return {"name": name, "store": store, "price": round(price / n, 2), "deal": f"{n} for ${price:g}" if n > 1 else "",
            "per": "lb" if _PER_LB.search(post) else "", "was": was, "until": until,
            "img": it.get("clean_image_url") or "", "l1": it.get("_L1") or "", "l2": it.get("_L2") or "", "is_promo": True}


def ecom_offer(e, merchants):
    """One Flipp ecom item (a store's everyday online shelf price, not a weekly ad) as a raw offer, or None."""
    store = merchants.get(e.get("merchant_id"))
    price, name = e.get("current_price"), (e.get("name") or "").strip()
    if not store or not name or not price or price <= 0:
        return None
    return {"name": name, "store": store, "price": round(price, 2), "deal": "", "per": "", "was": e.get("original_price"),
            "until": None, "img": e.get("image_url") or "", "l1": "", "l2": "", "is_promo": False}


def _get(url):
    with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=30) as r:
        return json.load(r)


def fetch_city(city, merchants, get=_get, pause=0.7):
    now = datetime.datetime.now(datetime.timezone.utc)
    seen, out, errors = set(), [], 0
    for q in QUERIES:
        try:
            d = get(SEARCH.format(zip=city["zip"], q=urllib.parse.quote(q)))
        except Exception:  # one bad query must not drop the whole city
            errors += 1
            continue
        finally:
            time.sleep(pause)
        found = [(("ad", it.get("id")), item_offer(it, merchants, now, city["utc"])) for it in d.get("items", [])]
        found += [(("shelf", e.get("global_id")), ecom_offer(e, merchants)) for e in d.get("ecom_items", [])]
        for uid, o in found:
            if o and uid not in seen:
                seen.add(uid)
                out.append(dict(o, cities=[city["id"]]))
    if errors > len(QUERIES) // 2:
        raise RuntimeError(f"{errors}/{len(QUERIES)} queries failed")
    return out


KROGER = "https://api.kroger.com/v1"


def kroger_offer(p, utc):
    """One Kroger Products API item: shelf price, or the promo price (is_promo) while Kroger runs one."""
    it = (p.get("items") or [{}])[0]
    pr = it.get("price") or {}
    regular, promo = pr.get("regular") or 0, pr.get("promo") or 0
    if not p.get("description") or regular <= 0:
        return None
    on_sale = 0 < promo < regular
    until = None
    if on_sale and pr.get("expirationDate"):
        until = (_date(pr["expirationDate"]["value"]) + datetime.timedelta(hours=utc)).date().isoformat()
    img = next((s["url"] for i in p.get("images", []) if i.get("perspective") == "front"
                for s in i.get("sizes", []) if s.get("size") == "medium"), "")
    return {"name": f"{p['description']} {it.get('size', '')}".strip(), "store": "kroger", "brand": p.get("brand") or "",
            "price": promo if on_sale else regular, "deal": "", "per": "", "was": regular if on_sale else None,
            "until": until, "img": img, "l1": "", "l2": "", "is_promo": on_sale}


def _kroger_token(cid, secret):
    auth = base64.b64encode(f"{cid}:{secret}".encode()).decode()
    req = urllib.request.Request(f"{KROGER}/connect/oauth2/token", data=b"grant_type=client_credentials&scope=product.compact",
                                 headers={"Authorization": "Basic " + auth, "Content-Type": "application/x-www-form-urlencoded"})
    with urllib.request.urlopen(req, timeout=30) as r:
        return json.load(r)["access_token"]


def fetch_kroger(city, get=None, pause=0.3):
    """Everyday shelf prices (and Kroger's own promos) at the Kroger store nearest the city ZIP."""
    if get is None:
        h = {"Authorization": "Bearer " + _kroger_token(os.environ["KROGER_CLIENT_ID"], os.environ["KROGER_CLIENT_SECRET"]),
             "Accept": "application/json"}
        get = lambda url: json.load(urllib.request.urlopen(urllib.request.Request(url, headers=h), timeout=30))
    loc = get(f"{KROGER}/locations?filter.zipCode.near={city['zip']}&filter.limit=1&filter.chain=KROGER")["data"][0]["locationId"]
    out, seen, errors = [], set(), 0
    for q in QUERIES:
        try:
            data = get(f"{KROGER}/products?filter.term={urllib.parse.quote(q)}&filter.locationId={loc}&filter.limit=10")["data"]
        except Exception:
            errors += 1
            continue
        finally:
            time.sleep(pause)
        for p in data:
            o = kroger_offer(p, city["utc"])
            if o and p.get("productId") not in seen:
                seen.add(p.get("productId"))
                out.append(dict(o, cities=[city["id"]]))
    if errors > len(QUERIES) // 2:
        raise RuntimeError(f"{errors}/{len(QUERIES)} queries failed")
    return out


def _load():
    stores = json.loads((DOCS / "stores.json").read_text("utf-8"))
    merchants = {mid: s["id"] for s in stores for mid in s["flipp"]}
    cities = json.loads((DOCS / "cities.json").read_text("utf-8"))
    out = {f"flipp:{c['id']}": functools.partial(fetch_city, c, merchants) for c in cities}
    if os.environ.get("KROGER_CLIENT_ID") and os.environ.get("KROGER_CLIENT_SECRET"):  # set as GitHub secrets
        kroger = next(s for s in stores if s["id"] == "kroger")["cities"].split()
        out.update({f"kroger:{c['id']}": functools.partial(fetch_kroger, c) for c in cities if c["id"] in kroger})
    return out


ALL = _load()
