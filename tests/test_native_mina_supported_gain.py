import unittest
from unittest.mock import patch
from scripts.native_mina_supported_model import supported_prediction,parity_error,AdditiveRisk
from scripts.native_mina_supported_search import pareto,queue
try:
    import numpy
except ImportError:
    numpy=None

class SupportedTests(unittest.TestCase):
    def test_taper_and_uncertainty(self):
        cal={"bias":.01,"risk_center":[0.]*4,"risk_scale":[1.]*4,"risk_beta":[0.]*4,"risk_spread":.75}
        risk={"risk":{"local_fatigue":.01},"peak_bin_risk":.02,"unsupported_label_share":.1,"fatigue_support":.2}
        policy={"distance_p50":.1,"distance_p95":.3,"error_bands":[{"p90":.02},{"p90":.04},{"p90":.06}]}
        def forecast(d):
            base={"point":.93,"distribution":[(.90,.5),(.96,.5)],"nearest_distance":d,
                  "probabilities":{"0.9":1.,"0.93":.5,"0.965":0.}}
            return supported_prediction({"msd_strain":base,"local_calibrated":base},risk,cal,policy)
        lo,mid,hi=map(forecast,(.05,.2,.4))
        self.assertAlmostEqual(lo["point"],.94)
        self.assertAlmostEqual(mid["point"],.935)
        self.assertAlmostEqual(hi["point"],.93)
        self.assertTrue(lo["supported"])
        self.assertFalse(hi["supported"])
        self.assertGreater(hi["error_radius"],lo["error_radius"])
        for r in (lo,mid,hi):
            self.assertAlmostEqual(sum(w for _,w in r["distribution"]),1.)
            self.assertLessEqual(r["robust_p90"],1.)

    def test_numeric_parity_does_not_ignore_structure(self):
        self.assertLess(parity_error({"a":[.1]},{"a":[.1+1e-15]}),1e-12)
        self.assertGreater(parity_error({"a":1},{"b":1}),1e-12)

    def test_pareto_and_unique_queue(self):
        def row(k,rate,g,p):
            return {"chart_key":k,"chart_id":k,"title":k,"rate":rate,"dominant":"Stream","msds":{"Overall":26.},
                    "gain":{"expected_gain":g,"unresolved_mass":0.},
                    "models":{"supported":{"robust_p90":p,"robust_p93":.5,"error_radius":.02,
                                           "point":.94,"nearest_distance":.1,"error_interval":[.92,.96]}},
                    "risk":{"unsupported_label_share":.01},"additive":{"risk":.005}}
        a,b,c,d=row("a",1.,.02,.8),row("b",1.,.015,.9),row("c",1.,.005,.7),row("a",.95,.01,.95)
        f=pareto([a,b,c,d])
        self.assertNotIn(c,f)
        q=queue(f)
        self.assertEqual(len(q),2)
        self.assertEqual(len({x["chart_key"] for x in q}),2)

    @unittest.skipIf(numpy is None,"NumPy required")
    def test_additive_model_shares_evidence(self):
        keys=[((("Stream",200,False),),(s,1,0,0,0)) for s in (2,6,10)]
        train=[{"score_key":str(i),"chart_key":str(i)} for i in range(40)]
        replays={p["score_key"]:{keys[0]:(1000,1),keys[1]:(1000,10),keys[2]:(1000,50)} for p in train}
        with patch("scripts.native_mina_supported_model.first_cells",return_value=[(None,p) for p in train]):
            m=AdditiveRisk(train,replays)
        lo=m.profile({keys[0]:(1000,0)})["risk"]
        hi=m.profile({keys[2]:(1000,0)})["risk"]
        self.assertGreater(hi,lo)
        self.assertTrue(0<lo<hi<1)
        new=((("Minitrills",380,False),),(8,2,1,1,0))
        self.assertEqual(m.profile({new:(10,0)})["unknown_label_share"],1.)
