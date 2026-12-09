import unittest
from scripts.native_mina_expected_gain import aggregate

class ExpectedGainTests(unittest.TestCase):
    def test_keeps_negative_outcomes_and_zero_pb(self):
        r=aggregate([{"accuracy":.9,"probability":.25},{"accuracy":.93,"probability":.25},{"accuracy":.97,"probability":.5}],
                    [{"gain":-.1},{"gain":0.},{"gain":.2}])
        self.assertAlmostEqual(r["expected_gain"],.075)
        self.assertEqual(r["positive_gain_mass"],.5)
        self.assertEqual(r["negative_gain_mass"],.25)
        with self.assertRaises(ValueError):aggregate([{"accuracy":.93,"probability":.5}],[{"gain":.1}])
