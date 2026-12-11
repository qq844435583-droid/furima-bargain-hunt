#!/usr/bin/env python3
"""Send report.txt via Telegram once per JST hour slot.

Skips gracefully when Telegram secrets are not configured yet, so the
workflow stays green. Records the slot only after Telegram accepts.
"""
import json
import os
import sys
from datetime import datetime, timedelta, timezone

HERE = os.path.dirname(os.path.abspath(__file__))
SLOT_PATH = os.path.join(HERE, "state", "report_sent.json")
JST = timezone(timedelta(hours=9))


def main():
    if not os.environ.get("TELEGRAM_BOT_TOKEN") or not os.environ.get("TELEGRAM_CHAT_ID"):
        print("Telegram secrets not configured; report generated but not sent")
        return
    slot = datetime.now(JST).strftime("%Y-%m-%d %H")
    try:
        with open(SLOT_PATH, encoding="utf-8") as f:
            sent = json.load(f)
    except Exception:
        sent = {}
    if sent.get("slot") == slot and os.environ.get("FORCE_REPORT") != "true":
        print(f"Report already sent for slot {slot}; skipping")
        return
    import notify
    with open(os.path.join(HERE, "report.txt"), encoding="utf-8") as f:
        message = f.read()
    try:
        notify.send(message)
    except (ValueError, RuntimeError) as e:
        sys.exit(str(e))
    os.makedirs(os.path.dirname(SLOT_PATH), exist_ok=True)
    with open(SLOT_PATH, "w", encoding="utf-8") as f:
        json.dump({"slot": slot}, f)
    print(f"Telegram report sent for slot {slot}")


if __name__ == "__main__":
    main()
