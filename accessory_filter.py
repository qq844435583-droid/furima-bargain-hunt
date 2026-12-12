"""Conservative title/category filtering; full-device bundles remain eligible."""
import re
import unicodedata

ACCESSORY = r'イヤホン(?:用)?(?:ケーブル|コード|線)|ヘッドホン(?:用)?(?:ケーブル|コード|線)|リケーブル|交換(?:用)?ケーブル|オーディオケーブル|mmcx(?:用)?ケーブル|2\s*pin(?:用)?ケーブル|自撮り棒|自撮棒|セルフィー(?:スティック|棒)|selfie[\s-]*stick|耳机线|自拍杆|headphone\s+cable|earphone\s+cable'
BUNDLE = r'(?:ケーブル|コード|自撮り棒|自拍杆|耳机线|stick)(?:付き|付属|付|セット|同梱|込み)|(?:本体|イヤホン|ヘッドホン|カメラ)\s*(?:と|\+|＋|＆|&)' 
ONLY = r'(?:のみ|単品|だけ|専用|用)\s*$|本体(?:なし|無し|はありません|付属しません)'

def is_accessory(item):
    if item.get('accessory_only') is True:
        return True
    def norm(v):
        return unicodedata.normalize('NFKC', str(v or '')).casefold()
    title = norm(item.get('title') or item.get('name'))
    category = norm(item.get('subcategory') or item.get('category_name'))
    if re.search(ACCESSORY, category):
        return True
    if not re.search(ACCESSORY, title):
        return False
    if re.search(ONLY, title):
        return True
    # A bundle is accepted only with independent positive device evidence.
    return not (item.get('device_confirmed') is True and re.search(BUNDLE, title))
