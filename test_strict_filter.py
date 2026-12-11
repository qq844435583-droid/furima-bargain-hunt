import unittest
from datetime import datetime, timezone, timedelta
from strict_filter import reject_reason, recheck, filter_items

NOW = datetime(2026,12,12,tzinfo=timezone.utc)
BASE = dict(eligible=True, available=True, condition='目立った傷や汚れなし', detail_checked=True, detail_checked_at=NOW.isoformat(), title='Sony XM5', url='https://jp.mercari.com/item/m123')
class Tests(unittest.TestCase):
    def test_allowed(self):
        for c in ['新品、未使用','未使用に近い','目立った傷や汚れなし']:
            self.assertIsNone(reject_reason(dict(BASE,condition=c),NOW))
    def test_bad_condition(self):
        for c in ['やや傷や汚れあり','傷や汚れあり','全体的に状態が悪い',None,'美品',4]:
            self.assertIsNotNone(reject_reason(dict(BASE,condition=c),NOW))
    def test_availability(self):
        for a in [False,None,1,'true','sold']:
            self.assertIsNotNone(reject_reason(dict(BASE,available=a),NOW))
    def test_conflict(self):
        for k in ['sold','reserved','deleted']:
            self.assertIsNotNone(reject_reason(dict(BASE,**{k:True}),NOW))
    def test_stale(self):
        for t in [None,(NOW-timedelta(minutes=6)).isoformat(),(NOW+timedelta(seconds=1)).isoformat()]:
            self.assertIsNotNone(reject_reason(dict(BASE,detail_checked_at=t),NOW))
    def test_blacklist(self):
        # Anker Soundcore Space Q45 and WF-1000XM5 were removed from scope;
        # Bose QC45 remains monitored and must pass.
        for t in ['Anker Soundcore Space Q45','Soundcore Q45','Sony WF-1000XM5']:
            self.assertEqual(reject_reason(dict(BASE,title=t),NOW),'blacklist')
        for t in ['BOSE QC45','QuietComfort 45']:
            self.assertIsNone(reject_reason(dict(BASE,title=t),NOW))
    def test_existing_rules(self):
        self.assertIsNotNone(reject_reason(dict(BASE,eligible=False),NOW))
    def test_detail_failure(self):
        self.assertIsNone(recheck(BASE,lambda url: None,NOW))
        self.assertIsNone(recheck(BASE,lambda url: {'url':url,'available':True},NOW))
    def test_sold_after_search(self):
        self.assertIsNone(recheck(BASE,lambda url: dict(BASE,available=False),NOW))
    def test_current(self):
        self.assertEqual(recheck(BASE,lambda url: dict(BASE),NOW),BASE)
    def test_empty(self):
        self.assertEqual(filter_items([dict(BASE,available=False)],now=NOW),[])
if __name__=='__main__': unittest.main()
