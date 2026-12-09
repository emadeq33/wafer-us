"""Daily offers job for Wafer US: runs every source, cleans the offers, writes docs/offers/<city>.json.

Each source is a function in sources.py that returns a list of raw offers:
  {"name": str, "store": store id, "price": float (one unit, pre-tax), "deal": "2 for $9"|"", "per": "lb"|"",
   "was": float|None, "until": "YYYY-MM-DD"|None, "img": str, "l1"/"l2": Flipp category, "cities": [city ids]}
A source that fails, or returns nothing, is skipped; the city files then keep that source's offers from the last run.
A store is written to a city only when stores.json lists that city for it.
"""
import datetime
import json
import pathlib
import re
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
DOCS = ROOT / "docs"

BRANDS = ["Great Value", "Kirkland Signature", "Kirkland", "Publix", "Tyson", "Fairlife", "Chobani", "Good & Gather",
          "Market Pantry", "Member's Mark", "Simply Nature", "Happy Farms", "Winn-Dixie", "Know & Love", "Kroger",
          "H-E-B", "Wegmans", "Trader Joe's", "Coca-Cola", "Pepsi", "Tide", "Bounty", "Charmin", "Dove", "Colgate"]
_BRAND_RX = [(re.compile(r"\b" + re.escape(b) + r"\b", re.I), b) for b in BRANDS]

# Checked in order: the first match wins, so "milk chocolate" is a snack before it can be dairy.
CATS = [
    ("household", r"paper towel|toilet|tissue|detergent|dish soap|dishwasher|trash bag|bleach|cleaner|wipes|foil|napkin|sponge|laundry"),
    ("personal", r"shampoo|conditioner|toothpaste|toothbrush|body wash|deodorant|soap|lotion|razor|mouthwash|diaper"),
    ("snacks", r"chips|cookie|cracker|candy|chocolate|popcorn|pretzel|snack|ice cream|gummies|nuts\b|doritos|oreo"),
    ("beverages", r"\bwater\b|soda|juice|coffee|tea\b|cola|pepsi|sprite|gatorade|lemonade|drink|beverage|kombucha|energy|celsius|red bull"),
    ("dairy", r"milk|egg|(?<!peanut )butter|cheese|yogurt|cream|creamer|sour cream"),
    ("meat", r"chicken|beef|steak|pork|bacon|sausage|turkey|ham\b|salmon|shrimp|fish|tilapia|cod\b|crab|lobster|meatball|wings|ribs|roast"),
    ("produce", r"banana|apple|strawberr|blueberr|grape|orange|lemon|lime|avocado|tomato|potato|onion|lettuce|salad|"
                r"spinach|carrot|pepper|cucumber|broccoli|berries|melon|pineapple|mango|peach|pear|celery|produce|herbs"),
    ("pantry", r"rice|pasta|cereal|flour|sugar|peanut butter|oil|soup|sauce|beans|bread|tortilla|oats|oatmeal|spaghetti|"
               r"noodle|broth|canned|ketchup|mayo|mustard|honey|syrup|jelly|jam|spice|salt|tuna|stuffing|baking"),
]
_CATS = [(c, re.compile(rx, re.I)) for c, rx in CATS]

_UNITS = [("fl oz", r"fl\.?\s*oz"), ("oz", r"oz|ounces?"), ("lb", r"lbs?|pounds?"), ("gal", r"gal(?:lons?)?"),
          ("ct", r"ct|count"), ("pack", r"pk|packs?")]
_SIZE = re.compile(r"(\d+(?:\.\d+)?)\s*-?\s*(" + "|".join(rx for _, rx in _UNITS) + r")\.?(?![a-z])", re.I)


def tidy(name):
    """Flyer name cleaned: trademark marks and footnote symbols removed, known brands in their own spelling."""
    s = re.sub(r"[®™†‡*]", "", name)
    s = " ".join(s.split())
    for rx, b in _BRAND_RX:
        s = rx.sub(b, s)
    return s


