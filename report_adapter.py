#!/usr/bin/env python3
"""Adapt latest.json -> report-input.json for report.py (zero-token report).

Strict filtering (2026-12-12): every candidate shown in the report is
rechecked on its own detail page at build time (structured availability,
商品の状態 grade, current JPY price) via hunt.strict_recheck and the
strict_filter gate. Unknown / sold / やや傷や汚れあり-or-worse are never
shown; zero qualified items still produces a normal report. Mercari
candidates are included only with the detail page's confirmed JPY price
(search prices are USD-converted screening values). A 403/429 stops that
site's detail checks for the rest of the build.
"""
import json
import os
import re
import time
from datetime import datetime, timedelta, timezone

HERE = os.path.dirname(os.path.abspath(__file__))
JST = timezone(timedelta(hours=9))
DETAIL_BUDGET = 40          # max detail fetches per report build
MAX_QUALIFIED = 12          # stop once enough qualified candidates found


def load(path, default):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return default


def build(latest, new_bargains, recheck=None):
    import hunt  # title rule + detail recheck; importing does not run hunt
    if recheck is None:
        recheck = hunt.strict_recheck

    medians = {}
    for st in latest.get("group_stats", []):
        if st.get("count_usable", 0) >= 8 and st.get("median_jpy"):
            medians[(st["site"], st["group"])] = st["median_jpy"]

    # Candidate pool in price-ratio order; eliminated candidates are
    # replaced by the next one until the budget/qualified cap is hit.
    pool = []
    for rec in latest.get("listings", []):
        ref = medians.get((rec["site"], rec["group"]))
        if not ref or rec["price_jpy"] > ref:
            continue
        if not hunt.title_is_real_device(rec["title"], rec["group"]):
            continue
        from accessory_filter import is_accessory, BUNDLE, ONLY
        if is_accessory(rec) and not (
                re.search(BUNDLE, rec["title"])
                and not re.search(ONLY, rec["title"])):
            continue  # accessory-only; bundle needs detail confirmation
        if re.search(r"対応|交換用|互換|for\s|フィルム|ガラス|ケース|カバー|"
                     r"バッテリー|パッド|クッション|箱のみ|空箱|スタンド|ホルダー",
                     rec["title"], re.IGNORECASE):
            continue
        if rec["price_jpy"] < 0.35 * ref:
            continue
        pool.append((rec["price_jpy"] / ref, rec, ref))
    pool.sort(key=lambda z: z[0])

    stats = {"scanned": latest.get("total_listings_parsed_usable", 0)
             + latest.get("total_excluded_junk_parts", 0),
             "checked": 0, "qualified": 0, "condition": 0,
             "sold": 0, "unknown": 0}
    items = []
    try:
        for _ratio, rec, ref in pool:
            if stats["checked"] >= DETAIL_BUDGET or len(items) >= MAX_QUALIFIED:
                break
            stats["checked"] += 1
            checked, bucket = recheck(rec)
            time.sleep(0.3)
            if checked is None:
                stats[bucket] += 1
                continue
            price = checked.get("price_jpy") or rec["price_jpy"]
            if price > ref:  # price rose above reference since search
                stats["unknown"] += 1
                continue
            stats["qualified"] += 1
            items.append({
                "category": rec["group"], "title": rec["title"],
                "price": price, "reference": ref, "currency": "JPY",
                "eligible": True, "verified": True,
                "available": True, "condition": checked.get("condition"),
                "detail_checked": True,
                "detail_checked_at": checked.get("detail_checked_at"),
                "device_confirmed": checked.get("device_confirmed"),
                "accessory_only": checked.get("accessory_only"),
                "subcategory": checked.get("subcategory"),
                "url": rec["url"],
            })
    finally:
        hunt.mercari_close()

    platforms = {}
    partial = False
    for key, st in latest.get("site_status", {}).items():
        statuses = st.get("http_statuses", {}).values()
        if any(s in (403, 429) for s in statuses) or key in hunt._DETAIL_THROTTLED:
            platforms[st.get("label", key)] = "限流，覆盖不足"
            partial = True
        elif st.get("parsed", 0) == 0:
            platforms[st.get("label", key)] = "无数据"
            partial = True
        else:
            platforms[st.get("label", key)] = "正常"
    finished = datetime.now(JST)
    return {
        "run_id": finished.strftime("%Y-%m-%d %H:00 JST"),
        "finished_at": finished.strftime("%Y-%m-%d %H:%M"),
        "status": "partial" if partial else "ok",
        "searched_count": stats["scanned"],
        "new_count": len(new_bargains.get("bargains", [])),
        "drop_count": sum(1 for b in latest.get("bargains", [])
                          if b.get("price_drop_from")),
        "strict_stats": stats,
        "platforms": platforms,
        "items": items,
    }


def main():
    latest = load(os.path.join(HERE, "latest.json"), {})
    new_bargains = load(os.path.join(HERE, "results", "new_bargains.json"), {})
    data = build(latest, new_bargains)
    with open(os.path.join(HERE, "report-input.json"), "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=1)
    print(f"report items={len(data['items'])} status={data['status']} "
          f"strict={data['strict_stats']}")


if __name__ == "__main__":
    main()
