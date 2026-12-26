import unittest
import test_main
import payment_receipts as pr
import loyalty

class PaymentReceiptsTest(unittest.TestCase):
    setUp=test_main.ShopTest.setUp
    tearDown=test_main.ShopTest.tearDown
    msg=test_main.ShopTest.msg
    click=test_main.ShopTest.click

    def order(self,uid=4):
        with self.db:
            oid=self.db.execute("INSERT INTO orders(uid,product,title,price,size,color,nonce,status,payment) VALUES(?,?,?,?,?,?,?,?,?) RETURNING id",(uid,1,"Palto",250000,"L","Qora",uid,"qabul","pending")).fetchone()["id"]
            self.db.execute("INSERT INTO payment_plans(oid,cost,total,advance,discount,created) VALUES(?,?,?,?,?,?)",(oid,160000,250000,175000,0,1))
        return oid
    def set_card(self,number="0000000000000000"):
        self.click(1,"paycard:1")
        self.msg(1,number+"\nSinov Egasi")
    def activate(self):
        self.click(1,"manage:52")
        self.click(1,"paycard:2")
        self.click(1,f"payenable:{pr.card(self.app)['version']}")

    def test_card_private_disabled_and_replace(self):
        oid=self.order()
        self.click(4,"paycard:1")
        self.msg(4,"0000000000000000\nSinov Egasi")
        self.assertFalse(pr.card(self.app))
        self.set_card()
        self.assertFalse(pr.enabled(self.app))
        self.click(4,f"payorder:{oid}")
        self.assertNotIn("0000 0000",str(self.api.actions[-1]))
        self.activate()
        self.click(5,f"payorder:{oid}")
        self.assertEqual(self.api.actions[-1][0],"answerCallbackQuery")
        self.click(4,f"payorder:{oid}")
        self.assertIn("0000 0000 0000 0000",str(self.api.actions[-1]))
        self.assertTrue(self.api.actions[-1][1]["protect_content"])
        self.set_card("1111111111111111")
        self.assertFalse(pr.enabled(self.app))
        self.click(1,"payenable:1")
        self.assertFalse(pr.enabled(self.app))
        self.activate()
        self.click(4,f"payorder:{oid}")
        self.assertIn("1111 1111 1111 1111",str(self.api.actions[-1]))

    def test_receipt_review_and_remainder(self):
        oid=self.order()
        self.set_card()
        self.activate()
        self.click(4,f"payorder:{oid}")
        self.click(4,f"paysend:{oid}")
        self.msg(4,"chek",photo=True)
        pid=self.sequence
        row=pr.order(self.app,oid)
        self.assertEqual(row["payment"],"pending")
        self.assertEqual(pr.proof(self.app,pid)["state"],"pending")
        self.click(5,f"payaccept:{pid}")
        self.assertEqual(pr.order(self.app,oid)["payment"],"pending")
        self.click(1,f"payreview:{pid}")
        self.assertEqual(self.api.actions[-1][0],"sendPhoto")
        self.click(1,f"payaccept:{pid}")
        self.assertEqual(pr.order(self.app,oid)["payment"],"partial")
        self.assertEqual(pr.proof(self.app,pid)["state"],"approved")
        self.click(1,f"payaccept:{pid}")
        self.assertEqual(pr.order(self.app,oid)["payment"],"partial")
        with self.db: self.db.execute("UPDATE orders SET status='tayyor' WHERE id=?",(oid,))
        self.click(4,f"payorder:{oid}")
        self.assertIn("75", self.api.actions[-1][1]["text"])
        self.click(4,f"paysend:{oid}")
        self.msg(4,"same",photo=True)
        self.assertIn("oldin yuborilgan",self.api.actions[-1][1]["text"])
        self.sequence+=1
        self.app.handle({"update_id":self.sequence,"message":{"from":{"id":4},"chat":{"id":4,"type":"private"},"photo":[{"file_id":"new-proof","file_unique_id":"unique-proof"}]}})
        pid=self.sequence
        self.click(1,f"payreject:{pid}")
        self.assertEqual(pr.proof(self.app,pid)["state"],"rejected")
        self.assertEqual(pr.order(self.app,oid)["payment"],"partial")

    def test_invalid_card_and_no_commands_leak(self):
        self.click(1,"paycard:1")
        self.msg(1,"0000000000000000\nSinov Egasi\n123")
        self.assertFalse(pr.card(self.app))
        self.assertNotIn("123",str(self.api.actions[-1]))
        self.set_card()
        self.click(5,"paycard:6")
        self.assertEqual(self.api.actions[-1][0],"answerCallbackQuery")
        self.click(1,"manage:27")
        self.assertIn("paycard:0",str(self.api.actions[-1]))
