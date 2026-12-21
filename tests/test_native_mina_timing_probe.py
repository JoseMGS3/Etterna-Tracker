import unittest
from scripts.native_mina_timing_probe import stratified

class TimingProbeTests(unittest.TestCase):
    def test_deterministic_stratified_sample(self):
        groups={("sm","small"):["c","a","b"],("osu","large"):["y","x"]}
        self.assertEqual(stratified(groups,3),["x","a","y"])
        self.assertEqual(stratified(groups,9),["x","a","y","b","c"])
        self.assertEqual(stratified(groups,0),[])
