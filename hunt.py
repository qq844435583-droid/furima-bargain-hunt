#!/usr/bin/env python3
"""
Bargain hunter for Japanese flea markets, built on Scrapling (D4Vinci/Scrapling).

Sites (read-only, public listings, no login, no buying):
  - Rakuma  (ラクマ)        https://fril.jp/s?query=...&sort=created_at&order=desc
  - Mercari (メルカリ)      https://jp.mercari.com/search?keyword=...&sort=created_time&order=desc
  - PayPay Furima (PayPayフリマ) https://paypayfleamarket.yahoo.co.jp/search/...

Strategy:
  Fetcher (HTTP, curl_cffi impersonation) first.
  StealthyFetcher (Chromium) only as a one-shot fallback per site when the
  HTTP fetch returns blocked/empty -- in this sandbox the only Chromium is
  /opt/hatch/bin/hatch-chromium-sandbox, which has no outbound network, and
  downloading a Playwright Chromium is policy-blocked (403 from the CDN
  mirror), so the stealth fallback is expected to fail here and is recorded
  honestly in site_status instead of being retried for every query.

Bargain logic (tightened 2026-11-27 after main-chat re-verification):
  Per (site, model group) with >= MIN_GROUP (8) usable listings, compute the
  median price; flag listings priced <= 70% of the median ONLY.
  The old "absolute-low threshold" OR branch is REMOVED: it let junk and
  parts-only listings in (e.g. a ¥26,000 iPhone 13 that was actually back-
  cracked + non-genuine screen + water-damaged).
  A bargain candidate must also pass, in its title, the real model name
  AND 本体 (the device itself), and its detail-page description must not
  contain junk markers (ジャンク / 画面割れ / 非純正 / 水没 / ...).
  Candidates whose description cannot be fetched are NOT reported as
  bargains (unverified). Each record carries first_seen_at (this run's
  timestamp); the search pages do not reliably expose a listing time, so
  first_seen_at is the only age signal this script can record.
  Mercari: HTTP search is an empty SSR shell (signed API), so Mercari is
  fetched with a stealth browser session. From the runner's non-JP IP its
  prices render in USD; they are converted back to JPY with the run's live
  USD/JPY rate (user approved 2026-12-06: "just convert at the latest
  rate"). Conversion is only for candidate screening -- every Mercari
  candidate is re-verified in JPY on the real detail page (stealth fetch
  here, then the hook worker / patrols) before anything is reported.

Output: latest.json next to this script.
"""
import json
import os
import re
import statistics
import sys
import time
import urllib.parse
import urllib.request
from datetime import datetime, timezone

from scrapling.fetchers import Fetcher

from accessory_filter import is_accessory, BUNDLE as _ACC_BUNDLE, ONLY as _ACC_ONLY

HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(HERE, "latest.json")
MIN_GROUP = 8
BARGAIN_RATIO = 0.70

# ---------------------------------------------------------------- groups
# category -> list of (group name, search query). No absolute-low thresholds:
# the absolute-low OR branch was removed 2026-11-27 (it admitted junk).
GROUPS = [
    ("bluetooth_earphones", "AirPods Pro", "AirPods Pro"),
    ("bluetooth_earphones", "AirPods", "AirPods"),
    ("bluetooth_earphones", "WH-1000XM4", "WH-1000XM4"),
    ("bluetooth_earphones", "WH-1000XM4", "WH1000XM4"),
    ("bluetooth_earphones", "WH-1000XM5", "WH-1000XM5"),
    ("bluetooth_earphones", "WH-1000XM5", "WH1000XM5"),
    ("bluetooth_earphones", "WH-1000XM6", "WH-1000XM6"),
    ("bluetooth_earphones", "WH-1000XM6", "WH1000XM6"),
    ("bluetooth_earphones", "MOMENTUM 4", "MOMENTUM 4 Wireless"),
    ("bluetooth_earphones", "MOMENTUM 4", "MOMENTUM4"),
    ("bluetooth_earphones", "Bose QC Ultra", "Bose QuietComfort Ultra"),
    ("bluetooth_earphones", "Bose QC45", "Bose QuietComfort 45"),
    ("bluetooth_earphones", "Bose 700", "Bose Noise Cancelling Headphones 700"),
    ("bluetooth_earphones", "AirPods Max", "AirPods Max"),
    ("bluetooth_earphones", "Technics EAH-A800", "Technics EAH-A800"),
    # Priority groups: XM5 / MOMENTUM 4 (2026-12-08); Anker Q45 removed
    # 2026-12-09 at user request, Panasonic Technics AZ80/AZ100 added.
    ("bluetooth_earphones", "Technics EAH-AZ80", "Technics EAH-AZ80"),
    ("bluetooth_earphones", "Technics EAH-AZ80", "EAH-AZ80"),
    ("bluetooth_earphones", "Technics EAH-AZ100", "Technics EAH-AZ100"),
    ("bluetooth_earphones", "Technics EAH-AZ100", "EAH-AZ100"),
    ("game_consoles", "Nintendo Switch", "Nintendo Switch"),
    ("game_consoles", "PS5", "PS5 本体"),
    ("game_consoles", "Xbox Series S", "Xbox Series S 本体"),
    ("cameras", "Osmo Pocket 3", "Osmo Pocket 3"),
    ("cameras", "Osmo Pocket 3", "DJI Pocket 3"),
    ("smartphones", "iPhone 17", "iPhone 17 本体"),
    ("smartphones", "iPhone 17", "iPhone 17 Pro 本体"),
    ("tablets", "iPad", "iPad 本体"),
    ("smartphones", "Pixel 8", "Pixel 8"),
    # Added 2026-12-10 at user request: MacBook Pro M1 Max, 32GB or 64GB RAM.
    ("laptops", "MacBook Pro M1 Max 32GB", "MacBook Pro M1 Max 32GB"),
    ("laptops", "MacBook Pro M1 Max 64GB", "MacBook Pro M1 Max 64GB"),
    ("laptops", "MacBook Pro M1 Pro 32GB", "MacBook Pro M1 Pro 32GB"),
    # V2 P1 batch 1 (2026-12-10): period_hours=3 (see GROUP_PERIOD_HOURS).
    ("game_consoles", "Steam Deck OLED", "Steam Deck OLED"),
    ("game_consoles", "Switch 2", "Nintendo Switch 2 本体"),
    ("game_consoles", "PS5 Pro", "PS5 Pro 本体"),
    ("game_consoles", "Xbox Series X", "Xbox Series X 本体"),
    ("computers", "Mac mini M4", "Mac mini M4"),
    ("pc_parts", "RTX 4060 Ti 16GB", "RTX 4060 Ti 16GB"),
    ("pc_parts", "RTX 5070", "RTX 5070"),
    ("wired_earphones", "IE200", "Sennheiser IE200"),
    ("wired_earphones", "HD600", "Sennheiser HD600"),
    ("cameras", "Insta360 X4", "Insta360 X4"),
    ("vr", "Meta Quest 3", "Meta Quest 3"),
]
# V2 tiered polling: existing groups keep hourly (period 1); new groups
# default to every 3 hours, keyed on the JST hour slot. FORCE_ALL_GROUPS=1
# (workflow_dispatch input) runs everything for verification.
GROUP_PERIOD_HOURS = {
    "Steam Deck OLED": 3, "Switch 2": 3, "PS5 Pro": 3, "Xbox Series X": 3,
    "Mac mini M4": 3, "RTX 4060 Ti 16GB": 3, "RTX 5070": 3,
    "IE200": 3, "HD600": 3, "Insta360 X4": 3, "Meta Quest 3": 3,
}
# FURIMA_CATALOG_V2_PATCH_1
import catalog_v2
import v2_features
catalog_v2.install_groups(GROUPS, GROUP_PERIOD_HOURS, {})

