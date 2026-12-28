import unittest
from unittest.mock import patch
import eprolo_read as ep
from cj_import import CJError

class EproloTests(unittest.TestCase):
    @patch.dict("os.environ",{},clear=True)
    def test_closed_without_confirmed_limits(self):
        client=ep.Client(None)
        with patch.object(client.opener,"open") as network:
            with self.assertRaises(CJError): client.catalogue()
            with self.assertRaises(CJError): client.request("add_order.html",{})
            network.assert_not_called()
    @patch.dict("os.environ",{"EPROLO_READ_CONFIRMED":"1","EPROLO_API_KEY":"test","EPROLO_API_SECRET":"test","EPROLO_FREE_DAILY":"100","EPROLO_FREE_MINUTE":"1","EPROLO_FREE_MONTHLY":"1000"},clear=True)
    def test_cap_minimum(self):
        self.assertEqual(ep.config()[2:],(12,1,180))
    def test_only_cn_exact_variant(self):
        c=ep.Client(None)
        with patch.object(c,"request",return_value={"variantlist":[{"id":"v","productid":"p","logistics_cost_list":[{"cost_list":[{"countrycode":"US","ship_method":"X","cost":0}]}]}]}):
            with self.assertRaises(CJError): c.china_freight("p","v")
