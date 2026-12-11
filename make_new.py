#!/usr/bin/env python3
"""Diff the latest hunt results against the seen-state and emit only NEW bargains.

Reads  : latest.json (written by hunt.py), state/seen.json (list of URLs)
Writes : results/new_bargains.json {"run_at": ..., "bargains": [...]},
         state/seen.json (updated with the new bargain URLs)
"""
import json
import os

HERE = os.path.dirname(os.path.abspath(__file__))


def load(path, default):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return default


def main():
    latest = load(os.path.join(HERE, "latest.json"), {})
    raw_seen = load(os.path.join(HERE, "state", "seen.json"), [])
    # V2: seen maps url -> last reported price (migrates legacy list format).
    seen = {u: None for u in raw_seen} if isinstance(raw_seen, list) else dict(raw_seen)
    # Strict gate (2026-12-12): new/drop/agent candidates obey the same
    # rules as the Telegram report -- confirmed available, condition
    # 目立った傷や汚れなし or better, fresh detail check. Fail closed.
    from strict_filter import reject_reason
    bargains = [b for b in latest.get("bargains", [])
                if reject_reason({**b, "eligible": True}) is None]
    new = []
    for b in bargains:
        url = b.get("url")
        if not url:
            continue
        if url not in seen:
            new.append(b)
        elif b.get("price_drop_from") and seen[url] and b["price_jpy"] < seen[url]:
            new.append(b)  # significant drop since last report: re-notify
    for b in new:
        seen[b["url"]] = b["price_jpy"]
    os.makedirs(os.path.join(HERE, "results"), exist_ok=True)
    with open(os.path.join(HERE, "results", "new_bargains.json"), "w", encoding="utf-8") as f:
        json.dump({"run_at": latest.get("run_at"), "bargains": new}, f,
                  ensure_ascii=False, indent=1)
    with open(os.path.join(HERE, "state", "seen.json"), "w", encoding="utf-8") as f:
        json.dump(seen, f, ensure_ascii=False, indent=1)
    print(f"bargains={len(bargains)} new={len(new)} seen_total={len(seen)}")


if __name__ == "__main__":
    main()
