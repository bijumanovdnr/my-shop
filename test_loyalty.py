"""Offline tests for partial payments, reward balances, referral, consent and posting."""
import sqlite3
import unittest
import time
import loyalty, payments
from main import Shop, TelegramError
import test_main

class LoyaltyTest(unittest.TestCase):
    setUp=test_main.ShopTest.setUp
    tearDown=test_main.ShopTest.tearDown
    msg=test_main.ShopTest.msg
    click=test_main.ShopTest.click

    def order(self,uid=4,status="yangi",payment="pending",cost=None,total=250000):
        with self.db:
            return self.db.execute("INSERT INTO orders(uid,product,title,price,size,color,nonce,status,payment,actual_cost) VALUES(?,?,?,?,?,?,?,?,?,?) RETURNING id",
                (uid,1,"Kiyim",total,"M","Qora",self.sequence+time.time_ns()%1000000000,status,payment,cost)).fetchone()["id"]

    def get(self,oid):
        return self.db.execute("SELECT * FROM orders WHERE id=?",(oid,)).fetchone()

    def connect(self):
        self.click(1,"manage:48")
        self.msg(1,"@donwear_otziv")
        self.assertEqual(loyalty.channel(self.app),"@donwear_otziv")

    def test_payment_gated_and_partial_flow(self):
        oid=self.order()
        self.click(1,f"finplan:{oid}")
        self.assertIsNone(loyalty.plan(self.app,oid))
        self.click(4,"manage:52")
        self.assertFalse(self.app.setting("finance:enabled"))
        self.click(1,"manage:52")
        self.click(1,f"finplan:{oid}")
        self.msg(1,"200000")
        self.click(1,f"finok:{oid}")
        p=loyalty.plan(self.app,oid)
        self.assertEqual(p["advance"],200000)
        self.assertEqual(p["total"]-p["advance"],50000)
        self.click(1,f"apayok:{oid}:1")
        self.assertEqual(self.get(oid)["payment"],"pending")
        self.click(1,f"apayok:{oid}:3")
        self.assertEqual(self.get(oid)["payment"],"partial")
        self.msg(4,f"/cancel {oid}")
        self.assertEqual(self.get(oid)["status"],"yangi")
        self.msg(1,f"/status {oid} qabul")
        self.msg(1,f"/status {oid} yolda")
        self.msg(1,f"/status {oid} tayyor")
        self.msg(1,f"/status {oid} yetkazildi")
        self.assertEqual(self.get(oid)["status"],"tayyor")
        self.click(1,f"apayok:{oid}:1")
        self.msg(1,f"/cost {oid} 200000")
        self.msg(1,f"/status {oid} yetkazildi")
        self.assertEqual(loyalty.balance(self.db,4),2500)
        self.assertEqual(self.get(oid)["status"],"yetkazildi")
        self.assertTrue(any("Mahsulotni baholash" in str(p) for _,p in self.api.actions if p.get("chat_id")==4))

    def test_unsafe_advance_no_plan(self):
        oid=self.order(total=250000)
        self.click(1,"manage:52")
        self.click(1,f"finplan:{oid}")
        self.msg(1,"240000")
        self.click(1,f"finok:{oid}")
        self.assertIsNone(loyalty.plan(self.app,oid))

    def test_verified_review_consent_and_no_duplicate(self):
        self.connect()
        oid=self.order(status="yetkazildi",payment="paid",cost=150000)
        loyalty.settle(self.app,oid)
        self.click(5,f"rate:{oid}:1")
        self.msg(5,"not mine")
        self.assertIsNone(self.db.execute("SELECT * FROM reviews").fetchone())
        self.click(4,f"review:{oid}")
        self.click(4,f"rate:{oid}:1")
        self.msg(4,"Kiyim biroz kichik keldi",photo=True)
        self.click(4,f"consent:{oid}:1")
        self.click(4,f"consent:{oid}:1")
        self.assertEqual(loyalty.balance(self.db,4),7500)
        self.click(4,f"revpost:{oid}")
        self.assertFalse(any(m.startswith("send") and p.get("chat_id")=="@donwear_otziv" for m,p in self.api.actions))
        self.click(1,f"revpost:{oid}")
        self.click(1,f"revpost:{oid}")
        posts=[p for m,p in self.api.actions if m=="sendPhoto" and p.get("chat_id")=="@donwear_otziv"]
        self.assertEqual(len(posts),1)
        self.assertIn("biroz kichik",posts[0]["caption"])
        self.assertIn("bonus",posts[0]["caption"])
        self.assertEqual(self.get(oid)["payment"],"paid")

    def test_private_review_and_corrected_cost(self):
        oid=self.order(status="yetkazildi",payment="paid",cost=200000)
        self.click(4,f"rate:{oid}:5")
        self.msg(4,"Yaxshi")
        self.click(4,f"consent:{oid}:0")
        self.assertEqual(loyalty.balance(self.db,4),4500)
        self.click(1,f"revpost:{oid}")
        self.assertEqual(self.db.execute("SELECT status FROM reviews").fetchone()[0],"private")
        self.msg(1,f"/cost {oid} 245000")
        self.assertEqual(loyalty.balance(self.db,4),500)
        self.click(1,f"apayok:{oid}:2")
        self.assertEqual(loyalty.balance(self.db,4),0)

    def test_referral_and_discount_cancel(self):
        ref=self.order(status="yetkazildi",payment="paid",cost=50000)
        loyalty.settle(self.app,ref)
        self.msg(5,"/start ref_4")
        self.msg(5,"/start ref_5")
        first=self.order(uid=5,status="yetkazildi",payment="paid",cost=100000)
        loyalty.settle(self.app,first)
        loyalty.settle(self.app,first)
        second=self.order(uid=5,status="yetkazildi",payment="paid",cost=100000)
        loyalty.settle(self.app,second)
        self.assertEqual(loyalty.balance(self.db,4),5500)
        oid=self.order()
        self.click(4,f"coinuse:{oid}")
        self.click(4,f"coinuse:{oid}")
        self.click(1,"manage:52")
        self.click(1,f"finplan:{oid}")
        self.msg(1,"180000")
        self.click(1,f"finok:{oid}")
        self.assertEqual(loyalty.plan(self.app,oid)["discount"],5500)
        self.assertEqual(loyalty.balance(self.db,4),0)
        self.msg(4,f"/cancel {oid}")
        self.assertEqual(loyalty.balance(self.db,4),5500)

    def test_profile_coin_flow_and_no_double_spend(self):
        import customer_profile
        earned=self.order(status="yetkazildi",payment="paid",cost=200000)
        loyalty.settle(self.app,earned)
        loyalty.settle(self.app,earned)
        def check(balance,earned,used):
            p=customer_profile.profile(self.db,{"id":"4"})
            self.assertEqual(p["coin_balance"],balance)
            self.assertEqual(p["coin_summary"],{"earned":earned,"used":used})
        check(2500,2500,0)
        self.msg(4,"/start bonus")
        self.assertIn("2,500 coin",self.api.actions[-1][1]["text"])
        b,c=self.order(),self.order()
        self.msg(4,"/start orders")
        self.assertIn(f"coinuse:{b}",str(self.api.actions[-1][1]))
        self.click(5,f"coinuse:{b}")
        self.assertFalse(self.app.setting(f"coin:request:{b}"))
        for oid in (b,c):
            self.click(4,f"coinuse:{oid}")
        self.click(1,"manage:52")
        for oid,discount in ((b,2500),(c,0)):
            self.click(1,f"finplan:{oid}")
            self.msg(1,"180000")
            self.click(1,f"finok:{oid}")
            self.click(1,f"finok:{oid}")
            self.assertEqual(loyalty.plan(self.app,oid)["discount"],discount)
            check(0,2500,2500)
        self.click(1,f"apayok:{b}:3")
        self.assertEqual(self.get(b)["payment"],"partial")
        check(0,2500,2500)
        self.click(1,f"apayok:{b}:2")
        self.assertEqual(self.get(b)["payment"],"refunded")
        check(2500,2500,0)
        self.click(1,f"apayok:{earned}:2")
        check(0,0,0)
        other=customer_profile.profile(self.db,{"id":"5"})
        self.assertEqual(other["coin_balance"],0)
        self.assertEqual(other["coin_summary"],{"earned":0,"used":0})
        self.assertEqual(other["orders"],[])

    def test_smm_approval_and_no_repeat(self):
        self.click(4,"smm:1")
        self.assertFalse(self.app.setting("smm:draft"))
        self.click(1,"smm:1")
        self.assertEqual(self.app.setting("smm:status"),"draft")
        self.assertEqual(len(self.channel_posts()),0)
        self.click(1,"manage:54")
        self.click(1,"manage:54")
        self.assertEqual(len(self.channel_posts()),1)

    def channel_posts(self):
        return [(m,p) for m,p in self.api.actions if m.startswith("send") and p.get("chat_id")==-1004444]
