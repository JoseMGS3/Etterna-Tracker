import unittest
from scripts.native_mina_rating_admission import exact_live
from scripts.native_mina_audit import SKILLS

class RatingAdmissionTests(unittest.TestCase):
    def test_exact_axes_and_inventory_required(self):
        zero={k:0. for k in SKILLS}
        r={"passed":True,"live_pb_identity_proven":True,"live_comparison":{"exact_inventory_and_pb":True,
            "live_rating_errors":dict(zero),"saved_vs_live_reconstruction_errors":dict(zero)}}
        self.assertTrue(exact_live(r))
        r["live_comparison"]["live_rating_errors"]["Overall"]=1e-8
        self.assertFalse(exact_live(r))
        r["live_comparison"]["live_rating_errors"]={}
        self.assertFalse(exact_live(r))
        r["live_comparison"]["live_rating_errors"]=zero
        r["live_comparison"]["exact_inventory_and_pb"]=False
        self.assertFalse(exact_live(r))
