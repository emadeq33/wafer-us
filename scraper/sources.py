"""Offer sources for Wafer US: Flipp's public flyer search, one source per city ZIP.

Each source returns raw offers (see wafer.py). Only items with a real shelf/flyer price are kept:
BOGO, "$X off", "starting at" and case (wholesale) prices are skipped, never guessed.
"""
import datetime
import functools
import json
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


def _load():
    stores = json.loads((DOCS / "stores.json").read_text("utf-8"))
    merchants = {mid: s["id"] for s in stores for mid in s["flipp"]}
    cities = json.loads((DOCS / "cities.json").read_text("utf-8"))
    return {f"flipp:{c['id']}": functools.partial(fetch_city, c, merchants) for c in cities}


ALL = _load()
