"""Fail-closed recommendation gate. Platform adapters must supply explicit evidence."""
from datetime import datetime, timezone
import re
import unicodedata
from accessory_filter import is_accessory

ALLOWED = {'新品未使用', '未使用に近い', '目立った傷や汚れなし'}

def norm(value):
    return re.sub(r'[\s、,，・]', '', unicodedata.normalize('NFKC', str(value or ''))).casefold()

def reject_reason(item, now=None, max_age_seconds=300):
    if not isinstance(item, dict):
        return 'invalid_item'
    if is_accessory(item):
        return 'accessory_only'
    if item.get('eligible') is not True:
        return 'existing_rules'
    if item.get('available') is not True:
        return 'not_confirmed_available'
    if norm(item.get('condition')) not in ALLOWED:
        return 'condition'
    if any(item.get(k) is not None and item.get(k) is not False for k in ('sold', 'reserved', 'deleted')):
        return 'unavailable_or_conflicting'
    for key in ('group', 'model', 'title', 'name'):
        text = unicodedata.normalize('NFKC', str(item.get(key) or ''))
        # Removed from scope by the user: Anker Soundcore Space Q45
        # (2026-12-09) and Sony WF-1000XM5 (2026-12-02). Bose QC45 /
        # QuietComfort 45 headphones remain IN scope and must not match.
        if re.search(r'(?:anker|soundcore)[^a-z0-9]{0,20}(?:space\s*)?q\s*45|space\s*q\s*45', text, re.I):
            return 'blacklist'
        if re.search(r'wf[\s-]*1000\s*xm5', text, re.I):
            return 'blacklist'
    if item.get('detail_checked') is not True:
        return 'detail_not_checked'
    try:
        checked = datetime.fromisoformat(str(item['detail_checked_at']).replace('Z','+00:00'))
        if checked.tzinfo is None:
            return 'invalid_timestamp'
        age = ((now or datetime.now(timezone.utc))-checked).total_seconds()
        if not 0 <= age <= max_age_seconds:
            return 'stale_detail'
    except (KeyError, TypeError, ValueError, OverflowError):
        return 'invalid_timestamp'
    return None

def filter_items(items, **kwargs):
    return [item for item in items if reject_reason(item, **kwargs) is None]

def recheck(item, fetch_detail, now=None):
    """Callback must read current detail for the exact URL, returning normalized facts.
    Never reuse listing/search availability or condition when details fail.
    Existing eligibility must be recomputed using existing rules on current details.
    """
    try:
        facts = fetch_detail(item['url'])
        if not isinstance(facts, dict) or facts.get('url') != item['url']:
            return None
        current = dict(item)
        for key in ('available','condition','eligible','sold','reserved','deleted','detail_checked','detail_checked_at','device_confirmed','accessory_only','subcategory','category_name'):
            current.pop(key, None)
        current.update(facts)
        return current if reject_reason(current, now=now) is None else None
    except Exception:
        return None
