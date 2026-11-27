#!/usr/bin/env python3
"""Probe v2: can Mercari search be scraped from a GitHub Actions runner?

v1 result: HTTP Fetcher got 0 items (empty shell, as expected); the stealthy
browser launched (after `patchright install chromium`) but extracted 0 item
links with no error. v2 records page diagnostics (title, text snippet, anchor
counts) so a bot wall / empty page can be told apart from a parser mismatch.
Writes results/mercari_probe.json. Read-only, no login.
"""
import json
import os
import re
import traceback

HERE = os.path.dirname(os.path.abspath(__file__))
URL = "https://jp.mercari.com/search?keyword=PS4%20%E6%9C%AC%E4%BD%93"


def extract(page):
    items = []
    seen = set()
    for a in page.css("a[href]"):
        href = a.attrib.get("href") or ""
        m = re.search(r"/item/(m\d+)", href)
        if not m or m.group(1) in seen:
            continue
        seen.add(m.group(1))
        text = re.sub(r"\s+", " ", a.get_all_text() or "").strip()
        price = None
        pm = re.search(r"[¥￥]\s*([\d,]+)", text)
        if pm:
            price = int(pm.group(1).replace(",", ""))
        items.append({"id": m.group(1), "price_jpy": price, "text": text[:80]})
    return items


def diagnostics(page):
    anchors = page.css("a[href]")
    item_like = [a.attrib.get("href") for a in anchors
                 if a.attrib.get("href") and "/item" in a.attrib["href"]]
    titles = page.css("title")
    body = re.sub(r"\s+", " ", page.get_all_text() or "").strip()
    return {
        "page_title": (titles[0].text if titles else "") or "",
        "anchors_total": len(anchors),
        "anchors_with_item_in_href": len(item_like),
        "item_href_sample": item_like[:5],
        "body_text_first_400": body[:400],
    }


def main():
    out = {"url": URL, "http": {}, "stealthy": {}}
    from scrapling.fetchers import Fetcher
    try:
        page = Fetcher.get(URL, timeout=30, stealthy_headers=True)
        items = extract(page)
        out["http"] = {"count": len(items), "sample": items[:5]}
    except Exception:
        out["http"] = {"count": 0, "error": traceback.format_exc()[-500:]}
    try:
        from scrapling.fetchers import StealthyFetcher
        def _pick_japan(page):
            # Mercari shows a region dialog to non-JP IPs; choose Japan and
            # confirm so prices render in JPY instead of USD.
            try:
                page.get_by_text("日本", exact=True).first.click(timeout=6000)
                page.wait_for_timeout(800)
                page.get_by_text("続ける", exact=True).first.click(timeout=6000)
                page.wait_for_timeout(4000)
            except Exception:
                pass

        page = StealthyFetcher.fetch(URL, headless=True, network_idle=True,
                                     timeout=90000, wait=5000,
                                     locale="ja-JP", timezone_id="Asia/Tokyo",
                                     page_action=_pick_japan)
        items = extract(page)
        out["stealthy"] = {"count": len(items), "sample": items[:5],
                           "diagnostics": diagnostics(page)}
    except Exception:
        out["stealthy"] = {"count": 0, "error": traceback.format_exc()[-800:]}
    os.makedirs(os.path.join(HERE, "results"), exist_ok=True)
    with open(os.path.join(HERE, "results", "mercari_probe.json"), "w",
              encoding="utf-8") as f:
        json.dump(out, f, ensure_ascii=False, indent=1)
    print(json.dumps({k: v.get("count") for k, v in out.items()
                      if isinstance(v, dict)}, ensure_ascii=False))


if __name__ == "__main__":
    main()
