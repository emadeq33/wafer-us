import datetime
import json
import pathlib
import tempfile
import unittest
from unittest import mock

import sources
import wafer

NOW = datetime.datetime(2026, 12, 8, 15, tzinfo=datetime.timezone.utc)
MERCH = {2415: "winndixie", 2361: "publix", 2467: "heb"}
STORES = {s["id"]: s for s in json.loads((wafer.DOCS / "stores.json").read_text("utf-8"))}
CITIES = [c["id"] for c in json.loads((wafer.DOCS / "cities.json").read_text("utf-8"))]


def item(**kw):
    it = {"id": 1, "merchant_id": 2415, "name": "Fairlife Ultra Filtered Milk", "current_price": 9,
          "pre_price_text": None, "post_price_text": None, "original_price": None,
          "valid_from": "2026-12-02T05:00:00+00:00", "valid_to": "2026-12-16T04:59:59+00:00", "_L1": "", "_L2": ""}
    it.update(kw)
    return it


class ItemOffer(unittest.TestCase):
    def test_multi_buy_is_divided(self):
        for pre in ("2/", "final price 2/", "SALE 2 for"):
            o = sources.item_offer(item(pre_price_text=pre), MERCH, NOW, -5)
            self.assertEqual((o["price"], o["deal"]), (4.5, "2 for $9"), pre)

    def test_per_lb_kept_apart(self):
        o = sources.item_offer(item(name="Chicken Breast", current_price=1.99, post_price_text="/LB."), MERCH, NOW, -5)
        self.assertEqual(o["per"], "lb")
        self.assertNotEqual(wafer.key_of("Chicken Breast", "lb"), wafer.key_of("Chicken Breast"))

    def test_no_price_bogo_case_dropped(self):
        for kw in ({"current_price": None}, {"pre_price_text": "Buy 1 Get 1 FREE*"}, {"post_price_text": "cs"},
                   {"post_price_text": "off"}, {"merchant_id": 9999}):
            self.assertIsNone(sources.item_offer(item(**kw), MERCH, NOW, -5), kw)

    def test_future_and_past_ads_dropped(self):
        self.assertIsNone(sources.item_offer(item(valid_from="2026-12-09T05:00:00+00:00"), MERCH, NOW, -5))
        self.assertIsNone(sources.item_offer(item(valid_to="2026-12-08T04:59:59+00:00"), MERCH, NOW, -5))

    def test_until_is_local_date(self):
        self.assertEqual(sources.item_offer(item(), MERCH, NOW, -5)["until"], "2026-12-15")

    def test_promo_and_shelf_tagged(self):
        self.assertTrue(sources.item_offer(item(), MERCH, NOW, -5)["is_promo"])
        e = {"merchant_id": 2415, "name": "Monster Energy 16 oz", "current_price": 2.79, "global_id": "g1"}
        o = sources.ecom_offer(e, MERCH)
        self.assertEqual((o["is_promo"], o["price"], o["until"]), (False, 2.79, None))
        self.assertIsNone(sources.ecom_offer(dict(e, merchant_id=9999), MERCH))
        c = wafer.clean(dict(o, store="publix"), STORES)
        self.assertEqual((c["is_promo"], c["cat"]), (False, "beverages"))
        got = sources.fetch_city({"id": "x", "zip": "1", "utc": -5}, MERCH, pause=0,
                                 get=lambda u: {"items": [item()], "ecom_items": [e]})
        self.assertEqual(sorted(o["is_promo"] for o in got), [False, True])

    def test_kroger_regular_and_promo(self):
        p = {"productId": "1", "description": "Monster Energy Original Energy Drink Can",
             "items": [{"size": "1 can / 16 fl oz", "price": {"regular": 3.59}}]}
        o = sources.kroger_offer(p, -6)
        self.assertEqual((o["price"], o["is_promo"], o["was"], wafer.size_of(o["name"])), (3.59, False, None, "16 fl oz"))
        p["items"][0]["price"] = {"regular": 25.99, "promo": 24.99, "expirationDate": {"value": "2026-12-16T05:59:59Z"}}
        o = sources.kroger_offer(p, -6)
        self.assertEqual((o["price"], o["is_promo"], o["was"], o["until"]), (24.99, True, 25.99, "2026-12-15"))
        got = sources.fetch_kroger({"id": "houston", "zip": "77002", "utc": -6}, pause=0,
                                   get=lambda u: {"data": [{"locationId": "1"}]} if "/locations" in u else {"data": [p]})
        self.assertEqual(len(got), 1)

    def test_city_raises_when_most_queries_fail(self):
        def bad(url):
            raise OSError("down")
        with self.assertRaises(RuntimeError):
            sources.fetch_city({"id": "x", "zip": "1", "utc": -5}, MERCH, get=bad, pause=0)


