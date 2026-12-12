#!/usr/bin/env python3
"""Send the half-hour report via Telegram once per half-hour slot.

Strict filtering (2026-12-12): the report is regenerated immediately
before sending -- final candidates are rechecked on their detail pages
(report_adapter.build) and re-rendered, so a stale report.txt is never
sent. If regeneration fails, only a status message (no candidate links)
is sent; there is no fallback to the old file. Dedup key is UTC epoch//1800 (2026-12-12 half-hour patch); the slot
is recorded only after Telegram accepts, and a manual force_report
send is independent (does not consume the slot). Secrets unchanged.
"""
import json
import os
import sys
from datetime import datetime, timedelta, timezone

HERE = os.path.dirname(os.path.abspath(__file__))
SLOT_PATH = os.path.join(HERE, "state", "report_sent.json")
JST = timezone(timedelta(hours=9))


def regenerate():
    """Fresh detail recheck + render. Raises on failure."""
    import report
    import report_adapter
    latest = report_adapter.load(os.path.join(HERE, "latest.json"), {})
    new_bargains = report_adapter.load(
        os.path.join(HERE, "results", "new_bargains.json"), {})
    data = report_adapter.build(latest, new_bargains)
    with open(os.path.join(HERE, "report-input.json"), "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=1)
    message = report.render(data) + "\n"
    with open(os.path.join(HERE, "report.txt"), "w", encoding="utf-8") as f:
        f.write(message)
    print(f"regenerated report items={len(data['items'])} "
          f"strict={data['strict_stats']}")
    return message


def status_only_message(slot):
    return (f"二手监控 | {slot} JST\n"
            "状态: partial\n"
            "本轮发送前详情核查失败，覆盖不足；为避免推荐已售/成色不明商品，"
            "本轮不展示任何候选链接。合格商品: 未知（核查失败）。\n")


def main():
    if not os.environ.get("TELEGRAM_BOT_TOKEN") or not os.environ.get("TELEGRAM_CHAT_ID"):
        print("Telegram secrets not configured; report generated but not sent")
        return
    slot = int(datetime.now(timezone.utc).timestamp() // 1800)
    slot_label = datetime.now(JST).strftime("%Y-%m-%d %H:") + (
        "00" if datetime.now(JST).minute < 30 else "30")
    try:
        with open(SLOT_PATH, encoding="utf-8") as f:
            sent = json.load(f)
    except Exception:
        sent = {}
    if sent.get("slot") == slot and os.environ.get("FORCE_REPORT") != "true":
        print(f"Report already sent for slot {slot}; skipping")
        return
    try:
        message = regenerate()
    except Exception as e:  # never fall back to a stale report.txt
        print(f"report regeneration failed ({type(e).__name__}: {e}); "
              "sending status only")
        message = status_only_message(slot_label)
    import notify
    try:
        notify.send(message)
    except (ValueError, RuntimeError) as e:
        sys.exit(str(e))
    if os.environ.get("FORCE_REPORT") != "true":
        os.makedirs(os.path.dirname(SLOT_PATH), exist_ok=True)
        with open(SLOT_PATH, "w", encoding="utf-8") as f:
            json.dump({"slot": slot, "slot_label": slot_label}, f)
    print(f"Telegram report sent for slot {slot_label}")


if __name__ == "__main__":
    main()
