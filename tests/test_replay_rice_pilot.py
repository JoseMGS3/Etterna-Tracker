import unittest
from tracker.replay_rice_pilot import compare_heads, geometry_modifiers, reject_native


class RicePilotTests(unittest.TestCase):
    def test_geometry(self):
        self.assertAlmostEqual(compare_heads([(0, 1000, None), (1, 1010, None)],
                                             {(0, 48): 1.0005, (1, 49): 1.010}), .5)
        for notes, anchors in [
            ([(0, 1000, None)], {(1, 48): 1}),
            ([(0, 1000, None)], {(0, 48): 1.002}),
            ([(0, 1000, 1100)], {(0, 48): 1}),
            ([(0, 1000, None)], {}),
        ]:
            with self.subTest(notes=notes, anchors=anchors), self.assertRaises(ValueError):
                compare_heads(notes, anchors)

    def test_modifier_and_validity(self):
        self.assertEqual(geometry_modifiers("C1025, Mirror", "Hidden, Shuffle"), ["mirror", "shuffle"])
        self.assertIsNone(reject_native({"valid": True, "grade": "Tier01", "rate": 1}))
        self.assertIsNotNone(reject_native({"valid": False, "grade": "Tier01", "rate": 1}))
        self.assertIsNotNone(reject_native({"valid": True, "grade": "Failed", "rate": 1}))
        self.assertIsNotNone(reject_native({"valid": True, "grade": "Tier01", "rate": 2.5}))
