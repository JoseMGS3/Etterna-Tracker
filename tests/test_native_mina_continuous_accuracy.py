import unittest
from scripts.native_mina_continuous_accuracy import estimate
class ContinuousTests(unittest.TestCase):
    def test_no_extrapolation_or_duplicate_support(self):
        p={"dominant":"Stream","rate":1.,"msds":{"Stream":25.}}
        pool=[(24+i*.4,.95,str(i)) for i in range(6)]
        self.assertAlmostEqual(estimate({("Stream","base"):pool},p),.95)
        self.assertIsNone(estimate({("Stream","base"):[(24.,.95,"same")]*10},p))
        p["msds"]["Stream"]=26.2
        self.assertIsNone(estimate({("Stream","base"):pool},p))
