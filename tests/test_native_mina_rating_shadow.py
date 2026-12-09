import unittest
from scripts.native_mina_rating_shadow import compare_live,SKILLS

class RatingShadowTests(unittest.TestCase):
    def test_equal_rating_values_do_not_prove_pb_identity(self):
        a={"score_key":"a","chart_key":"X1","rate":1.,"goal":.95,"calc_version":527,"valid":True,
           "no_cc":True,"failed":False,"pb":True,"values":dict.fromkeys(SKILLS,20.)}
        b=dict(a,score_key="b",pb=False)
        self.assertTrue(compare_live([a,b],[dict(a),dict(b)])["exact_inventory_and_pb"])
        result=compare_live([a,b],[dict(a,pb=False),dict(b,pb=True)])
        self.assertFalse(result["exact_inventory_and_pb"])
        self.assertEqual(result["pb_identity_differences"],2)
        self.assertEqual(result["changed_score_fields"],0)
        self.assertFalse(compare_live([a,b],[a])["exact_inventory_and_pb"])
