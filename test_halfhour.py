"""Half-hour patch tests: accessory gate, slot dedup, tiered polling."""
import json
import os
import tempfile
import unittest

import catalog_v2
import hunt
from accessory_filter import is_accessory
from strict_filter import reject_reason, recheck
from test_strict_filter import BASE, NOW


class AccessoryGate(unittest.TestCase):
    def test_single_cable_and_selfie_stick_rejected(self):
        for t in ["IE200 リケーブル", "DJI 自撮り棒", "耳机线", "自拍杆"]:
            self.assertEqual(reject_reason(dict(BASE, title=t), NOW),
                             "accessory_only", t)

    def test_full_device_kept(self):
        self.assertIsNone(reject_reason(
            dict(BASE, title="Sony WH-1000XM5 ヘッドホン 本体"), NOW))
        self.assertFalse(is_accessory({"title": "DJI Osmo Pocket 3 本体"}))

    def test_bundle_needs_detail_confirmation(self):
        item = dict(BASE, title="DJI Osmo Pocket 3 自撮り棒付き")
        self.assertEqual(reject_reason(item, NOW), "accessory_only")
        self.assertIsNone(reject_reason(
            dict(item, device_confirmed=True), NOW))

    def test_recheck_refreshes_flags(self):
        stale = dict(BASE, title="DJI Osmo Pocket 3 自撮り棒付き",
                     device_confirmed=True)
        facts = dict(BASE, title=stale["title"], device_confirmed=False,
                     accessory_only=True)
        self.assertIsNone(recheck(stale, lambda url: facts, NOW))

    def test_bose_qc45_still_passes_anker_blocked(self):
        self.assertIsNone(reject_reason(dict(BASE, title="BOSE QC45"), NOW))
        self.assertEqual(reject_reason(
            dict(BASE, title="Anker Soundcore Space Q45"), NOW), "blacklist")
        self.assertEqual(reject_reason(
            dict(BASE, title="Sony WF-1000XM5"), NOW), "blacklist")


class HalfHourSlots(unittest.TestCase):
    def test_slot_key(self):
        self.assertEqual(hunt.halfhour_slot(0), 0)
        self.assertEqual(hunt.halfhour_slot(1799), 0)
        self.assertEqual(hunt.halfhour_slot(1800), 1)
        # PC :08 and cron :13 share a slot; :38/:43 share the next.
        base = 1765000000 // 3600 * 3600
        self.assertEqual(hunt.halfhour_slot(base + 8 * 60),
                         hunt.halfhour_slot(base + 13 * 60))
        self.assertEqual(hunt.halfhour_slot(base + 38 * 60),
                         hunt.halfhour_slot(base + 43 * 60))

    def test_scan_slot_dedup_only_after_success(self):
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "scan_slot.json")
            self.assertFalse(hunt.scan_slot_done(100, path))
            hunt.record_scan_slot(100, path)
            self.assertTrue(hunt.scan_slot_done(100, path))
            self.assertFalse(hunt.scan_slot_done(101, path))
            with open(path, "w") as f:
                json.dump({"slot": 100, "status": "failed"}, f)
            self.assertFalse(hunt.scan_slot_done(100, path))

    def test_tiered_polling_halfhour(self):
        # Core/priority groups every slot.
        for slot in range(4):
            self.assertTrue(hunt.group_due("WH-1000XM5", slot))
        # Original 3h group: exactly once per 6 slots.
        hits = [s for s in range(12) if hunt.group_due("RTX 5070", s)]
        self.assertEqual(len(hits), 2)
        # Catalog 6h group: exactly once per 12 slots.
        name = next(m.name for m in catalog_v2.MODELS if m.period == 6)
        hits = [s for s in range(24) if catalog_v2.due(name, s)]
        self.assertEqual(len(hits), 2)
        # Catalog 3h group: once per 6 slots.
        name3 = next(m.name for m in catalog_v2.MODELS if m.period == 3)
        hits = [s for s in range(12) if catalog_v2.due(name3, s)]
        self.assertEqual(len(hits), 2)


if __name__ == "__main__":
    unittest.main()
