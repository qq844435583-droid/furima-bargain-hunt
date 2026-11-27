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
    seen = set(load(os.path.join(HERE, "state", "seen.json"), []))
    bargains = latest.get("bargains", [])
    new = [b for b in bargains if b.get("url") and b["url"] not in seen]
    for b in new:
        seen.add(b["url"])
    os.makedirs(os.path.join(HERE, "results"), exist_ok=True)
    with open(os.path.join(HERE, "results", "new_bargains.json"), "w", encoding="utf-8") as f:
        json.dump({"run_at": latest.get("run_at"), "bargains": new}, f,
                  ensure_ascii=False, indent=1)
    with open(os.path.join(HERE, "state", "seen.json"), "w", encoding="utf-8") as f:
        json.dump(sorted(seen), f, ensure_ascii=False, indent=1)
    print(f"bargains={len(bargains)} new={len(new)} seen_total={len(seen)}")


if __name__ == "__main__":
    main()
