import unittest
from scripts.native_mina_probability_backtest import distribution,crps,scenarios,expected_gain

class ProbabilityTests(unittest.TestCase):
    def test_crps_and_weights(self):
        self.assertAlmostEqual(crps([0.,1.],.5),.25)
        self.assertAlmostEqual(crps([.9],.95),.05)
        d=distribution(.95,[-.1,.1])
        self.assertAlmostEqual(d[0],.85)
        self.assertEqual(d[1],1.)
        p=scenarios(d)
        self.assertAlmostEqual(sum(x["probability"] for x in p),1.)
        self.assertAlmostEqual(expected_gain(p,lambda a:a)["expected_gain"],.925)
    def test_invalid_gain(self):
        with self.assertRaises(ValueError):expected_gain([{"accuracy":.9,"probability":.5}],lambda a:0.)
