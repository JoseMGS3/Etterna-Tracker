import unittest
from scripts.native_mina_pattern_features import played_rows,pattern_profile,transition,analyze
try:
    import numpy
except ImportError:
    numpy=None

class TemporalTests(unittest.TestCase):
    def test_quarter_bpm_and_rate(self):
        rows=[[1,0.],[2,.075],[1,.15],[1,.225],[3,.3],[12,.375],[12,.45]]
        a,_=pattern_profile(played_rows(rows,1.))
        b,_=pattern_profile(played_rows(rows,.8))
        self.assertEqual(a["transition_count"],6)
        self.assertAlmostEqual(sum(v["share"] for v in a["patterns"].values()),1.)
        for k,v in a["patterns"].items():
            self.assertAlmostEqual(v["median_bpm_1_4"],200.)
            self.assertAlmostEqual(b["patterns"][k]["median_bpm_1_4"],160.)
        self.assertIn("single_trill_return",a["patterns"])
        self.assertIn("repeated_chord",a["patterns"])
        self.assertIn("single_jack",a["patterns"])

    def test_gap_and_invalid_geometry(self):
        p,_=pattern_profile(played_rows([[1,0.],[2,.075],[1,1.]],1.))
        self.assertEqual(p["gap_count"],1)
        self.assertEqual(p["transition_count"],1)
        for rows in ([[1,0.],[2,0.]],[[0,0.],[2,.1]],[[1,0.],[2,-1.]]):
            with self.assertRaises(ValueError):played_rows(rows,1.)

    @unittest.skipIf(numpy is None,"NumPy research dependency unavailable")
    def test_ethan_finite_profiles(self):
        rows=[[1<<(i%4),i*.075] for i in range(180)]
        fast,_,_=analyze(rows,1.)
        slow,_,_=analyze(rows,.85)
        for r in (fast,slow):
            self.assertEqual(r["strain"]["note_count"],180)
            for s in (r["strain"]["raw"],r["strain"]["graph"]):
                self.assertGreaterEqual(s["max"],s["p99"])
                self.assertGreaterEqual(s["p99"],s["p95"])
                self.assertIsNotNone(s["sustained"]["5"])
                self.assertIsNone(s["sustained"]["30"])
        self.assertGreater(slow["strain"]["duration_ms"],fast["strain"]["duration_ms"])
        self.assertNotEqual(slow["strain"]["sr"],fast["strain"]["sr"])
