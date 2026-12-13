import unittest
from tracker.replay_evidence import judgment_evidence,wife_sensitivity
from pathlib import Path

class EvidenceDisplayTests(unittest.TestCase):
    def test_reconciled_rounding_separate_from_exact(self):
        native={"counts":[0,1,0,0,0,0],"normalized":[0,1,0,0,0,0],"judge_scale":1.,"let_go":0,"hold_missed":0,"mines":0}
        r=judgment_evidence(Path("."),{},"0 0.022500 0\n",native,0,0)
        self.assertEqual(r["judgments"],"compatible_totals")
        self.assertFalse(r["comparison"]["complete"])
    def test_sensitivity_gate_and_baseline(self):
        raw="0 0.010000 0\n48 0.010000 1\n"
        from tracker.replay_evidence import normalized_wife
        baseline=normalized_wife(raw,2,0,0,1.,10.)["reconstructed_j4"]
        r=wife_sensitivity(raw,2,0,0,baseline,10.)
        self.assertEqual(r["status"],"within_0_01_pp")
        self.assertEqual(r["sensitivity"]["points"][40]["delta_pp"],0.)
        self.assertGreaterEqual(r["sensitivity"]["best_grid"]["delta_pp"],0.)
        self.assertNotIn("sensitivity",wife_sensitivity(raw,2,0,0,.5,10.))
