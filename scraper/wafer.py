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

BRANDS = ["Great Value", "Kirkland Signature", "Publix", "Tyson", "Fairlife", "Chobani", "Good & Gather",
          "Market Pantry", "Member's Mark", "Simply Nature", "Happy Farms", "Winn-Dixie", "Know & Love", "Kroger",
          "Simple Truth", "Private Selection", "H-E-B", "Wegmans", "Trader Joe's", "Coca-Cola", "Pepsi", "Tide",
          "Bounty", "Charmin", "Dove", "Colgate", "Boar's Head", "Ben & Jerry's", "Land O Lakes", "Horizon Organic",
          "Oscar Mayer", "Hillshire Farm", "Dr Pepper", "Head & Shoulders", "Old Spice", "Eggland's Best",
          "Vital Farms", "Nature's Own", "Dave's Killer Bread", "Sara Lee", "Baker's Corner", "Friendly Farms",
          "Ocean Spray", "Minute Maid", "Poland Spring", "Red Bull", "Blue Bell", "Haagen-Dazs", "Cheez-It",
          "Lay's", "M&M's", "Reese's", "Hershey's", "Kellogg's", "General Mills", "Maxwell House", "Dunkin'",
          "Planet Oat", "Monster", "Celsius", "Gatorade", "Lactaid", "Tillamook", "Sargento", "Philadelphia",
          "Well Market", "Canada Dry", "Cafe Bustelo", "Nature Valley", "Pepperidge Farm", "Arm & Hammer",
          "Mountain Dew", "Irish Spring", "Ocean's Halo", "Gold Emblem", "Boulder Canyon", "Simply Orange"]
_BRAND_RX = [(re.compile(r"(?<![\w'])" + re.escape(b) + r"(?![\w'])", re.I), b) for b in BRANDS]
# First words that describe the product, not who makes it.
_GENERIC = set("whole fresh large small medium jumbo mini baby boneless skinless organic ground all natural sweet red green "
               "yellow white black assorted select sliced shredded chunk frozen family value premium extra lean seedless "
               "navel gala russet roma hass sharp mild grade cage free bone in on half 2 1 lowfat fat nonfat reduced "
               "unsweetened sparkling spring purified bag box loose bunch pint quart dozen beef chicken pork "
               "diet lemon lime mango coconut vanilla pineapple cold brown mocha seasonal iced hot sweetened".split())
# Words that make a different product even when the rest of the name matches (Diet vs regular Mountain Dew).
_VARIANT = set("diet zero light lite decaf decaffeinated unsweetened sugar free organic sensitive lactose 2 1 skim "
               "whole nonfat lowfat reduced spicy mild hot".split())
_STOP = set("a an and or of the with in for each ea drink drinks can cans bottle bottles single pack packs pk pkg ct count "
            "oz fl lb lbs gal gallon size value original regular classic select assorted varieties variety".split())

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


def brand_of(name, given=""):
    """Brand: a known brand in the name, else the source's brand, else the name's first word.

    shortcut: the first-word fallback misnames some brands (e.g. "Boar's"), extend BRANDS when one shows up wrong.
    """
    plain = name.replace(".", "")  # "Dr. Pepper" -> "Dr Pepper"
    for rx, b in _BRAND_RX:
        if rx.search(plain):
            return b
    if given:
        return given.strip()
    m = re.match(r"([A-Za-z][\w'&-]*)(?:\s+([A-Za-z][\w'&-]*))?", plain)
    if not m or m.group(1).lower() in _GENERIC:
        return "Other"
    # Short first words are half a name: "La Croix", "Del Monte".
    words = [m.group(1)] + ([m.group(2)] if len(m.group(1)) <= 3 and m.group(2) else [])
    return " ".join(w[:1].upper() + w[1:].lower() for w in words)  # str.title() would write "Campbell'S"


def tokens(name):
    """Words that tell one product from another: no sizes, no filler like "can" or "original"."""
    s = _SIZE.sub(" ", name.lower())
    return frozenset(w for w in re.sub(r"[^a-z0-9 ]+", " ", s).split() if w not in _STOP and not w.isdigit())


def _sizes_fit(a, b):
    """Same size; a name without a size only matches another without one, so a 24 pack never ranks against one can."""
    return a.replace("fl oz", "oz") == b.replace("fl oz", "oz")  # flyers write drinks as "oz" or "fl oz"


def group(rows):
    """Set "g" on each row: rows of one product from different stores share a group, so they are compared.

    Same category, same per-lb pricing, fitting sizes and at least 60% of their words in common (Jaccard).
    """
    reps = {}  # (cat, per, brand) -> [(tokens, size, group key)]
    for o in sorted(rows, key=lambda o: o["key"]):
        t = tokens(o["name"]) - tokens(o.get("brand", ""))  # brand words would make every product of a brand look alike
        bucket = reps.setdefault((o["cat"], o["per"], o.get("brand", "").lower()), [])
        for rt, rsize, g in bucket:
            if (_sizes_fit(rsize, o["size"]) and not (t ^ rt) & _VARIANT
                    and len(t & rt) / max(len(t | rt), 1) >= 0.6):
                o["g"] = g
                break
        else:
            o["g"] = o["key"]
            bucket.append((t, o["size"], o["key"]))
    return rows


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
            "size": size_of(name), "cat": cat, "brand": brand_of(name, raw.get("brand", "")),
            "until": raw.get("until"), "img": raw.get("img", ""),
            "is_promo": raw.get("is_promo", True) is not False, "src": src, "cities": raw.get("cities")}


def cities_of(store, all_cities):
    c = store["cities"]
    return set(all_cities) if c == "all" else set(c.split())


def write(offers, stores, all_cities, failed, today):
    """One file per city: only stores with a branch there; a failed source keeps its offers from the last run."""
    out = DOCS / "offers"
    out.mkdir(exist_ok=True)
    brands = {}  # category -> brand -> offer count, across all cities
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
        for o in rows:  # rows kept from before this field existed
            o.setdefault("brand", brand_of(o["name"]))
        group(rows)
        for o in rows:
            brands.setdefault(o["cat"], {}).setdefault(o["brand"], 0)
            brands[o["cat"]][o["brand"]] += 1
        path.write_text(json.dumps({"updated": today, "offers": rows}, ensure_ascii=False, separators=(",", ":")), "utf-8")
    # Most-offered brands first, so the Preferred Brands list starts with the ones that matter.
    ranked = {c: [b for b, _ in sorted(bs.items(), key=lambda x: (-x[1], x[0].lower()))] for c, bs in sorted(brands.items())}
    (DOCS / "brands.json").write_text(json.dumps(ranked, ensure_ascii=False, separators=(",", ":")), "utf-8")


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