def halfhour_slot(epoch=None):
    """UTC epoch // 1800 -- the shared half-hour scan/report slot key."""
    return int((time.time() if epoch is None else epoch) // 1800)


SCAN_SLOT_PATH = os.path.join(HERE, "state", "scan_slot.json")


def scan_slot_done(slot, path=None):
    """True only if this half-hour slot already had a SUCCESSFUL scan
    (persisted state committed by that run). A failed slot may retry."""
    try:
        with open(path or SCAN_SLOT_PATH, encoding="utf-8") as f:
            state = json.load(f)
    except Exception:
        return False
    return state.get("slot") == slot and state.get("status") == "success"


def record_scan_slot(slot, path=None):
    path = path or SCAN_SLOT_PATH
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump({"slot": slot, "status": "success",
                   "finished_at": datetime.now(timezone.utc).isoformat()}, f)


def group_due(group, slot):
    """Tiered polling on half-hour slots: period-1 (priority/core)
    groups every 30 min; original 3h/6h groups every 6/12 slots,
    hash-staggered so they do not all land on the same slot."""
    if os.environ.get("FORCE_ALL_GROUPS") == "1":
        return True
    if group in catalog_v2.BY_NAME:
        return catalog_v2.due(group, slot)
    period_slots = GROUP_PERIOD_HOURS.get(group, 1) * 2
    if period_slots <= 2:
        return True
    import hashlib
    offset = int(hashlib.sha256(group.encode()).hexdigest()[:8], 16) % period_slots
    return slot % period_slots == offset

# Title must contain the real model name (case-insensitive) AND 本体.
MODEL_KEYWORDS = {
    "AirPods Pro": ["AirPods Pro"],
    "AirPods": ["AirPods"],
    "WH-1000XM4": ["WH-1000XM4", "WH1000XM4"],
    "WH-1000XM5": ["WH-1000XM5", "WH1000XM5"],
    "WH-1000XM6": ["WH-1000XM6", "WH1000XM6"],
    "MOMENTUM 4": ["MOMENTUM 4", "MOMENTUM4"],
    "Bose QC Ultra": ["QuietComfort Ultra", "QC Ultra"],
    "Bose QC45": ["QuietComfort 45", "QuietComfort45", "QC45"],
    "Bose 700": ["Headphones 700", "NC700", "NCH700"],
    "AirPods Max": ["AirPods Max"],
    "Technics EAH-A800": ["EAH-A800"],
    "Technics EAH-AZ80": ["EAH-AZ80", "AZ80"],
    "Technics EAH-AZ100": ["EAH-AZ100", "AZ100"],
    "Nintendo Switch": ["Nintendo Switch", "ニンテンドースイッチ", "Switch"],
    "PS5": ["PS5"],
    "Xbox Series S": ["Series S"],
    "Osmo Pocket 3": ["Pocket 3"],
    "iPhone 17": ["iPhone 17", "iPhone17"],
    "iPad": ["iPad"],
    "Pixel 8": ["Pixel 8"],
    "MacBook Pro M1 Max 32GB": ["M1 Max", "M1Max"],
    "MacBook Pro M1 Max 64GB": ["M1 Max", "M1Max"],
    "MacBook Pro M1 Pro 32GB": ["M1 Pro", "M1Pro"],
    "Steam Deck OLED": ["Steam Deck"],
    "Switch 2": ["Switch 2", "Switch2"],
    "PS5 Pro": ["PS5 Pro", "PS5Pro"],
    "Xbox Series X": ["Series X"],
    "Mac mini M4": ["Mac mini"],
    "RTX 4060 Ti 16GB": ["4060 Ti", "4060Ti"],
    "RTX 5070": ["5070"],
    "IE200": ["IE200", "IE 200"],
    "HD600": ["HD600", "HD 600"],
    "Insta360 X4": ["Insta360 X4", "X4"],
    "Meta Quest 3": ["Quest 3"],
}

MODEL_KEYWORDS.update({g: [g] for g in catalog_v2.BY_NAME if g not in MODEL_KEYWORDS})
# Description junk markers (checked on the detail page, not just the title).
# 画面割れ (cracked screen), 非純正 (non-genuine part), 水没 (water damage)
# are the ones that let a junk iPhone 13 through on the first run.
DESC_EXCLUDE_RE = re.compile(
    r"ジャンク|画面割れ|非純正|水没|故障|壊れ|破損|動作未確認|通電未確認|"
    r"難あり|訳あり|現状品|現状渡し|部品取り|修理前提|ノイズあり|ジャンク品|"
    r"イジェクト|たまに起こり|左耳.*聞こえ|聞こえにくい|"
    r"読み込み不可|読み込めな|読み取り不可|折れて|折れてい|スタンド.*折れ|"
    # User rule 2026-11-29: no worn-out wear parts on headphones --
    # peeling/flaking earpads or headband, hydrolysis peeling, missing screws.
    r"イヤーパッド.{0,12}(剥|脱落|ボロボロ)|パッド.{0,8}(剥がれ|剥落|脱落)|"
    r"ヘッドバンド.{0,12}(剥|脱落|ボロボロ)|加水分解|"
    r"ネジ.{0,6}(脱落|欠品|欠落)|ねじ.{0,6}(脱落|欠品|欠落)|"
    # User rule 2026-12-04, tightened 2026-12-10: only grades at or above
    # 目立った傷や汚れなし -- やや傷や汚れあり and worse are out too.
    r"目立った傷や汚れあり|やや傷や汚れあり|傷や汚れあり|全体的に状態が悪い|"
    r"目立つ傷|目立つキズ|傷が目立|"
    r"キズやスレあり(?!ません)|擦り傷|すり傷|へこみ|凹み|"
    r"for parts|junk",
    re.IGNORECASE,
)

# Titles that are junk / parts / incomplete -- never bargains.
EXCLUDE_RE = re.compile(
    r"ジャンク|部品|パーツ|ケースのみ|箱のみ|カバーのみ|充電器のみ|ケーブルのみ|"
    r"左耳のみ|右耳のみ|左耳だけ|右耳だけ|片耳|イヤーピースのみ|バンドのみ|"
    r"空箱|説明書のみ|フィルムのみ|故障|壊れ|破損|動作未確認|通電未確認|未確認|難あり|訳あり|"
    r"現状品|現状渡し|部品取り|修理前提|ノイズあり|ジャンク品|画面割れ|非純正|水没|"
    r"交換用電池|交換用バッテリー|電池のみ|バッテリーのみ|"
    r"for parts|junk",
    re.IGNORECASE,
)

# Accessory listings that merely mention the model name (phone case, film,
# stand, controller-only, stick cover, charging cable...). Without this
# filter the newest-first results are dominated by ¥300-800 accessories and
# both the medians and the "bargains" become meaningless.
# A title that also says 本体 (the device itself) is kept.
ACCESSORY_RE = re.compile(
    r"ケース|カバー|フィルム|ガラスフィルム|液晶保護|保護フィルム|スタンド|"
    r"ホルダー|ストラップ|シール|ステッカー|コントローラー|ジョイコン|Joy-Con|"
    r"充電ケーブル|イヤーピース|イヤーチップ|スキン|デカール|グリップ|ハンドル|"
    # Ear cushions are the accessory itself, never the device (Mercari run
    # #39 flagged AirPods Max cushion listings as bargains); photo cards
    # (e.g. "Momentum4カットフォト" idol photos) are not devices either.
    r"クッション|フォト",
    re.IGNORECASE,
)


def exclusion_reason(title):
    # A cover/case FOR the device body is an accessory, not the device --
    # it slips past the ACCESSORY_RE check below because the title does
    # contain 本体 (Mercari run #41: "PS5 本体カバー" listings dragged the
    # PS5 pool median to ¥4,725).
    if re.search(r"本体(カバー|ケース|フィルム|保護)", title):
        return "accessory (本体カバー/ケース), not the device"
    # Bare single-ear listings (右耳 / 左耳 without 両耳) are parts, not bargains.
    if ("右耳" in title or "左耳" in title) and "両耳" not in title:
        return "single-earbud listing (bare 右耳/左耳), not a pair"
    if EXCLUDE_RE.search(title):
        return "junk/parts/case-only/box-only/single-earbud title"
    # ケース付き = case INCLUDED with the device (AZ100 充電ケース付き,
    # XM5 収納ケース付き), not a case-only listing; strip it before the
    # accessory check so full sets are not excluded (2026-12-09: the AZ100
    # case-only misreport led to a title-first patrol rule, and this script
    # was rejecting every title mentioning a case). Case-only titles
    # (ケースのみ / bare ケース) are still rejected here and in
    # title_is_real_device.
    title_no_included_case = re.sub(r"(充電|収納|専用)?ケース付き", "", title)
    if ACCESSORY_RE.search(title_no_included_case) and "本体" not in title:
        return "accessory (case/film/stand/controller/cable), not the device"
    # 本体カバー is a cover, not the console, even though 本体 appears.
    if "カバー" in title:
        return "accessory: 本体カバー (cover), not the device itself"
    return None


def title_is_real_device(title, group):
    """Tightened 2026-11-27: title must name the real model AND 本体."""
    low = title.lower()
    if group in catalog_v2.BY_NAME:
        return catalog_v2.matches(title, group)
    if group == "PS5" and re.search(r"ps5\s*pro", low):
        return False
    if group == "Pixel 8" and re.search(r"pixel\s*8\s*(?:pro|a)\b", low):
        return False
    if group == "AirPods" and re.search(r"airpods\s*pro", low):
        return False
    if group == "Bose QC Ultra" and re.search(r"earbuds|イヤホン|イヤフォン", low):
        return False
    if group == "Osmo Pocket 3":
        # Pocket 3 listings often omit 本体; accept device/combo wording, but
        # reject any title naming an accessory (filter/lens/case/mount/rig
        # sets slip in via the word セット otherwise — seen 2026-11-27:
        # "NDフィルターセット" ¥4,750 and "POV撮影セット" ¥6,100 are NOT cameras).
        if "pocket 3" not in low:
            return False
        if re.search(r"フィルター|レンズ|ケース|カバー|三脚|スタンド|マウント|"
                     r"アダプター|延長|グリップ|ストラップ|撮影|ハンドル|"
                     r"バッテリーのみ|充電器のみ|ケーブルのみ", title):
            return False
        return any(w in title for w in ["本体", "コンボ", "クリエイター"]) or "combo" in low
    if group in ("WH-1000XM4", "WH-1000XM5", "WH-1000XM6", "MOMENTUM 4",
                 "Bose QC Ultra", "Bose QC45", "Bose 700", "AirPods Max",
                 "Technics EAH-A800", "Technics EAH-AZ80",
                 "Technics EAH-AZ100"):
        # Over-ear headphones (user added 2026-11-28): sellers rarely write
        # 本体 for headphones, so require the model name and reject
        # accessory titles and Sennheiser's MOMENTUM True Wireless earbuds.
        if re.search(r"ケースのみ|充電ケースのみ|ケース単品|保護ケース|"
                     r"ケース用|カバー|イヤーパッド|ヘッドバンド|ケーブルのみ|"
                     r"充電器のみ|True\s*Wireless|サウンドバー|Soundbar",
                     title, re.IGNORECASE):
            return False
        # A bare ケース mention with nothing signalling the device itself
        # is a case-only listing (2026-12-09: "EAH-AZ100 ケース" ¥8,780 was
        # misreported as earbuds); ケース付き / 本体 / 両耳 titles are the
        # device with its case and stay eligible.
        if "ケース" in title and not re.search(
                r"ケース付き|本体|両耳|イヤホン|ヘッドホン", title):
            return False
        kws = MODEL_KEYWORDS.get(group, [group])
        return any(kw.lower() in low for kw in kws)
    if group.startswith("MacBook Pro M1"):
        # Added 2026-12-10: M1 Max 32/64GB and M1 Pro 32GB only (storage is
        # 512GB+, so a bare 32GB/64GB in the title is the RAM). Sellers
        # rarely write 本体 for laptops. Reject the other chip / M2+ /
        # accessories.
        if "macbook" not in low.replace(" ", ""):
            return False
        chip = "max" if "M1 Max" in group else "pro"
        other = "pro" if chip == "max" else "max"
        if not re.search(r"m1\s*" + chip, low):
            return False
        if re.search(r"m1\s*" + other + r"|m2|m3|m4", low):
            return False
        ram = "64" if "64GB" in group else "32"
        if not re.search(ram + r"\s*(gb|g)\b", low):
            return False
        if re.search(r"ケース|カバー|キーボードカバー|充電器のみ|アダプターのみ|"
                     r"箱のみ|空箱|ジャンク|故障|画面割れ|液晶割れ",
                     title, re.IGNORECASE):
            return False
        return True
    if group in GROUP_PERIOD_HOURS:
        # V2 P1 groups: model keyword + accessory/game rejection, no 本体
        # requirement (sellers rarely write it for these), plus per-group
        # guards against neighbouring models mixing into the median.
        if re.search(r"ケースのみ|カバーのみ|箱のみ|空箱|フィルム|保護ガラス|"
                     r"スタンドのみ|充電器のみ|ケーブルのみ|コントローラー|"
                     r"ソフトのみ|ゲームソフト|amiibo|アミーボ",
                     title, re.IGNORECASE):
            return False
        guards = {
            "Steam Deck OLED": (r"oled", None),
            "PS5 Pro": (None, r"dualsense|コントローラー"),
            "Mac mini M4": (r"m4", r"m4\s*pro"),
            "RTX 4060 Ti 16GB": (r"16\s*gb", None),
            "RTX 5070": (None, r"5070\s*ti|5070ti"),
            "Meta Quest 3": (None, r"quest\s*3s"),
            "Insta360 X4": (r"insta360", None),
        }
        must, must_not = guards.get(group, (None, None))
        if must and not re.search(must, low):
            return False
        if must_not and re.search(must_not, low):
            return False
        kws = MODEL_KEYWORDS.get(group, [group])
        return any(kw.lower() in low for kw in kws)
    if "本体" not in title:
        return False
    if group == "PS5":
        # A DualSense controller listing calls the controller its 本体
        # (Mercari run #41 pool: "PS5 DualSense コントローラー 本体" ¥4,725).
        # Real console listings name the CFI model code.
        if "dualsense" in low or ("コントローラー" in title and "cfi" not in low):
            return False
    kws = MODEL_KEYWORDS.get(group, [group])
    return any(kw.lower() in low for kw in kws)


def fetch_description_text(url):
    """Fetch a detail page and return its plain text, or None on failure."""
    try:
        resp = Fetcher.get(url, timeout=20, stealthy_headers=True)
        html = resp.html_content or ""
        if isinstance(html, bytes):
            html = html.decode("utf-8", "ignore")
        text = re.sub(r"<script.*?</script>|<style.*?</style>", " ", html, flags=re.S | re.I)
        text = re.sub(r"<[^>]+>", " ", text)
        return re.sub(r"\s+", " ", text)
    except Exception:
        return None

PRICE_RE = re.compile(r"[¥￥]\s*([\d,]+)|([\d,]+)\s*円")


def parse_price(text):
    m = PRICE_RE.search(text or "")
    if not m:
        return None
    return int((m.group(1) or m.group(2)).replace(",", ""))


# ---------------------------------------------------------------- parsers
def parse_rakuma(page):
    out = []
    for box in page.css(".item-box"):
        a = box.css("a")
        if not a:
            continue
        a = a[0]
        href = a.attrib.get("href", "")
        if "item.fril.jp" not in href:
            # first anchor should be the item link; otherwise search inside
            cand = [x for x in box.css("a") if "item.fril.jp" in (x.attrib.get("href") or "")]
            if not cand:
                continue
            a = cand[0]
            href = a.attrib.get("href", "")
        title = a.attrib.get("data-rat-item_name") or ""
        if not title:
            lines = [ln.strip() for ln in (box.get_all_text() or "").splitlines() if ln.strip()]
            # lines look like: [brand?, title, '¥', '3,780', ...]
            title = next((ln for ln in lines if "¥" not in ln and not re.fullmatch(r"[\d,]+", ln)), "")
        price = None
        rp = a.attrib.get("data-rat-price")
        if rp and str(rp).isdigit():
            price = int(rp)
        if price is None:
            price = parse_price(box.get_all_text() or "")
        # Rakuma's own category path is embedded in the anchor's title attr:
        # "...の<category path>の商品詳細ページへのリンク". This is the fix for
        # Rakuma's fuzzy search: gate on Rakuma's classification, not on the
        # search keyword that surfaced the item.
        cat = None
        m = re.search(r"の(.+?)の商品詳細ページ", a.attrib.get("title") or "")
        if m:
            cat = m.group(1)
        if title and price:
            sub = None
            if cat:
                m2 = re.search(r"\(([^()]*)\)\s*$", cat)
                sub = (m2.group(1) if m2 else cat.split("/")[-1]).strip() or None
            out.append({"title": title.strip(), "price": price, "url": href,
                        "category_path": cat, "subcategory": sub})
    return out


# Rakuma category gate (added 2026-11-27): the terminal category in Rakuma's
# own path must match the item type we are hunting. Measured on PS5 本体:
# broad search page 1 had 2/40 real consoles; category-gated + model-code
# queries are far more precise, and medians computed after gating are sane.
def _rakuma_console_ok(path):
    if not path or "ゲーム機本体" not in path:
        return False
    # Terminal category is the text inside the last (...): reject software.
    m = re.search(r"\(([^()]*)\)\s*$", path)
    terminal = m.group(1) if m else path
    return "ゲームソフト" not in terminal


RAKUMA_CATEGORY_OK = {
    "game_consoles": _rakuma_console_ok,
    "smartphones": lambda path: bool(path) and "スマートフォン本体" in path,
    "bluetooth_earphones": lambda path: bool(path) and ("ヘッドフォン/イヤフォン" in path or "イヤホン" in path),
    "tablets": lambda path: bool(path) and "タブレット" in path,
    "cameras": lambda path: bool(path) and "カメラ" in path and not any(
        w in path for w in ["フィルター", "自撮り棒", "PC周辺機器"]),
}

# Extra Rakuma-only model-code queries: sellers of real devices write the
# model number; software/accessory listings usually do not.
RAKUMA_EXTRA_QUERIES = [
    ("game_consoles", "PS5", "CFI-1200 本体"),
    ("game_consoles", "PS5", "CFI-1100 本体"),
    ("game_consoles", "Nintendo Switch", "HAC-001 本体"),
    ("game_consoles", "Nintendo Switch", "HEG-001 本体"),
]




def ipad_generation_ok(title):
    """User rule 2026-11-28: no old iPads. Regular iPad only from the 9th
    generation, mini only from the 5th. Air/Pro (not covered by the user's
    wording) are held to the same era: Air 4+ / M-chip, Pro M-chip or gen 3+.
    A listing whose generation cannot be identified from the title fails --
    unverifiable means not reported."""
    raw = (title or "").lower()
    t = re.sub(r"\s+", "", raw)
    # Model line is detected by the "ipad mini/air/pro" phrase, NOT by bare
    # substrings: "air" also occurs inside "cellular", which used to route
    # regular iPads into the Air branch. Generation numbers are read from
    # the spaced title with a digit-boundary guard: on the stripped title
    # "mini 2 32GB" merges into "mini232" and parsed as generation 232
    # (Mercari run #41 let a mini 2 into the pool).
    if "ipadmini" in t or re.search(r"ipad\s+mini", raw):
        m = (re.search(r"mini\s*第?\s*(\d{1,2})(?!\d)", raw)
             or re.search(r"第(\d{1,2})世代", raw))
        return bool(m) and int(m.group(1)) >= 5
    if "ipadair" in t or re.search(r"ipad\s+air", raw):
        if re.search(r"m[123](?![0-9])", t):
            return True
        m = (re.search(r"air\s*第?\s*(\d{1,2})(?!\d)", raw)
             or re.search(r"第(\d{1,2})世代", raw))
        return bool(m) and int(m.group(1)) >= 4
    if "ipadpro" in t or re.search(r"ipad\s+pro", raw):
        if re.search(r"m[124](?![0-9])", t):
            return True
        m = re.search(r"第(\d{1,2})世代", raw)
        return bool(m) and int(m.group(1)) >= 3
    if "a16" in t:  # 11th-gen iPad (2025) is often listed by chip name
        return True
    m = re.search(r"第(\d{1,2})世代", raw)
    if m:
        return int(m.group(1)) >= 9
    # Bare form ("iPad 10.9インチ" = 10th gen). Only 9/10/11 are plausible
    # generations here; capacities (64/128/256GB) must not match.
    return bool(re.search(r"ipad\s*(9|10|11)(?![0-9])", raw))



def parse_paypay(page):
    out, seen = [], set()
    for a in page.css('a[href*="/item/"]'):
        href = a.attrib.get("href", "")
        m = re.search(r"/item/([a-z0-9]+)", href or "")
        if not m or m.group(1) in seen:
            continue
        text = a.get_all_text() or ""
        price = parse_price(text)
        if price is None:
            continue
        # Card text: "<price>円", badges (いいね！ / 最大10%対象 ...), then title.
        lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
        title_parts = []
        for ln in lines:
            if re.fullmatch(r"[\d,]+\s*円", ln) or ln in ("いいね！",) or "対象" in ln and len(ln) <= 10:
                continue
            title_parts.append(ln)
        title = " ".join(title_parts).strip()
        if not title:
            continue
        seen.add(m.group(1))
        out.append({
            "title": title,
            "price": price,
            "url": "https://paypayfleamarket.yahoo.co.jp/item/" + m.group(1),
        })
    return out


USD_PRICE_RE = re.compile(r"(?:US\s*)?\$\s*([\d,]+(?:\.\d{1,2})?)")
USD_JPY_RATE = None  # set in main() before the Mercari pass


def parse_mercari(page):
    """Mercari search cards. From non-JP IPs prices render in USD, so the
    JPY price is converted back with the run's USD/JPY rate (user approved
    2026-12-06). Screening only -- candidates are re-verified in JPY on the
    real detail page before anything is reported."""
    out, seen = [], set()
    for a in page.css('a[href*="/item/"]'):
        href = a.attrib.get("href", "") or ""
        m = re.search(r"/item/(m\d+)", href)
        if not m or m.group(1) in seen:
            continue
        text = a.get_all_text() or ""
        price = parse_price(text)  # JPY if the page happened to render JPY
        if price is None:
            um = USD_PRICE_RE.search(text)
            if um and USD_JPY_RATE:
                price = int(round(float(um.group(1).replace(",", "")) * USD_JPY_RATE))
        if price is None:
            continue
        lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
        # Card text renders the USD price split across lines ("$" then
        # "48.25") BEFORE the title -- the first integrated run stored the
        # bare number as the "title". Skip price fragments and badges.
        title = next((ln for ln in lines
                      if "$" not in ln and "¥" not in ln and "円" not in ln
                      and not re.fullmatch(r"[\d,]+(\.\d{1,2})?", ln)
                      and ln not in ("送料込み", "送料無料")), "")
        if not title:
            continue
        seen.add(m.group(1))
        out.append({
            "title": title,
            "price": price,
            "url": "https://jp.mercari.com/item/" + m.group(1),
        })
    return out


def fetch_usd_jpy_rate():
    """Live USD->JPY rate for converting Mercari's USD-rendered prices."""
    for url in ("https://api.frankfurter.app/latest?from=USD&to=JPY",
                "https://open.er-api.com/v6/latest/USD"):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
            with urllib.request.urlopen(req, timeout=15) as r:
                data = json.load(r)
            rate = data.get("rates", {}).get("JPY")
            if rate:
                return float(rate)
        except Exception:
            continue
    return None


_MERCARI_SESSION = None


def mercari_fetch(url):
    """One Mercari page via a shared stealth browser session (works on the
    GitHub runner; the local sandbox Chromium has no network). Returns a
    page/Response or None."""
    global _MERCARI_SESSION
    try:
        if _MERCARI_SESSION is None:
            from scrapling.fetchers import StealthySession
            _MERCARI_SESSION = StealthySession(
                headless=True, locale="ja-JP", timezone_id="Asia/Tokyo")
            _MERCARI_SESSION.start()
        return _MERCARI_SESSION.fetch(url, network_idle=True, wait=5000,
                                       timeout=90000)
    except Exception:
        return None


def mercari_close():
    global _MERCARI_SESSION
    if _MERCARI_SESSION is not None:
        try:
            _MERCARI_SESSION.close()
        except Exception:
            pass
        _MERCARI_SESSION = None


def fetch_mercari_description(url):
    """Mercari detail text via the stealth session (HTTP gets an empty
    shell). Short/empty text means unverified -> not a bargain."""
    page = mercari_fetch(url)
    if page is None:
        return None
    try:
        text = re.sub(r"\s+", " ", page.get_all_text() or "")
    except Exception:
        return None
    return text if len(text) >= 300 else None


# ------------------------------------------------ strict detail recheck
# Fail-closed detail verification (2026-12-12 strict-filter patch): a
# candidate may only be recommended with explicit structured evidence from
# its own detail page -- product availability (Open Graph / JSON-LD),
# JPY price, and the 商品の状態 condition grade. Anything missing or
# ambiguous is "unknown" and never recommended; sold is never inferred
# from absence, and availability is never inferred from search results.
CONDITIONS = ("新品、未使用", "新品未使用", "未使用に近い",
              "目立った傷や汚れなし", "やや傷や汚れあり",
              "傷や汚れあり", "全体的に状態が悪い")
_RECOMMENDATION_MARKERS = ("この商品を見ている人におすすめ",
                           "この商品をみている人にオススメ",
                           "こちらの商品もおすすめです")
_DETAIL_THROTTLED = set()  # sites stopped for this run after 403/429


def _detail_segment(text):
    """Detail text up to the recommendations block (other items' junk
    markers / sold badges must not pollute this item's checks)."""
    cut = len(text)
    for marker in _RECOMMENDATION_MARKERS:
        idx = text.find(marker)
        if idx != -1:
            cut = min(cut, idx)
    return text[:cut]


def parse_detail_facts(url, html, text):
    """Parse structured facts from a detail page. Returns dict or None
    when the page cannot be positively identified as this item's detail
    page. available/condition/price may individually be None (unknown)."""
    if not text or len(text) < 200:
        return None
    html = html or ""
    # Availability: only from structured product metadata.
    available = None
    m = (re.search(r'product:availability"\s+content="([^"]+)"', html, re.I)
         or re.search(r'"availability"\s*:\s*"https?://schema\.org/([A-Za-z]+)"', html)
         or re.search(r'"availability"\s*:\s*"([A-Za-z ]+)"', html))
    if m:
        val = re.sub(r"[^a-z]", "", m.group(1).lower())
        if val in ("instock", "instoreonly", "onlineonly", "presale"):
            available = True
        elif val in ("outofstock", "soldout", "discontinued", "outofprint"):
            available = False
    # Price: structured JPY amount only (Mercari meta is JPY even when the
    # rendered page shows USD; a non-JPY currency is unknown, not guessed).
    price = None
    pm = re.search(r'product:price:amount"\s+content="([\d.]+)"', html)
    cm = re.search(r'product:price:currency"\s+content="([A-Z]+)"', html)
    if pm and (cm is None or cm.group(1) == "JPY"):
        price = int(float(pm.group(1)))
    if price is None and re.search(r'"priceCurrency"\s*:\s*"JPY"', html):
        jm = re.search(r'"price"\s*:\s*"?([\d.]+)"?', html)
        if jm:
            price = int(float(jm.group(1)))
    # Condition: the grade printed after the 商品の状態 label only.
    condition = None
    seg = _detail_segment(text)
    idx = seg.rfind("商品の状態")
    if idx != -1:
        tail = seg[idx:idx + 120]
        for grade in CONDITIONS:
            if grade in tail:
                condition = grade
                break
    # Actual subcategory printed on the detail page (never the search
    # keyword): text following the カテゴリー label, bounded.
    subcategory = None
    cm2 = re.search(r"カテゴリー\s*[:：]?\s*([^\s]{2,40})", seg)
    if cm2:
        subcategory = cm2.group(1)
    return {"url": url, "available": available, "condition": condition,
            "price_jpy": price, "subcategory": subcategory, "_segment": seg}


def _device_evidence(rec, segment):
    """Refresh device_confirmed/accessory_only from THIS detail page.
    device_confirmed only on explicit full-device evidence; an
    accessory-only statement or accessory subcategory wins."""
    title = rec.get("title", "")
    text = title + " " + segment
    if re.search(r"本体(なし|無し|はありません|付属しません|は含まれません)", text):
        return False, True
    if re.search(_ACC_ONLY, title):
        return False, True
    confirmed = bool(
        title_is_real_device(title, rec.get("group", ""))
        and re.search(r"本体", segment)
        and re.search(r"動作確認|付属|同梱|セット内容|内容物", segment))
    return confirmed, False


def _eligible_on_detail(rec, segment):
    """Recompute existing eligibility rules on current detail text."""
    title, group = rec.get("title", ""), rec.get("group", "")
    if exclusion_reason(title) or not title_is_real_device(title, group):
        return False
    if group == "AirPods" and not re.search(
            r"ANC|ノイズキャンセリング|ノイキャン", title, re.IGNORECASE):
        return False
    if DESC_EXCLUDE_RE.search(segment):
        return False
    if group in ("Nintendo Switch", "Switch 2"):
        text = title + " " + segment
        no_ctl = re.search(r"(ジョイコン|Joy-Con|コントローラー).{0,8}"
                           r"(なし|ありません|欠品|付属しません|別売)", text)
        if ("本体のみ" in title or no_ctl
                or not re.search(r"ジョイコン|Joy-Con|コントローラー", text)):
            return False
    return True


def fetch_detail_facts(rec):
    """strict_filter.recheck callback: fetch this item's detail page now
    and return normalized facts, or None on any failure/unknown identity.
    403/429 stops the site for the rest of the run."""
    site, url = rec.get("site"), rec.get("url")
    if not url or site in _DETAIL_THROTTLED:
        return None
    html = text = None
    try:
        if site == "mercari":
            page = mercari_fetch(url)
            if page is None:
                return None
            status = getattr(page, "status", None)
            if status in (403, 429):
                _DETAIL_THROTTLED.add(site)
                return None
            html = page.html_content or ""
            if isinstance(html, bytes):
                html = html.decode("utf-8", "ignore")
            text = re.sub(r"\s+", " ", page.get_all_text() or "")
        else:
            resp = Fetcher.get(url, timeout=20, stealthy_headers=True)
            status = getattr(resp, "status", None)
            if status in (403, 429):
                _DETAIL_THROTTLED.add(site)
                return None
            if status is not None and not 200 <= status < 300:
                return None
            html = resp.html_content or ""
            if isinstance(html, bytes):
                html = html.decode("utf-8", "ignore")
            text = re.sub(r"<script.*?</script>|<style.*?</style>", " ",
                          html, flags=re.S | re.I)
            text = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", text))
            # JSON-LD lives in <script>; keep it for structured parsing.
            ld = " ".join(re.findall(
                r'<script[^>]*application/ld\+json[^>]*>(.*?)</script>',
                html, flags=re.S | re.I))
            if ld:
                html = html + ld
    except Exception:
        return None
    facts = parse_detail_facts(url, html, text)
    if facts is None:
        return None
    segment = facts.pop("_segment")
    confirmed, acc_only = _device_evidence(rec, segment)
    facts["device_confirmed"] = confirmed
    facts["accessory_only"] = acc_only
    if not facts.get("subcategory"):
        facts["subcategory"] = rec.get("subcategory")
    facts["eligible"] = _eligible_on_detail(rec, segment) and not is_accessory(
        {**rec, **facts})
    facts["sold"] = facts["available"] is False
    facts["detail_checked"] = True
    facts["detail_checked_at"] = datetime.now(timezone.utc).isoformat()
    return facts


def strict_recheck(rec):
    """Gate one candidate through detail recheck; returns the refreshed
    record or None. Also returns a reject bucket for statistics."""
    import strict_filter
    item = dict(rec)
    item.setdefault("eligible", True)
    facts = fetch_detail_facts(rec)
    if facts is None:
        return None, "unknown"
    merged = dict(item)
    for key in ("available", "condition", "eligible", "sold",
                "detail_checked", "detail_checked_at",
                "device_confirmed", "accessory_only", "subcategory"):
        merged.pop(key, None)
    merged.update(facts)
    if facts.get("price_jpy"):
        merged["price_jpy"] = facts["price_jpy"]
        merged["price"] = facts["price_jpy"]
    reason = strict_filter.reject_reason(merged)
    if reason is None:
        return merged, None
    # Bucket by the decisive fact (eligible=False often just reflects the
    # bad-condition grade appearing in the description text).
    if facts.get("available") is False:
        return None, "sold"
    if strict_filter.norm(facts.get("condition")) not in strict_filter.ALLOWED:
        return None, "condition" if facts.get("condition") else "unknown"
    return None, "unknown"


SITES = {
    "rakuma": {
        "label": "Rakuma (ラクマ)",
        "url": lambda q: "https://fril.jp/s?query={}&order=desc&sort=created_at".format(urllib.parse.quote(q)),
        "parse": parse_rakuma,
    },
    "mercari": {
        "label": "Mercari (メルカリ)",
        "url": lambda q: "https://jp.mercari.com/search?keyword={}&sort=created_time&order=desc&status=on_sale".format(urllib.parse.quote(q)),
        "parse": parse_mercari,
    },
    "paypay_furima": {
        "label": "PayPay Furima (PayPayフリマ)",
        "url": lambda q: "https://paypayfleamarket.yahoo.co.jp/search/{}".format(urllib.parse.quote(q)),
        "parse": parse_paypay,
    },
}


def fetch_http(url):
    """Return (status, Selector page or None)."""
    resp = Fetcher.get(url, timeout=30, stealthy_headers=True)
    return getattr(resp, "status", None), resp


def try_stealth_once(url):
    """One StealthyFetcher attempt; returns (ok, evidence string)."""
    from scrapling.fetchers import StealthyFetcher

    exe = os.environ.get("SCRAPLING_CHROMIUM", "/opt/hatch/bin/hatch-chromium-sandbox")
    kwargs = dict(headless=True, network_idle=False, timeout=30000)
    if os.path.exists(exe):
        kwargs["executable_path"] = exe
    try:
        resp = StealthyFetcher.fetch(url, **kwargs)
        html = resp.html_content or ""
        if isinstance(html, bytes):
            html = html.decode("utf-8", "ignore")
        return True, f"status={getattr(resp, 'status', None)} html_len={len(html)}"
    except Exception as e:  # noqa: BLE001 - evidence is the point
        return False, f"{type(e).__name__}: {str(e)[:300]}"


# ---------------------------------------------------------------- main
def main():
    global USD_JPY_RATE
    site_status = {}
    listings, excluded = [], []
    seen_urls = set()
    throttled_sites = set()
    stealth_tried = {}

    run_at = datetime.now(timezone.utc).isoformat()
    run_started = time.time()
    from datetime import timedelta
    jst_now = datetime.now(timezone.utc) + timedelta(hours=9)
    jst_hour = jst_now.hour
    slot = halfhour_slot()
    # Persistent scan-slot dedup: PC trigger (:08/:38) and GitHub cron
    # backup (:13/:43) share a half-hour slot; only the first successful
    # scan counts. Manual force_all verification always runs.
    if os.environ.get("FORCE_ALL_GROUPS") != "1" and scan_slot_done(slot):
        print(json.dumps({"scan_skipped_duplicate_slot": slot}))
        return 0
    metrics = {"jst_hour": jst_hour, "halfhour_slot": slot, "force_all": os.environ.get("FORCE_ALL_GROUPS") == "1",
               "requests": {}, "status_429": {}, "groups_run": [], "groups_skipped_tier": []}
    for site_key, site in SITES.items():
        st = {"label": site["label"], "http_statuses": {}, "parsed": 0, "notes": []}
        site_status[site_key] = st
        if site_key == "mercari":
            # Mercari is fetched with a stealth browser session (HTTP search
            # is an empty SSR shell). Prices render in USD from the runner's
            # IP and are converted at the live rate (user approved
            # 2026-12-06). If the rate is unavailable, skip Mercari this run
            # rather than guessing prices.
            USD_JPY_RATE = fetch_usd_jpy_rate()
            if USD_JPY_RATE is None:
                st["notes"].append("Mercari skipped: USD/JPY rate unavailable")
            else:
                st["notes"].append(
                    f"Mercari via StealthySession; USD prices converted at "
                    f"USD/JPY={USD_JPY_RATE:.2f}"
                )
        # Build the job list for this site. Rakuma gets: pages 1+2 of each
        # broad query (pagination verified: &page=2 has zero overlap) plus
        # model-code queries, because its search is fuzzy.
        jobs = []
        for category, group, query in GROUPS:
            if not group_due(group, slot):
                if group not in metrics["groups_skipped_tier"]:
                    metrics["groups_skipped_tier"].append(group)
                continue
            if group not in metrics["groups_run"]:
                metrics["groups_run"].append(group)
            if site_key == "rakuma":
                jobs.append((category, group, query, site["url"](query)))
                jobs.append((category, group, query, site["url"](query) + "&page=2"))
            else:
                q = query
                # Mercari's recommended-order first page for Switch/Pixel 8
                # is all games/cases; adding 本体 surfaces actual devices
                # (run #39 left the Mercari Switch pool empty).
                if site_key == "mercari" and group in ("Nintendo Switch", "Pixel 8"):
                    q = query + " 本体"
                jobs.append((category, group, q, site["url"](q)))
        if site_key == "rakuma":
            for category, group, query in RAKUMA_EXTRA_QUERIES:
                jobs.append((category, group, query, site["url"](query)))
        if site_key == "mercari" and USD_JPY_RATE is None:
            jobs = []

        for category, group, query, url in jobs:
            if site_key == "mercari":
                page = mercari_fetch(url)
                metrics["requests"][site_key] = metrics["requests"].get(site_key, 0) + 1
                status = getattr(page, "status", None) if page is not None else None
                if page is None:
                    st["notes"].append(f"{group}: Mercari stealth fetch failed")
                    continue
            else:
                try:
                    status, page = fetch_http(url)
                    metrics["requests"][site_key] = metrics["requests"].get(site_key, 0) + 1
                    if status == 429:
                        metrics["status_429"][site_key] = metrics["status_429"].get(site_key, 0) + 1
                        # Stop this platform for this run; no immediate retry.
                except Exception as e:  # noqa: BLE001
                    st["notes"].append(f"{group}: HTTP fetch error {type(e).__name__}: {str(e)[:200]}")
                    continue
            st["http_statuses"][group] = status
            if status in (403, 429):
                if site_key == "mercari" and status == 429:
                    metrics["status_429"][site_key] = metrics["status_429"].get(site_key, 0) + 1
                throttled_sites.add(site_key)
                st["notes"].append(f"{group}: HTTP {status}; stop platform for this run")
                break
            if status is not None and not 200 <= status < 300:
                continue
            html_len = 0
            try:
                hc = page.html_content
                html_len = len(hc) if hc else 0
            except Exception:
                pass
            items = site["parse"](page) if page is not None else []

            # Stealth fallback: once per site, only when HTTP gave no listings.
            # (Mercari is skipped above: its stealth attempt is known to fail
            # with net::ERR_INTERNET_DISCONNECTED in this sandbox.)
            if not items and site_key != "mercari" and site_key not in stealth_tried:
                ok, evidence = try_stealth_once(url)
                stealth_tried[site_key] = (ok, evidence)
                st["notes"].append(
                    f"HTTP returned 0 listings for '{group}' (status={status}, html_len={html_len}); "
                    f"StealthyFetcher fallback tried once: ok={ok}, {evidence}"
                )
            elif not items:
                st["notes"].append(f"{group}: 0 listings parsed (status={status}, html_len={html_len})")

            for it in items:
                if it["url"] in seen_urls:
                    continue
                rec = {
                    "site": site_key,
                    "site_label": site["label"],
                    "category": category,
                    "group": group,
                    "query": query,
                    "title": it["title"],
                    "price_jpy": it["price"],
                    "url": it["url"],
                    "first_seen_at": run_at,
                    "listed_at_text": None,
                    "category_path": it.get("category_path"),
                    "subcategory": it.get("subcategory"),
                }
                reason = exclusion_reason(it["title"])
                # Accessory filter (2026-12-12): single earphone cables /
                # selfie sticks etc. never enter price samples, candidates
                # or dedup. A bundle title naming the real device stays in
                # the pool only pending detail-page device confirmation;
                # the strict gate decides recommendation.
                if not reason and is_accessory(rec):
                    bundle = (re.search(_ACC_BUNDLE, it["title"])
                              and not re.search(_ACC_ONLY, it["title"])
                              and title_is_real_device(it["title"], group))
                    if not bundle:
                        reason = "accessory only (cable/selfie stick/etc.)"
                # Switch 2 is a different, pricier console: keep it out of the
                # Nintendo Switch group or it inflates that group's median.
                if not reason and group == "Nintendo Switch" and re.search(
                        r"Switch\s*2|スイッチ\s*2|Nintendo Switch 2", it["title"], re.IGNORECASE):
                    reason = "Nintendo Switch 2, different model"
                # User rule 2026-11-28: iPad generation cutoff (regular
                # >= 9th gen, mini >= 5th gen); unidentifiable = excluded.
                if not reason and group == "iPad" and not ipad_generation_ok(it["title"]):
                    reason = "iPad generation below cutoff or unidentifiable"
                if not reason and group == "MOMENTUM 4" and re.search(
                        r"True\s*Wireless", it["title"], re.IGNORECASE):
                    reason = "MOMENTUM True Wireless earbuds, not the headphone"
                if not reason and group == "AirPods" and "AirPods Max" in it["title"]:
                    reason = "AirPods Max headphone, separate group"
                # User rule 2026-12-05: AirPods earbuds must be noise-
                # cancelling -- only AirPods 4 ANC stays in this group;
                # AirPods 2/3/4 (regular) have no ANC. AirPods Pro (ANC)
                # has its own group.
                if not reason and group == "AirPods" and not re.search(
                        r"ANC|ノイズキャンセリング|ノイキャン",
                        it["title"], re.IGNORECASE):
                    reason = "AirPods without ANC (user wants noise-cancelling only)"
                if not reason and group == "Bose 700" and re.search(
                        r"サウンドバー|Soundbar", it["title"], re.IGNORECASE):
                    reason = "Bose soundbar, not the headphone"
                # Mercari pool gating (2026-12-06): Mercari search is fuzzy
                # and its first page mixes games/cases/accessories into the
                # console/phone groups, which drags those group medians far
                # below real-device prices (first integrated run: Switch
                # median ¥5,250, PS5 ¥6,175, iPhone 17 ¥1,364). Gate the
                # Mercari pool itself on the real-device title rule so its
                # medians are computed from actual devices.
                if not reason and (site_key == "mercari" or group in GROUP_PERIOD_HOURS) and not title_is_real_device(it["title"], group):
                    reason = "mercari pool filter: not a real-device title"
                # Rakuma fuzzy-search fix: gate on Rakuma's own category.
                if not reason and site_key == "rakuma":
                    gate = RAKUMA_CATEGORY_OK.get(category)
                    if gate is not None and not gate(it.get("category_path")):
                        reason = f"rakuma category mismatch: {it.get('category_path')}"
                if not reason and group in ("PS5", "Pixel 8", "AirPods", "Bose QC Ultra"):
                    low_title = catalog_v2.normalized(it["title"])
                    incompatible = {"PS5": r"ps5\s*pro", "Pixel 8": r"pixel\s*8\s*(?:pro|a)\b", "AirPods": r"airpods\s*pro", "Bose QC Ultra": r"earbuds|イヤホン|イヤフォン"}
                    if re.search(incompatible[group], low_title):
                        reason = "different model variant"
                if reason:
                    rec["excluded_reason"] = reason
                    excluded.append(rec)
                else:
                    seen_urls.add(it["url"])
                    listings.append(rec)
                    st["parsed"] += 1
            time.sleep(0.5)  # be polite

    # ------------------------------------------------ bargain logic
    from collections import defaultdict

    by_group = defaultdict(list)
    for rec in listings:
        by_group[(rec["site"], rec["group"])].append(rec)

    group_stats, bargains = [], []
    strict_stats = {"checked": 0, "qualified": 0, "condition": 0,
                    "sold": 0, "unknown": 0}
    DETAIL_BUDGET = 80
    reference_medians = v2_features.load_reference_medians()
    price_track = v2_features.load_price_track()
    for (site_key, group), recs in sorted(by_group.items()):
        prices = sorted(r["price_jpy"] for r in recs)
        median = statistics.median(prices) if prices else None
        group_stats.append({
            "site": site_key, "group": group, "count_usable": len(recs),
            "min_jpy": prices[0] if prices else None,
            "median_jpy": median,
            "max_jpy": prices[-1] if prices else None,
        })
        for r in recs:
            if site_key in throttled_sites:
                continue
            # Median-only rule; absolute-low OR branch removed 2026-11-27.
            # V2: when this run's sample is thin, fall back to the 7-day
            # asking-price history median and mark low confidence.
            effective = median if (median and len(recs) >= MIN_GROUP) else reference_medians.get((site_key, group))
            low_confidence = not (median and len(recs) >= MIN_GROUP)
            if effective and r["price_jpy"] <= 0.9 * effective:
                drop = v2_features.update_price_track(price_track, r["url"], r["price_jpy"], group)
                if drop:
                    r["price_drop_from"] = drop
            if not (effective and r["price_jpy"] <= BARGAIN_RATIO * effective):
                continue
            # Title must name the real model AND 本体.
            if not title_is_real_device(r["title"], group):
                r2 = dict(r)
                r2["excluded_reason"] = "title lacks real model name and/or 本体"
                excluded.append(r2)
                continue
            # Strict detail recheck (2026-12-12): structured availability,
            # 商品の状態 grade (only 目立った傷や汚れなし or better), junk
            # markers and Switch-controller rule recomputed on the detail
            # page. Unknown/sold/bad-condition are NOT bargains.
            if strict_stats["checked"] >= DETAIL_BUDGET:
                r2 = dict(r)
                r2["excluded_reason"] = "detail-check budget exhausted (unverified)"
                excluded.append(r2)
                strict_stats["unknown"] += 1
                continue
            strict_stats["checked"] += 1
            checked_rec, bucket = strict_recheck(r)
            time.sleep(0.5)
            if checked_rec is None:
                strict_stats[bucket] += 1
                r2 = dict(r)
                r2["excluded_reason"] = f"strict detail gate: {bucket}"
                excluded.append(r2)
                continue
            strict_stats["qualified"] += 1
            r = checked_rec
            # Price may have moved since search; re-verify the ratio.
            if r["price_jpy"] > BARGAIN_RATIO * effective:
                r2 = dict(r)
                r2["excluded_reason"] = "price rose above bargain line on detail page"
                excluded.append(r2)
                continue
            b = dict(r)
            b["group_median_jpy"] = effective
            b["reference_source"] = "history_asking_price" if low_confidence else "current_run"
            b["low_confidence"] = low_confidence
            b["grade"] = v2_features.grade(r["price_jpy"], effective)
            if r.get("price_drop_from"):
                b["price_drop_from"] = r["price_drop_from"]
            b["group_count"] = len(recs)
            b["reasons"] = [f"{r['price_jpy']} <= 70% of reference median {int(effective)} (n={len(recs)}, {b['reference_source']})"]
            b["description_checked"] = True
            bargains.append(b)

    mercari_close()
    v2_features.append_group_history(group_stats)
    v2_features.save_price_track(price_track)
    discovery = []
    if (jst_hour == 9 and jst_now.minute < 30) or os.environ.get("FORCE_ALL_GROUPS") == "1":
        for q in v2_features.DISCOVERY_QUERIES:
            for site_key in ("rakuma", "paypay_furima"):
                if site_key in throttled_sites:
                    continue
                try:
                    status, page = fetch_http(SITES[site_key]["url"](q))
                except Exception:
                    continue
                if status in (403, 429):
                    throttled_sites.add(site_key)
                    continue
                for it in (SITES[site_key]["parse"](page) if page is not None else []):
                    if exclusion_reason(it["title"]):
                        continue
                    if catalog_v2.BLACKLIST.search(it["title"]):
                        continue
                    discovery.append({"site": site_key, "query": q, "title": it["title"],
                                      "price_jpy": it["price"], "url": it["url"],
                                      "keyword": any(k in it["title"] for k in v2_features.DISCOVERY_KEYWORDS)})
                time.sleep(0.5)
        v2_features.save_discovery(discovery)
    bargains.sort(key=lambda b: b["price_jpy"])
    result = {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "usd_jpy_rate": USD_JPY_RATE,
        "tool": "Scrapling Fetcher (StealthyFetcher fallback attempted once per empty site)",
        "site_status": site_status,
        "metrics": {**metrics, "duration_secs": round(time.time() - run_started, 1),
                    "bargain_candidates": len(bargains)},
        "group_stats": group_stats,
        "total_listings_parsed_usable": len(listings),
        "total_excluded_junk_parts": len(excluded),
        "bargain_count": len(bargains),
        "strict_stats": strict_stats,
        "bargains": bargains,
        "discovery_count": len(discovery),
        "listings": listings,
        "excluded": excluded,
    }
    with open(OUT, "w", encoding="utf-8") as f:
        json.dump(result, f, ensure_ascii=False, indent=2)
    record_scan_slot(slot)  # only a completed scan marks the slot

    print(json.dumps({
        "total_listings_parsed_usable": len(listings),
        "total_excluded": len(excluded),
        "bargain_count": len(bargains),
        "per_site_parsed": {k: v["parsed"] for k, v in site_status.items()},
    }, ensure_ascii=False))
    for b in bargains:
        print(f"BARGAIN [{b['site']}/{b['group']}] ¥{b['price_jpy']:,} median=¥{int(b['group_median_jpy'] or 0):,} "
              f"{b['title'][:70]} -> {b['url']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
