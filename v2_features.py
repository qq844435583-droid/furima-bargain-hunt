"""V2 P2/P3: historical market reference, price-drop tracking, broad discovery.

History is asking-price history observed by the scraper, NOT verified sold
prices; consumers must label it as such. State lives in the repo under
state/ so it survives ephemeral Actions runners.
"""
import json
import os
import statistics
from datetime import datetime, timedelta, timezone

HERE = os.path.dirname(os.path.abspath(__file__))
HISTORY_PATH = os.path.join(HERE, "state", "group_history.jsonl")
TRACK_PATH = os.path.join(HERE, "state", "price_track.json")
DISCOVERY_PATH = os.path.join(HERE, "results", "discovery.json")
HISTORY_DAYS = 30
REFERENCE_DAYS = 7
TRACK_CAP = 5000

# Broad-discovery exploration queries (daily slot). Candidates are saved for
# agent review only; unknown models are never auto-recommended as bargains.
DISCOVERY_QUERIES = [
    "ゲーミングPC", "ミニPC メモリ32GB", "グラフィックボード",
    "ミラーレス一眼", "スマートウォッチ", "ワイヤレスヘッドホン",
    "携帯ゲーム機", "交換レンズ",
]
DISCOVERY_KEYWORDS = ("早い者勝ち", "売り切り", "引越し", "断捨離",
                      "本日限定", "格安", "最終値下げ", "まとめ売り")


def _now():
    return datetime.now(timezone.utc)


def load_reference_medians():
    """Median of recent per-run group medians (asking prices, n>=8 runs)."""
    if not os.path.exists(HISTORY_PATH):
        return {}
    cutoff = _now() - timedelta(days=REFERENCE_DAYS)
    buckets = {}
    try:
        with open(HISTORY_PATH, encoding="utf-8") as f:
            for line in f:
                try:
                    rec = json.loads(line)
                    ts = datetime.fromisoformat(rec["ts"])
                except Exception:
                    continue
                if ts < cutoff or rec.get("n", 0) < 8 or not rec.get("median"):
                    continue
                buckets.setdefault((rec["site"], rec["group"]), []).append(rec["median"])
    except OSError:
        return {}
    return {k: statistics.median(v) for k, v in buckets.items() if len(v) >= 3}


def append_group_history(group_stats):
    os.makedirs(os.path.dirname(HISTORY_PATH), exist_ok=True)
    cutoff = _now() - timedelta(days=HISTORY_DAYS)
    kept = []
    if os.path.exists(HISTORY_PATH):
        try:
            with open(HISTORY_PATH, encoding="utf-8") as f:
                for line in f:
                    try:
                        if datetime.fromisoformat(json.loads(line)["ts"]) >= cutoff:
                            kept.append(line.rstrip("\n"))
                    except Exception:
                        continue
        except OSError:
            kept = []
    ts = _now().isoformat()
    for st in group_stats:
        if st.get("median_jpy"):
            kept.append(json.dumps(
                {"ts": ts, "site": st["site"], "group": st["group"],
                 "median": st["median_jpy"], "n": st["count_usable"]},
                ensure_ascii=False))
    with open(HISTORY_PATH, "w", encoding="utf-8") as f:
        f.write("\n".join(kept) + "\n")


def load_price_track():
    try:
        with open(TRACK_PATH, encoding="utf-8") as f:
            data = json.load(f)
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def update_price_track(track, url, price, group):
    """Record price; return previous price if a significant drop occurred."""
    prev = track.get(url)
    drop_from = None
    if prev and prev.get("p") and price < prev["p"]:
        if prev["p"] - price >= 1000 and price <= 0.95 * prev["p"]:
            drop_from = prev["p"]
    track[url] = {"p": price, "t": _now().isoformat(), "g": group}
    return drop_from


def save_price_track(track):
    cutoff = _now() - timedelta(days=HISTORY_DAYS)
    items = []
    for url, rec in track.items():
        try:
            if datetime.fromisoformat(rec["t"]) >= cutoff:
                items.append((rec["t"], url, rec))
        except Exception:
            continue
    items.sort(reverse=True)
    pruned = {url: rec for _, url, rec in items[:TRACK_CAP]}
    os.makedirs(os.path.dirname(TRACK_PATH), exist_ok=True)
    with open(TRACK_PATH, "w", encoding="utf-8") as f:
        json.dump(pruned, f, ensure_ascii=False)


def grade(price, reference):
    """S/A/B/C grading vs reference asking-price median (spec section 4.3)."""
    if not reference:
        return None
    discount = round(1 - price / reference, 6)
    if discount >= 0.50:
        return "S"
    if discount >= 0.30:
        return "A"
    if discount >= 0.20:
        return "B"
    if discount >= 0.10:
        return "C"
    return "normal"


def save_discovery(candidates):
    os.makedirs(os.path.dirname(DISCOVERY_PATH), exist_ok=True)
    with open(DISCOVERY_PATH, "w", encoding="utf-8") as f:
        json.dump({"run_at": _now().isoformat(), "candidates": candidates[:100]},
                  f, ensure_ascii=False, indent=1)
