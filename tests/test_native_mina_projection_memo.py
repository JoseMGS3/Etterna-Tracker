import unittest
from unittest.mock import patch
from types import SimpleNamespace
from scripts import native_mina_desktop_gain as gain
from scripts.native_mina_audit import SKILLS

class ProjectionMemoTests(unittest.TestCase):
    def test_exact_identity_and_invalidation(self):
        prepared=SimpleNamespace(variants=[{}]);chart={"chart_key":"X","analysis_rate":1.}
        values=dict.fromkeys(SKILLS,1.)
        with patch.object(gain,"_PROJECTION_SESSION",None),patch.object(gain,"counterfactual",return_value={"delta":{"Overall":1.}}) as calc:
            first,hit=gain.cached_counterfactual(prepared,chart,.93,values)
            self.assertFalse(hit)
            first["delta"]["Overall"]=99.
            second,hit=gain.cached_counterfactual(prepared,chart,.93,values)
            self.assertTrue(hit);self.assertEqual(second["delta"]["Overall"],1.)
            self.assertFalse(gain.cached_counterfactual(prepared,chart,.94,values)[1])
            self.assertFalse(gain.cached_counterfactual(SimpleNamespace(variants=[{}]),chart,.93,values)[1])
            self.assertEqual(calc.call_count,3)
