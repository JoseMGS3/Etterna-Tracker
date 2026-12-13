import unittest
from scripts.native_mina_offset_coverage import summarize_offsets,centered_wife3,compare_totals,replay_counts_j4

class OffsetCoverageTests(unittest.TestCase):
    def test_centering_retains_penalties(self):
        events=[[i,20.,i%4,0,0.] for i in range(30)]
        events.append([31,None,0,6,-4.5])
        self.assertEqual(summarize_offsets(events)["median_ms"],20.)
        self.assertEqual(summarize_offsets(events)["sd_ms"],0.)
        r=centered_wife3(events)
        self.assertAlmostEqual(r["centered_curve_fraction"],(60.-4.5)/60.)
    def test_insufficient_samples(self):
        with self.assertRaises(ValueError):summarize_offsets([[0,1.,0,0,2.]])
    def test_native_hold_and_mine_diagnostics(self):
        native={"counts":[1,0,0,0,0,0],"normalized":[1,0,0,0,0,0],"judge_scale":1.,
                "let_go":1,"hold_missed":2,"mines":0}
        self.assertTrue(compare_totals(native,[1,0,0,0,0,0],3,0)["complete"])
        r=compare_totals(dict(native,hold_missed=None),[0,1,0,0,0,0],1,2)
        self.assertEqual(set(r["reasons"]),{"missing_native_fields","tap_counts_differ","mine_counts_differ"})
        self.assertIn("MissedHold",r["missing_fields"])
        self.assertIsNone(r["hold_delta"])
    def test_upstream_float_windows(self):
        counts,boundary=replay_counts_j4("0 0.022500 0\n48 0.045001 1\n96 1.000000 2 2\nH 120 2\n144 0 3 4\n")
        self.assertEqual(counts,[1,0,1,0,0,1])
        self.assertEqual(boundary,1)
