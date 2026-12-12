"""Opt-in, bounded catalog expansion for furima-bargain-hunt. No network code."""
import re
import hashlib
import unicodedata
from dataclasses import dataclass

@dataclass(frozen=True)
class Model:
    category: str
    name: str
    query: str
    pattern: str
    reject: str = ''
    period: int = 6

# Keep variants distinct. Search strings are not market-price evidence.
MODELS = (
    Model('game_consoles','ROG Ally X','ROG Ally X',r'\brog\s*ally\s*x\b',r'\bxbox\b',3),
    Model('game_consoles','Legion Go','Lenovo Legion Go',r'\blegion\s*go\b',r'\bgo\s*(?:s|2)\b',3),
    Model('wired_earphones','IE300','Sennheiser IE300',r'\bie\s*300\b'),
    Model('wired_earphones','IE600','Sennheiser IE600',r'\bie\s*600\b'),
    Model('wired_earphones','IE900','Sennheiser IE900',r'\bie\s*900\b'),
    Model('wired_earphones','HD650','Sennheiser HD650',r'\bhd\s*650\b'),
    Model('wired_earphones','HD660S2','Sennheiser HD660S2',r'\bhd\s*660\s*s2\b'),
    Model('wired_earphones','HD800S','Sennheiser HD800S',r'\bhd\s*800\s*s\b'),
    Model('bluetooth_earphones','Bowers & Wilkins Px7 S2e','B&W Px7 S2e',r'\bpx\s*7\s*s2e\b'),
    Model('bluetooth_earphones','Bowers & Wilkins Px8','B&W Px8',r'\bpx\s*8\b',r'\bpx\s*8\s*(?:s2|2)\b'),
    Model('bluetooth_earphones','Marshall Monitor III ANC','Marshall Monitor III ANC',r'\bmonitor\s*(?:iii|3)\s*anc\b'),
    Model('pc_parts','RTX 3090','RTX 3090 グラフィックボード',r'\brtx\s*3090\b',r'\b3090\s*ti\b'),
    Model('pc_parts','RTX 4090','RTX 4090 グラフィックボード',r'\brtx\s*4090\b',period=3),
    Model('pc_parts','RTX 5090','RTX 5090 グラフィックボード',r'\brtx\s*5090\b',r'\b5090\s*d\b',3),
    Model('pc_parts','RTX 5060 Ti 16GB','RTX 5060 Ti 16GB',r'(?=.*\brtx\s*5060\s*ti\b)(?=.*\b16\s*gb\b)',period=3),
    Model('pc_parts','RTX 4070 Super','RTX 4070 SUPER',r'\brtx\s*4070\s*super\b',r'\b4070\s*ti\b'),
    Model('pc_parts','RTX 5070 Ti','RTX 5070 Ti',r'\brtx\s*5070\s*ti\b',period=3),
    Model('pc_parts','RTX 5080','RTX 5080',r'\brtx\s*5080\b',period=3),
    Model('computers','Mac mini M4 Pro','Mac mini M4 Pro',r'(?=.*\bmac\s*mini\b)(?=.*\bm4\s*pro\b)'),
    Model('computers','Mac mini M2 Pro','Mac mini M2 Pro',r'(?=.*\bmac\s*mini\b)(?=.*\bm2\s*pro\b)'),
    Model('computers','Mac Studio M1 Max','Mac Studio M1 Max',r'(?=.*\bmac\s*studio\b)(?=.*\bm1\s*max\b)'),
    Model('computers','Mac Studio M2 Max','Mac Studio M2 Max',r'(?=.*\bmac\s*studio\b)(?=.*\bm2\s*max\b)'),
    Model('cameras','DJI Osmo Action 4','DJI Osmo Action 4',r'\b(?:osmo\s*)?action\s*4\b'),
    Model('cameras','DJI Osmo Action 5 Pro','DJI Osmo Action 5 Pro',r'\baction\s*5\s*pro\b'),
    Model('cameras','Insta360 X3','Insta360 X3',r'\binsta\s*360\s*x3\b'),
    Model('cameras','Insta360 X5','Insta360 X5',r'\binsta\s*360\s*x5\b'),
    Model('cameras','GoPro HERO12 Black','GoPro HERO12 Black',r'(?=.*\b(?:gopro\s*)?hero\s*12\b)(?=.*\bblack\b)'),
    Model('cameras','GoPro HERO13 Black','GoPro HERO13 Black',r'(?=.*\b(?:gopro\s*)?hero\s*13\b)(?=.*\bblack\b)'),
    Model('cameras','Sony a6400','SONY α6400 ボディ',r'(?:α|a|ilce[- ]?)6400\b',r'レンズのみ|レンズキット'),
    Model('cameras','Sony a6700','SONY α6700 ボディ',r'(?:α|a|ilce[- ]?)6700\b',r'レンズのみ|レンズキット'),
    Model('cameras','Ricoh GR III','RICOH GR III',r'\bgr\s*(?:iii|3)\b',r'\bgr\s*(?:iii|3)\s*x\b'),
    Model('cameras','Ricoh GR IIIx','RICOH GR IIIx',r'\bgr\s*(?:iii|3)\s*x\b'),
    Model('cameras','Fujifilm X100VI','FUJIFILM X100VI',r'\bx100\s*vi\b'),
    Model('smartphones','Pixel 8 Pro','Google Pixel 8 Pro',r'\bpixel\s*8\s*pro\b'),
    Model('smartphones','Pixel 9 Pro','Google Pixel 9 Pro',r'\bpixel\s*9\s*pro\b',r'\bpro\s*xl\b'),
    Model('smartphones','Galaxy S24 Ultra','Galaxy S24 Ultra',r'\b(?:galaxy\s*)?s24\s*ultra\b'),
    Model('smartphones','Galaxy S25 Ultra','Galaxy S25 Ultra',r'\b(?:galaxy\s*)?s25\s*ultra\b'),
    Model('wearables','Apple Watch Ultra 2','Apple Watch Ultra 2',r'\bapple\s*watch\s*ultra\s*2\b'),
    Model('wearables','Garmin Forerunner 265','Garmin Forerunner 265',r'\bforerunner\s*265\b'),
    Model('wearables','Garmin Forerunner 965','Garmin Forerunner 965',r'\bforerunner\s*965\b'),
    Model('peripherals','HHKB Professional HYBRID Type-S','HHKB HYBRID Type-S',r'(?=.*\bhhkb\b)(?=.*\bhybrid\b)(?=.*\btype[- ]?s\b)'),
    Model('peripherals','REALFORCE R3','REALFORCE R3',r'\brealforce\s*r3\b'),
    Model('peripherals','Logitech MX Master 3S','MX Master 3S',r'\bmx\s*master\s*3s\b'),
    Model('peripherals','Elgato Stream Deck XL','Elgato Stream Deck XL',r'\bstream\s*deck\s*xl\b'),
    Model('vr','Meta Quest 3S','Meta Quest 3S',r'\bquest\s*3s\b'),
    Model('audio','Marshall Stanmore III','Marshall Stanmore III',r'\bstanmore\s*(?:iii|3)\b'),
    Model('audio','Sonos Era 300','Sonos Era 300',r'\bera\s*300\b'),
    Model('nas','Synology DS923+','Synology DS923+',r'\bds\s*923\s*\+'),
    Model('nas','Synology DS224+','Synology DS224+',r'\bds\s*224\s*\+'),
)
BY_NAME = {x.name:x for x in MODELS}
assert len(BY_NAME)==len(MODELS)
# Strict title filter: reject likely accessories, incomplete or misleading listings.
PARTS = re.compile(r'ジャンク|故障|破損|動作未確認|通電未確認|訳あり|難あり|部品取り|'
                   r'のみ|単品ケース|空箱|保護フィルム|保護ガラス|交換用|互換|対応品|'
                   r'専用ケース|カバー|イヤーパッド|イヤーピース|キーキャップ|'
                   r'ストラップ|バンド|マウント|フィルター|冷却ファン|水冷ブロック|'
                   r'for parts|junk|repair|replacement|compatible',re.I)