class Clean(unittest.TestCase):
    def test_units_and_brands(self):
        self.assertEqual(wafer.size_of("Milk 1 Gallon"), "1 gal")
        self.assertEqual(wafer.size_of("Juice 52 fl. oz"), "52 fl oz")
        self.assertEqual(wafer.size_of("Coke 12 Pk"), "12 pack")
        self.assertEqual(wafer.size_of("Eggs 18 ct"), "18 ct")
        self.assertEqual(wafer.tidy("GREAT VALUE® Whole Milk†"), "Great Value Whole Milk")

    def test_categories(self):
        self.assertEqual(wafer.cat_of("Jif Peanut Butter"), "pantry")
        self.assertEqual(wafer.cat_of("Hershey's Milk Chocolate"), "snacks")
        self.assertEqual(wafer.cat_of("Bounty Paper Towels"), "household")
        self.assertEqual(wafer.cat_of("Samsung TV"), "")

    def test_unknown_store_and_non_grocery_dropped(self):
        self.assertIsNone(wafer.clean({"name": "Milk", "store": "nope", "price": 3}, STORES))
        self.assertIsNone(wafer.clean({"name": "Samsung TV", "store": "target", "price": 300}, STORES))
        self.assertEqual(wafer.clean({"name": "Milk", "store": "target", "price": 3}, STORES)["cat"], "dairy")


class Group(unittest.TestCase):
    def row(self, name, store):
        return wafer.clean({"name": name, "store": store, "price": 3}, STORES)

    def test_same_product_across_stores(self):
        a = self.row("Monster Energy Original Energy Drink Can 1 can / 16 fl oz", "kroger")
        b = self.row("MONSTER Energy Drink 16 oz Can", "target")
        multi = self.row("Monster Energy Original 12 pk / 16 fl oz", "costco")
        other = self.row("Monster Energy Ultra Paradise 16 fl oz", "publix")
        dew, diet = self.row("Mountain Dew Soda 12 pk", "kroger"), self.row("Mountain Dew Diet Soda 12-Pack", "cvs")
        wafer.group([a, b, multi, other, dew, diet])
        self.assertNotEqual(dew["g"], diet["g"])
        self.assertEqual(a["g"], b["g"])
        self.assertNotEqual(a["g"], multi["g"])  # a 12 pack never ranks against one can
        self.assertNotEqual(a["g"], other["g"])

    def test_brands(self):
        self.assertEqual(wafer.brand_of("Boar's Head Chipotle Gouda"), "Boar's Head")
        self.assertEqual(wafer.brand_of("Pasturebird Chicken Breasts"), "Pasturebird")
        self.assertEqual(wafer.brand_of("Some Milk", "Kroger"), "Kroger")


class Write(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.p = mock.patch.object(wafer, "DOCS", pathlib.Path(self.tmp.name))
        self.p.start()

    def tearDown(self):
        self.p.stop()
        self.tmp.cleanup()

    def read(self, city):
        return json.loads((wafer.DOCS / "offers" / f"{city}.json").read_text("utf-8"))["offers"]

    def offer(self, store, src="flipp:jacksonville", city="jacksonville", until="2026-12-15"):
        return wafer.clean({"name": "Whole Milk", "store": store, "price": 3, "until": until, "cities": [city]}, STORES, src)

    def test_whitelist_keeps_heb_and_wegmans_out_of_jacksonville(self):
        rows = [self.offer("heb"), self.offer("wegmans"), self.offer("kroger"), self.offer("publix"), self.offer("publix")]
        wafer.write(rows, STORES, CITIES, set(), "2026-12-08")
        self.assertEqual([o["store"] for o in self.read("jacksonville")], ["publix"])  # duplicate collapsed
        self.assertEqual(self.read("houston"), [])  # an offer tagged for Jacksonville never leaks elsewhere
        self.assertEqual(json.loads((wafer.DOCS / "brands.json").read_text("utf-8")), {"dairy": ["Other"]})

    def test_failed_source_keeps_yesterday(self):
        wafer.write([self.offer("publix"), self.offer("aldi", until="2026-12-07")], STORES, CITIES, set(), "2026-12-07")
        wafer.write([], STORES, CITIES, {"flipp:jacksonville"}, "2026-12-08")
        self.assertEqual([o["store"] for o in self.read("jacksonville")], ["publix"])  # expired one dropped


if __name__ == "__main__":
    unittest.main()
