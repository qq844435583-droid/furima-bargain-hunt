#!/usr/bin/env python3
"""Adapt latest.json -> report-input.json for report.py (zero-token report).

Items come from this run's script-screened listings (not only new bargains),
filtered by the real-device title rule, with the same-site group median as
reference only when the sample is >= 8. Mercari prices are USD-converted
screening values, not confirmed JPY, so Mercari items are excluded from the
routine report per spec; verified bargains still go through the agent hook.
No extra network requests.
"""
import json
import os
import re
from datetime import datetime, timedelta, timezone

HERE = os.path.dirname(os.path.abspath(__file__))
JST = timezone(timedelta(hours=9))


def load(path, default):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return default


def build(latest, new_bargains):
    import hunt  # title rule only; importing does not run the hunt

    medians = {}
    for st in latest.get("group_stats", []):
        if st.get("count_usable", 0) >= 8 and st.get("median_jpy"):
            medians[(st["site"], st["group"])] = st["median_jpy"]
    verified_urls = {b["url"] for b in latest.get("bargains", [])}
    items = []
    for rec in latest.get("listings", []):
        if rec["site"] == "mercari":
            continue  # USD-converted screening price, not confirmed JPY
        ref = medians.get((rec["site"], rec["group"]))
        if not ref or rec["price_jpy"] > ref:
            continue
        if not hunt.title_is_real_device(rec["title"], rec["group"]):
            continue
        # Routine report must not list known accessories: old-group title
        # rules let 対応/交換用/for-parts style listings through, and
        # extreme ratios (>65% below median) are almost always accessories.
        if re.search(r"対応|交換用|互換|for\s|フィルム|ガラス|ケース|カバー|"
                     r"バッテリー|パッド|クッション|箱のみ|空箱|スタンド|ホルダー",
                     rec["title"], re.IGNORECASE):
            continue
        if rec["price_jpy"] < 0.35 * ref:
            continue
        items.append({
            "category": rec["group"], "title": rec["title"],
            "price": rec["price_jpy"], "reference": ref, "currency": "JPY",
            "eligible": True, "verified": rec["url"] in verified_urls,
            "available": True, "url": rec["url"],
        })
    platforms = {}
    partial = False
    for key, st in latest.get("site_status", {}).items():
        statuses = st.get("http_statuses", {}).values()
        if any(s in (403, 429) for s in statuses):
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
        "searched_count": latest.get("total_listings_parsed_usable", 0)
        + latest.get("total_excluded_junk_parts", 0),
        "new_count": len(new_bargains.get("bargains", [])),
        "drop_count": sum(1 for b in latest.get("bargains", [])
                          if b.get("price_drop_from")),
        "platforms": platforms,
        "items": items,
    }


def main():
    latest = load(os.path.join(HERE, "latest.json"), {})
    new_bargains = load(os.path.join(HERE, "results", "new_bargains.json"), {})
    data = build(latest, new_bargains)
    with open(os.path.join(HERE, "report-input.json"), "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=1)
    print(f"report items={len(data['items'])} status={data['status']}")


if __name__ == "__main__":
    main()