def key_of(name, per=""):
    """Matching key: lower-case words only, so the same product groups across stores; per-lb kept apart."""
    k = " ".join(re.sub(r"[^a-z0-9 ]+", " ", name.lower()).split())
    return k + ("|lb" if per else "")


def size_of(name):
    """Standard US size from a name, e.g. "Milk 1 Gallon" -> "1 gal", "Coke 12 Pk" -> "12 pack"; "" if none."""
    m = _SIZE.search(name)
    if not m:
        return ""
    unit = next(u for u, rx in _UNITS if re.fullmatch(rx, m.group(2), re.I))
    return f"{float(m.group(1)):g} {unit}"


def cat_of(name, l1="", l2=""):
    for c, rx in _CATS:
        if rx.search(name):
            return c
    if l2 == "Beverages":
        return "beverages"
    return "pantry" if l1.startswith("Food") else ""


def clean(raw, stores, src=""):
    """One raw offer checked and shaped for the site, or None when it is not usable."""
    try:
        price = float(raw["price"])
        was = float(raw["was"]) if raw.get("was") else None
    except (KeyError, TypeError, ValueError):
        return None
    name = tidy(str(raw.get("name", "")))
    cat = cat_of(name, raw.get("l1", ""), raw.get("l2", ""))
    # Strict whitelist: only stores in stores.json, only grocery categories.
    if not name or raw.get("store") not in stores or not cat or not 0 < price < 10000:
        return None
    per = raw.get("per", "")
    return {"name": name, "key": key_of(name, per), "store": raw["store"], "price": round(price, 2),
            "was": round(was, 2) if was and was > price else None, "deal": raw.get("deal", ""), "per": per,
            "size": size_of(name), "cat": cat, "until": raw.get("until"), "img": raw.get("img", ""),
            "is_promo": raw.get("is_promo", True) is not False, "src": src, "cities": raw.get("cities")}


def cities_of(store, all_cities):
    c = store["cities"]
    return set(all_cities) if c == "all" else set(c.split())


def write(offers, stores, all_cities, failed, today):
    """One file per city: only stores with a branch there; a failed source keeps its offers from the last run."""
    out = DOCS / "offers"
    out.mkdir(exist_ok=True)
    for city in all_cities:
        old = []
        path = out / f"{city}.json"
        if failed and path.exists():
            old = [o for o in json.loads(path.read_text("utf-8"))["offers"]
                   if o.get("src") in failed and not (o["until"] and o["until"] < today)
                   and o["store"] in stores and city in cities_of(stores[o["store"]], all_cities)]
        mine = [o for o in offers
                if o["store"] in stores and city in cities_of(stores[o["store"]], all_cities)
                and (not o["cities"] or city in o["cities"])
                and not (o["until"] and o["until"] < today)]
        rows = [{k: v for k, v in o.items() if k != "cities"} for o in mine] + old
        rows.sort(key=lambda o: (o["key"], o["price"]))
        seen = set()  # the same product in two overlapping ads: keep the store's lowest price once
        rows = [o for o in rows if (o["store"], o["key"]) not in seen and not seen.add((o["store"], o["key"]))]
        path.write_text(json.dumps({"updated": today, "offers": rows}, ensure_ascii=False, separators=(",", ":")), "utf-8")


def main():
    import sources
    stores = {s["id"]: s for s in json.loads((DOCS / "stores.json").read_text("utf-8"))}
    all_cities = [c["id"] for c in json.loads((DOCS / "cities.json").read_text("utf-8"))]
    today = datetime.date.today().isoformat()
    offers, failed = [], set()
    for src, fetch in sources.ALL.items():
        try:
            got = [o for o in (clean(r, stores, src) for r in fetch()) if o]
            if not got:  # a changed API parses to nothing; treat it as broken, not as "no offers"
                raise ValueError("no offers parsed")
            offers += got
            print(f"{src}: {len(got)} offers")
        except Exception as e:  # one broken city must not stop the others
            failed.add(src)
            print(f"{src}: failed: {e}", file=sys.stderr)
    write(offers, stores, all_cities, failed, today)


if __name__ == "__main__":
    main()
