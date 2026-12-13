import unittest
from types import SimpleNamespace
from tracker.replay_execution import compare_execution
from tracker.replay_evidence import normalized_wife,wife_sensitivity

class ExecutionTests(unittest.TestCase):
    def test_terminal_suffix_vs_interior(self):
        g=SimpleNamespace(anchors={(0,0):0,(1,48):500,(2,96):1000},lifts=set())
        w={"head_count":2,"reconstructed_j4":.9,"saved_ssr_norm_percent":.6}
        ev=lambda r,c:[r,0,c,0,2.]
        r=compare_execution([ev(0,0),ev(48,1)],g,w,identity={})
        self.assertEqual(r["state"],"incomplete_execution_compatible")
        self.assertEqual(r["missing_heads"],1)
        self.assertTrue(r["exclude_experimental_training"])
        r=compare_execution([ev(0,0),ev(96,2)],g,w,identity={})
        self.assertEqual(r["state"],"missing_interior_or_mixed_heads")
        self.assertFalse(r["exclude_experimental_training"])
        self.assertEqual(compare_execution([ev(0,0),ev(48,3)],g,w,identity={})["state"],"unresolved")
    def test_refinement_never_worse(self):
        raw="0 -0.010123 0\n48 -0.015321 1\n"
        b=normalized_wife(raw,2,0,0,1.,-12.722)["reconstructed_j4"]
        r=wife_sensitivity(raw,2,0,0,b,-12.722)["sensitivity"]
        self.assertEqual(len(r["points"]),81)
        self.assertGreaterEqual(r["best_refined"]["delta_pp"],r["best_grid"]["delta_pp"])
        self.assertGreaterEqual(r["best_refined"]["delta_pp"],r["median_center"]["delta_pp"])
