"""Regression tests for strict detail gating (2026-12-12).

Samples mirror the three platforms' real detail-page structure:
structured product availability/price metadata plus the 商品の状態 grade.
"""
import unittest
from datetime import datetime, timezone

import hunt
import report
import report_adapter
import send_report
from strict_filter import reject_reason

NOW = datetime.now(timezone.utc).isoformat()
PAD = "商品説明です。" * 40


def page(availability=None, price=None, condition=None, extra=""):
    meta = ""
    if availability is not None:
        meta += f'<meta property="product:availability" content="{availability}">'
    if price is not None:
        meta += (f'<meta property="product:price:amount" content="{price}">'
                 '<meta property="product:price:currency" content="JPY">')
    text = PAD + extra
    if condition is not None:
        text += f" 商品の情報 商品の状態 {condition} 配送料の負担 送料込み"
    return meta, text


REC = {"site": "mercari", "group": "WH-1000XM5",
       "title": "SONY WH-1000XM5 本体", "price_jpy": 15000,
       "url": "https://jp.mercari.com/item/m123"}


class ParseFacts(unittest.TestCase):
    def facts(self, **kw):
        html, text = page(**kw)
        return hunt.parse_detail_facts(REC["url"], html, text)

    def test_mercari_instock_good(self):
        f = self.facts(availability="in stock", price="15500",
                       condition="目立った傷や汚れなし")
        self.assertIs(f["available"], True)
        self.assertEqual(f["price_jpy"], 15500)
        self.assertEqual(f["condition"], "目立った傷や汚れなし")

    def test_rakuma_yaya_condition(self):
        f = self.facts(availability="in stock", price="8000",
                       condition="やや傷や汚れあり")
        self.assertEqual(f["condition"], "やや傷や汚れあり")

    def test_paypay_sold_jsonld(self):
        html = ('{"@type":"Product","offers":{"price":"12800",'
                '"priceCurrency":"JPY",'
                '"availability":"https://schema.org/OutOfStock"}}')
        f = hunt.parse_detail_facts(REC["url"], html, PAD + " 商品の状態 未使用に近い")
        self.assertIs(f["available"], False)
        self.assertEqual(f["price_jpy"], 12800)

    def test_unknown_availability_not_inferred(self):
        f = self.facts(price="10000", condition="未使用に近い")
        self.assertIsNone(f["available"])  # never inferred from absence

    def test_unknown_condition(self):
        f = self.facts(availability="in stock", price="10000")
        self.assertIsNone(f["condition"])

    def test_recommendations_do_not_pollute(self):
        html, text = page(availability="in stock", price="15000",
                          condition="目立った傷や汚れなし",
                          extra=" この商品を見ている人におすすめ ジャンク品 sold")
        f = hunt.parse_detail_facts(REC["url"], html, text)
        self.assertNotIn("ジャンク", f["_segment"])


def item(**kw):
    base = {"category": "WH-1000XM5", "title": "SONY WH-1000XM5 本体",
            "price": 15000, "reference": 22000, "currency": "JPY",
            "eligible": True, "available": True,
            "condition": "目立った傷や汚れなし", "detail_checked": True,
            "detail_checked_at": NOW,
            "url": "https://jp.mercari.com/item/m123"}
    base.update(kw)
    return base


def render(items, stats=None):
    return report.render({
        "run_id": "test", "finished_at": "2026-12-12 01:00",
        "status": "ok", "searched_count": 100, "new_count": 0,
        "drop_count": 0, "platforms": {}, "items": items,
        "strict_stats": stats or {"checked": 4, "qualified": 1,
                                  "condition": 1, "sold": 1, "unknown": 1}})


class ReportGate(unittest.TestCase):
    def test_only_qualified_shown(self):
        out = render([item(),
                      item(url="https://jp.mercari.com/item/m2",
                           condition="やや傷や汚れあり"),
                      item(url="https://jp.mercari.com/item/m3",
                           available=False),
                      item(url="https://jp.mercari.com/item/m4",
                           available=None, condition=None)])
        self.assertIn("m123", out)
        for bad in ("m2", "m3", "m4"):
            self.assertNotIn(f"/item/{bad}", out)
        self.assertIn("成色淘汰: 1", out)
        self.assertIn("已售淘汰: 1", out)

    def test_zero_qualified_normal_report(self):
        out = render([item(condition="傷や汚れあり")],
                     {"checked": 1, "qualified": 0, "condition": 1,
                      "sold": 0, "unknown": 0})
        self.assertIn("合格商品: 0件", out)
        self.assertNotIn("mercari.com/item", out)

    def test_search_instock_detail_sold_rejected(self):
        # Search said available; detail recheck says sold -> gate rejects.
        self.assertIsNotNone(reject_reason(item(available=False, sold=True)))


class AdapterGate(unittest.TestCase):
    LATEST = {
        "group_stats": [{"site": "rakuma", "group": "WH-1000XM5",
                         "count_usable": 10, "median_jpy": 22000}],
        "listings": [{"site": "rakuma", "group": "WH-1000XM5",
                      "title": "SONY WH-1000XM5 本体", "price_jpy": 15000,
                      "url": "https://item.fril.jp/abc"}],
        "site_status": {}, "bargains": [],
        "total_listings_parsed_usable": 10, "total_excluded_junk_parts": 2,
    }

    def test_all_rejected_zero_items(self):
        data = report_adapter.build(
            self.LATEST, {"bargains": []},
            recheck=lambda rec: (None, "condition"))
        self.assertEqual(data["items"], [])
        self.assertEqual(data["strict_stats"]["condition"], 1)
        self.assertEqual(data["strict_stats"]["qualified"], 0)

    def test_qualified_item_carries_evidence(self):
        def ok(rec):
            return ({**rec, "available": True,
                     "condition": "未使用に近い", "detail_checked": True,
                     "detail_checked_at": NOW, "price_jpy": 14800}, None)
        data = report_adapter.build(self.LATEST, {"bargains": []}, recheck=ok)
        self.assertEqual(len(data["items"]), 1)
        self.assertEqual(data["items"][0]["price"], 14800)
        self.assertIsNone(reject_reason(data["items"][0]))


class SendFallback(unittest.TestCase):
    def test_status_only_has_no_links(self):
        msg = send_report.status_only_message("2026-12-12 01")
        self.assertNotIn("http", msg)
        self.assertIn("覆盖不足", msg)


if __name__ == "__main__":
    unittest.main()
