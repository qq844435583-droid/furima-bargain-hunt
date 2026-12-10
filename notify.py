"""Send one pre-rendered report via Telegram. Secrets only from environment."""
import argparse, json, os, re, sys
from pathlib import Path
from urllib.request import Request, urlopen
from urllib.error import HTTPError, URLError

def send(message):
    token=os.environ.get('TELEGRAM_BOT_TOKEN',''); chat=os.environ.get('TELEGRAM_CHAT_ID','')
    if not re.fullmatch(r'\d+:[A-Za-z0-9_-]+',token) or not re.fullmatch(r'-?\d+',chat): raise ValueError('Telegram credentials missing or invalid')
    if len(message.encode('utf-16-le'))//2>4096: raise ValueError('Report exceeds Telegram limit; shorten report')
    req=Request(f'https://api.telegram.org/bot{token}/sendMessage',data=json.dumps({'chat_id':chat,'text':message,'link_preview_options':{'is_disabled':True}}).encode(),headers={'Content-Type':'application/json'})
    try:
        with urlopen(req,timeout=20) as r: result=json.load(r)
    except HTTPError as e: raise RuntimeError(f'Telegram HTTP {e.code}; no automatic retry') from None
    except (URLError,TimeoutError,OSError,ValueError): raise RuntimeError('Telegram delivery unknown or failed; no automatic retry') from None
    if result.get('ok') is not True: raise RuntimeError('Telegram rejected message')

def main():
    p=argparse.ArgumentParser(); p.add_argument('report',type=Path); p.add_argument('--dry-run',action='store_true'); a=p.parse_args()
    msg=a.report.read_text(encoding='utf-8')
    if a.dry_run: print(msg); return
    try: send(msg)
    except (ValueError,RuntimeError) as e: sys.exit(str(e))
    print('Telegram accepted report')
if __name__=='__main__': main()
