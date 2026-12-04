import unittest
from tracker.theoretical_credit import theoretical_credit_4k, UPSTREAM_REVISION


class TheoreticalCreditTests(unittest.TestCase):
    def credit(self,side,acc,**kwargs):
        inputs=dict(chart_dan=10.,side=side,simulation={
            "status":"simulated","upstream_revision":UPSTREAM_REVISION,
            "player_dan_credit":None,"total_judgments":100,
            "accuracy_v1_percent":acc,"accuracy_v2_percent":acc},
            od_assigned=True,full_attempt=True,exclusion_reason="invalid modifier")
        inputs.update(kwargs)
        out=theoretical_credit_4k(**inputs)
        self.assertFalse(out["credit_eligible"])
        self.assertIsNone(out["player_dan_credit"])
        return out

    def test_rc_bar_and_jack_damping(self):
        self.assertAlmostEqual(self.credit("rc",96)["theoretical_dan_credit"],10)
        self.assertAlmostEqual(self.credit("rc",100,primary_tile="jack")["theoretical_dan_credit"],10.75)
        self.assertAlmostEqual(self.credit("rc",100,primary_tile="stream")["theoretical_dan_credit"],11.5)
        r=self.credit("rc",100)["theoretical_dan_credit_range"]
        self.assertAlmostEqual(r["min"],10.75)
        self.assertAlmostEqual(r["max"],11.5)
        self.assertAlmostEqual(self.credit("rc",91)["theoretical_dan_credit"],8.5)
        self.assertIsNone(self.credit("rc",90.9)["theoretical_dan_credit"])

    def test_ln_bar_floor_and_ceiling(self):
        self.assertAlmostEqual(self.credit("ln",97)["theoretical_dan_credit"],10)
        self.assertAlmostEqual(self.credit("ln",99.7)["theoretical_dan_credit"],10.7)
        self.assertAlmostEqual(self.credit("ln",91)["theoretical_dan_credit"],8.25)
        self.assertEqual(self.credit("ln",100,chart_dan=17.4)["theoretical_dan_credit"],17.5)
        self.assertEqual(self.credit("ln",92,chart_dan=1)["theoretical_dan_credit"],.5)

    def test_partial_unassigned_and_unverified(self):
        for options in ({"full_attempt":False},{"od_assigned":False}):
            self.assertIsNone(self.credit("rc",100,**options)["theoretical_dan_credit"])
        with self.assertRaises(ValueError):
            self.credit("rc",100,simulation={"status":"estimated"})
