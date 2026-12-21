import unittest
from scripts.native_mina_rating_transition import compare_captures
from scripts.native_mina_audit import SKILLS

class RatingTransitionTests(unittest.TestCase):
    def test_new_score_and_pb_change(self):
        first={"score_key":"S1","chart_key":"X1","rate":1.,"goal":.93,"valid":True,"failed":False,"no_cc":True,"calc_version":527,"values":dict.fromkeys(SKILLS,20.),"pb":True}
        second=dict(first,score_key="S2",goal=.95)
        r=compare_captures([first],[dict(first,pb=False),second])
        self.assertEqual(r["new_eligible_scores"],1)
        self.assertEqual(r["common_pb_flags_changed"],1)
        self.assertEqual(r["common_score_fields_changed"],0)
