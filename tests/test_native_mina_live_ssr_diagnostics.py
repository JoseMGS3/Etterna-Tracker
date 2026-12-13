import unittest
from scripts.native_mina_live_ssr_diagnostics import differences
from scripts.native_mina_audit import SKILLS

class DiagnosticTests(unittest.TestCase):
    def test_exact_and_ulp(self):
        expected=dict.fromkeys(SKILLS,1.)
        actual=dict(expected,Overall=1.+2**-23)
        r=differences(actual,expected)
        self.assertEqual(r["Overall"]["float32_ulp_distance"],1)
        self.assertEqual(r["Stream"]["delta"],0.)
