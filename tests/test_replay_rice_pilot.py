import unittest
from tracker.replay_rice_pilot import (compare_heads, geometry_modifiers,
                                       reject_native, validate_markers, simfile_roll_rows,
                                       flatten_roll_heads)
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

    def test_rolls_as_single_taps(self):
        mines, rolls = simfile_roll_rows([(0, "4100"), (1, "0M00"), (2, "3000")])
        self.assertEqual(rolls, {(0, 0): 96})
        self.assertEqual(mines, {(1, 48)})
        anchors = {(0, 0): 1, (1, 0): 1}
        flattened, maximum = flatten_roll_heads(
            [(0, 1000, 2000), (1, 1000, None)], anchors, rolls)
        self.assertEqual(flattened, [(0, 1000, None), (1, 1000, None)])
        self.assertEqual(maximum, 0)
        with self.assertRaisesRegex(ValueError, "type differs"):
            flatten_roll_heads([(0, 1000, None), (1, 1000, 2000)], anchors, rolls)
        for rows in ([(0, "2000"), (2, "3000")], [(0, "4000")],
                     [(0, "3000")]):
            with self.assertRaises(ValueError):
                simfile_roll_rows(rows)
        h = InputHeader("X", "S", 1, 0, 0, "nomods", 0, 3)
        events = (InputEvent(0, True, 1, 0, 0, 2, 1),
                  InputEvent(0, False, 1.05, 0, .05, 2, 1),
                  InputEvent(0, True, 1.1, 0, .1, 2, 1),
                  InputEvent(0, False, 1.15, 0, .15, 2, 1))
        timeline = InputTimeline(h, events, (InputMarker("hold_drop", 48, 0, note_subtype=1),))
        self.assertEqual(validate_markers(timeline, anchors, mines, rolls), 0)
        from tracker.replay_judge import prepare_request
        request = prepare_request(timeline, flattened, 8, clock_residuals(timeline, anchors),
                                  chart_category="rice")
        self.assertEqual(len(request["events"]), 4)
        self.assertTrue(all(n[2] is None for n in request["notes"]))
        for marker in (InputMarker("hold_drop", 48, 0, note_subtype=0),
                       InputMarker("hold_drop", 97, 0, note_subtype=1)):
            with self.assertRaisesRegex(ValueError, "non-roll"):
                validate_markers(InputTimeline(h, events, (marker,)), anchors, mines, rolls)

    def test_nomines_policy(self):
        self.assertEqual(invalid_score_modifiers("NoMines", "nomines"), [])
        self.assertEqual(invalid_score_modifiers("NoMines, Left", "NoHolds"),
                         ["Left", "NoHolds"])
        self.assertEqual(geometry_modifiers("NoMines"), ["nomines"])
        self.assertEqual(geometry_modifiers("NoMines, Mirror"), ["mirror","nomines"])

    def test_modifier_and_validity(self):
        self.assertEqual(geometry_modifiers("C1025, Mirror", "Hidden, Shuffle"), ["mirror", "shuffle"])
        self.assertIsNone(reject_native({"valid": True, "grade": "Tier01", "rate": 1}))
        self.assertIsNotNone(reject_native({"valid": False, "grade": "Tier01", "rate": 1}))
        self.assertIsNotNone(reject_native({"valid": True, "grade": "Failed", "rate": 1}))
        self.assertIsNotNone(reject_native({"valid": True, "grade": "Tier01", "rate": 2.5}))
