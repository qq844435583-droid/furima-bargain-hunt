import unittest
from accessory_filter import is_accessory
from strict_filter import reject_reason
from test_strict_filter import BASE, NOW

class TestAccessory(unittest.TestCase):
    def test_exclude(self):
        for title in ['IE200 リケーブル', 'イヤホンケーブル', 'ヘッドホン用コード', 'DJI 自撮り棒', 'Selfie Stick', '自拍杆', '耳机线', 'MMCXケーブル']:
            self.assertEqual(reject_reason(dict(BASE,title=title),NOW),'accessory_only',title)
    def test_keep_device(self):
        for title in ['Sony WH-1000XM5','Sennheiser IE200','DJI Osmo Pocket 3']:
            self.assertFalse(is_accessory({'title':title}))
    def test_bundle(self):
        self.assertFalse(is_accessory({'title':'DJI Osmo Pocket 3 自撮り棒付き','device_confirmed':True}))
        self.assertTrue(is_accessory({'title':'DJI Osmo Pocket 3 自撮り棒付き'}))
        self.assertTrue(is_accessory({'title':'IE200 イヤホンケーブルのみ','device_confirmed':True}))
    def test_category(self):
        self.assertTrue(is_accessory({'title':'DJI','subcategory':'自撮り棒'}))
