import unittest
from scripts.native_mina_offset_coverage import summarize_offsets,centered_wife3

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
