import unittest
from tracker.replay_rice_pilot import (compare_heads, geometry_modifiers,
                                       reject_native, validate_markers)
from tracker.replay_events import InputEvent, InputMarker, InputHeader, InputTimeline
from tracker.replay_clock import clock_residuals, invalid_score_modifiers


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

    def test_mines_ignored_only_as_verified_references(self):
        h = InputHeader("X", "S", 1, 0, 0, "nomods", 0, 3)
        events = (InputEvent(0, True, 1, 48, 0, 1, 0),
                  InputEvent(0, False, 1.01, 48, .01, 1, 0),
                  InputEvent(1, True, 2, 96, 0, 4, 0),
                  InputEvent(1, False, 2.01, 96, .01, 4, 0))
        timeline = InputTimeline(h, events, (InputMarker("mine", 96, 1),))
        anchors, mines = {(0, 48): 1}, {(1, 96)}
        self.assertEqual(validate_markers(timeline, anchors, mines), 1)
        clock = clock_residuals(timeline, anchors, mine_rows=mines)
        self.assertEqual(clock["ignored_mine_press_references"], 1)
        self.assertEqual(clock["unmatched_press_references"], 0)
        self.assertEqual(clock_residuals(timeline, anchors)["unmatched_press_references"], 1)
        from tracker.replay_judge import prepare_request
        request = prepare_request(timeline, [(0, 1000, None)], 8, clock,
                                  chart_category="rice")
        self.assertEqual(len(request["events"]), 4)
        self.assertEqual(request["events"][2]["column"], 1)
        with self.assertRaisesRegex(ValueError, "unmatched mine"):
            validate_markers(timeline, anchors, set())
        t = InputTimeline(h, events[:2] + (InputEvent(1, True, 2, 96, 0, 1, 0),),
                          ())
        self.assertEqual(clock_residuals(t, anchors, mine_rows=mines)["unmatched_press_references"], 1)

    def test_nomines_policy(self):
        self.assertEqual(invalid_score_modifiers("NoMines", "nomines"), [])
        self.assertEqual(invalid_score_modifiers("NoMines, Left", "NoHolds"),
                         ["Left", "NoHolds"])
        self.assertEqual(geometry_modifiers("NoMines"), [])
        self.assertEqual(geometry_modifiers("NoMines, Mirror"), ["mirror"])

    def test_modifier_and_validity(self):
        self.assertEqual(geometry_modifiers("C1025, Mirror", "Hidden, Shuffle"), ["mirror", "shuffle"])
        self.assertIsNone(reject_native({"valid": True, "grade": "Tier01", "rate": 1}))
        self.assertIsNotNone(reject_native({"valid": False, "grade": "Tier01", "rate": 1}))
        self.assertIsNotNone(reject_native({"valid": True, "grade": "Failed", "rate": 1}))
        self.assertIsNotNone(reject_native({"valid": True, "grade": "Tier01", "rate": 2.5}))
