import unittest
from datetime import datetime
from scripts.native_mina_probability_v2 import forecast,crps,scenario_points,quantile

class ProbabilityV2Tests(unittest.TestCase):
    def test_weighted_crps(self):
        self.assertAlmostEqual(crps([(0.,.5),(1.,.5)],.5),.25)
        self.assertAlmostEqual(crps([(.9,1.)],.95),.05)
    def test_sparse_local_fallback_and_bounded(self):
        t=datetime(2026,1,1)
        rows=[{"chart_key":str(i),"goal":.95,"actual":.9+i*.002,"skill":"Stream","rate":1.,"msd":25.,"when":t} for i in range(20)]
        p={"dominant":"Technical","rate":1.,"msds":{"Overall":25.}}
        a,_=forecast(.95,p,rows,t,"global")
        b,diag=forecast(.95,p,rows,t,"local")
        self.assertEqual(a,b);self.assertTrue(diag["fallback"])
        d,_=forecast(.99,p,rows,t,"logit")
        self.assertTrue(all(0<x<1 for x,w in d))
        for n in (5,9,19):
            s=scenario_points(d,n)
            self.assertEqual(len(s),n)
            self.assertAlmostEqual(sum(x["probability"] for x in s),1.)