# Only filter bare GPU cards, not entire PCs or laptops containing the GPU.
GPU_OTHER = re.compile(r'ゲーミング\s*pc|パソコン|ノート\s*pc|ノートパソコン|デスクトップ|'
                       r'自作\s*pc|\b(?:laptop|notebook|desktop|gaming\s*pc)\b',re.I)
# Previously removed models remain forbidden even in new groups.
BLACKLIST = re.compile(r'\bps4\b|playstation\s*4|wf[- ]?1000xm5|soundcore\s*(?:space\s*)?q45|'
                       r'iphone\s*(?:[1-9]|1[0-6])(?:\b|pro|plus|mini)|iphone\s*(?:x[rs]?|se)\b',re.I)

def normalized(s):
    t=unicodedata.normalize('NFKC',s or '').lower()
    # Python \b sees Japanese characters as word characters too. Separate
    # Japanese text from adjacent Latin model codes, without splitting α6400.
    jp=r'[\u3040-\u30ff\u3400-\u9fff]'
    t=re.sub(r'(?<=[a-z0-9])(?='+jp+r')|(?<='+jp+r')(?=[a-z0-9])',' ',t)
    return t

def matches(title, group):
    model=BY_NAME[group]
    t=normalized(title)
    # 本体のみ is allowed by existing rules except Switch; standalone accessory
    # terms remain excluded. Other occurrences of のみ fail closed.
    clean=t.replace('本体のみ','本体')
    if PARTS.search(clean) or BLACKLIST.search(clean): return False
    if re.search(r'(?:ケース|箱|充電器|ケーブル|レンズ|コントローラー)\s*(?:単品)?\s*$',clean): return False
    if model.category=='pc_parts' and GPU_OTHER.search(clean): return False
    if model.reject and re.search(model.reject,clean,re.I): return False
    return bool(re.search(model.pattern,clean,re.I))

def due(group,halfhour_slot):
    # Half-hour scanning (2026-12-12): period is in hours, so a 3h group
    # runs every 6 half-hour slots and a 6h group every 12, hash-staggered.
    model=BY_NAME[group]
    period_slots=model.period*2
    slot=int(hashlib.sha256(group.encode()).hexdigest()[:8],16)%period_slots
    return halfhour_slot%period_slots==slot

def install_groups(groups, periods, keywords):
    """Only add missing model groups; never overwrite existing settings."""
    existing={g for _,g,_ in groups}
    for model in MODELS:
        if model.name in existing: continue
        groups.append((model.category,model.name,model.query))
        periods[model.name]=model.period
        keywords[model.name]=[model.name]
