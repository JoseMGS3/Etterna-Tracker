import unittest
from scripts import native_mina_live_geometry as live
from scripts import native_mina_desktop_gain as gain

class LiveGeometryTests(unittest.TestCase):
    def test_difficulty_reference_independent_of_computed_grid(self):
        from scripts.native_mina_audit import SKILLS
        from scripts.native_mina_matrix import GRID
        v={"grid":[dict.fromkeys(SKILLS,20.) for _ in GRID],"reference_grid":[dict.fromkeys(SKILLS,25.) for _ in GRID]}
        self.assertEqual(gain.grid_at(v,1.)["Overall"],25.)
        self.assertEqual(gain.grid_at({"grid":v["grid"]},1.)["Overall"],20.)
    def test_requires_live_reference_and_current_timing_binding(self):
        v={"source_evidence":live.EVIDENCE,"engine_sha256":"engine","timing":"native_cache","timing_binding":"current",
           "reference_geometry_exact":True,"live_ssr_scenarios_exact":2,"comparison":"differs_from_cache",
           "reference_grid":[{} for _ in live.lib.GRID],"grid":[{} for _ in live.lib.GRID]}
        self.assertTrue(live.valid_record(v,"engine","current"))
        self.assertFalse(live.valid_record(v,"engine","changed"))
        self.assertFalse(live.valid_record(dict(v,reference_geometry_exact=False),"engine","current"))
        self.assertFalse(live.valid_record(dict(v,live_ssr_scenarios_exact=1),"engine","current"))
