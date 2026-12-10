"""Offline report generator. No network or AI calls. Explicit input contract."""
import argparse, json, math
from pathlib import Path
from datetime import datetime, timezone, timedelta

JST = timezone(timedelta(hours=9))

def positive(v):
    return isinstance(v,(int,float)) and not isinstance(v,bool) and math.isfinite(v) and v>0

def clean(v):
    return ' '.join(str(v).split())[:180]

def render(data):
    if not isinstance(data,dict) or not isinstance(data.get('items'),list):
        raise ValueError('Expected normalized report object with items list; do not treat unknown schema as empty')
    run=clean(data['run_id']); status=data['status']
    if status not in ('ok','partial','failed'): raise ValueError('Invalid status')
    lines=[f'二手监控 | {clean(data["finished_at"])} JST',f'轮次: {run} | 状态: {status}']
    for key,label in [('searched_count','扫描商品'),('new_count','新增商品'),('drop_count','降价商品')]:
        val=data.get(key); lines.append(f'{label}: {val if isinstance(val,int) and val>=0 else "未知"}')
    for site,state in sorted(data.get('platforms',{}).items()): lines.append(f'{clean(site)}: {clean(state)}')
    best={}; seen=set()
    for x in data['items']:
        if not isinstance(x,dict) or x.get('eligible') is not True or x.get('available') is False: continue
        if not positive(x.get('price')) or not positive(x.get('reference')): continue
        if x.get('currency')!='JPY': continue
        url=x.get('url',''); category=clean(x.get('category','其他'))
        if not isinstance(url,str) or not url.startswith(('https://jp.mercari.com/','https://item.fril.jp/','https://paypayfleamarket.yahoo.co.jp/')) or any(c.isspace() for c in url): continue
        if url in seen: continue
        seen.add(url); ratio=x['price']/x['reference']
        if category not in best or ratio<best[category][0]: best[category]=(ratio,x)
    lines.append('分类低价候选（脚本初筛，非购买推荐）:')
    for ratio,x in sorted(best.values(),key=lambda z:z[0])[:5]:
        label='已核查（以记录为准）' if x.get('verified') is True else '未核查'
        lines.extend([f'{clean(x.get("title","未知"))} ¥{x["price"]:,.0f} | 参考差价 {(1-ratio)*100:+.1f}% | {label}',x['url']])
    if not best: lines.append('本轮没有可展示候选；不代表全市场没有好价。')
    if status!='ok': lines.append('覆盖不完整，请勿将缺失数据视为零。')
    return '\n'.join(lines)

def main():
    p=argparse.ArgumentParser(); p.add_argument('input',type=Path); p.add_argument('output',type=Path); a=p.parse_args()
    data=json.loads(a.input.read_text(encoding='utf-8')); a.output.write_text(render(data)+'\n',encoding='utf-8')
if __name__=='__main__': main()
