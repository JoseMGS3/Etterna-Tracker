import unittest
from scripts.native_mina_replay_evidence import rounding_evidence,mine_evidence,normalized_wife,wife3_j4

class ReplayEvidenceTests(unittest.TestCase):
    def test_rounding_feasible_only_at_boundary(self):
        self.assertTrue(rounding_evidence("0 0.022500 0\n",[0,1,0,0,0,0])["compatible"])
        self.assertFalse(rounding_evidence("0 0.022499 0\n",[0,1,0,0,0,0])["compatible"])
        self.assertFalse(rounding_evidence("0 0.022500 0\n",[0,0,1,0,0,0])["compatible"])
        self.assertFalse(rounding_evidence("0 0.022500 0\n",[1,1,0,0,0,0])["compatible"])
    def test_mines_require_matching_input_coordinates(self):
        v2="0 0.000000 0\n48 0.000000 1 4\n48 0.000000 1 4\n"
        self.assertTrue(mine_evidence(v2,["header\nM 48 1"],1)["compatible"])
        self.assertFalse(mine_evidence(v2,["header\nM 49 1"],1)["compatible"])
        self.assertFalse(mine_evidence(v2,[],1)["compatible"])
    def test_j4_penalties_and_miss(self):
        self.assertEqual(wife3_j4(0.),2.)
        self.assertEqual(wife3_j4(1.),-5.5)
        r=normalized_wife("0 0.000000 0\n48 1.000000 1\n",2,1,1,-3.75,0.)
        self.assertEqual(r["reconstructed_j4"],-3.75)
        self.assertEqual(r["centered_delta_pp"],0.)
        with self.assertRaises(ValueError):normalized_wife("0 0.000000 0\n",2,0,0,1.,0.)
