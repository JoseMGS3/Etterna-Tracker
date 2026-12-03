import unittest
from tracker.replay_events import InputTimeline, InputHeader, InputEvent, InputMarker, canonicalize_cross_lane_order
from tracker.replay_geometry import Geometry, validate_full_markers
from tracker.replay_recovery import resolve_candidates

H = InputHeader("X", "S", 1, 0, 0, "nomods", 0, 3)

def event(c, press, time, row=48):
    return InputEvent(c, press, time, row, 0, 1, 0)

class RecoveryTests(unittest.TestCase):
    def test_cross_lane_merge_preserves_all_events(self):
        events = (event(0, True, 1.01), event(1, True, 1),
                  event(0, False, 1.03), event(1, False, 1.02))
        t = InputTimeline(H, events, ())
        fixed = canonicalize_cross_lane_order(t)
        self.assertEqual(fixed.events, (events[1], events[0], events[3], events[2]))
        with self.assertRaisesRegex(ValueError, "same-lane"):
            canonicalize_cross_lane_order(InputTimeline(H, (events[2], events[0]), ()))

    def test_hold_marker_advisory_not_owner(self):
        g = Geometry({(0, 48): 1, (1, 144): 3},
                     [(0, 1000, 2000), (1, 3000, None)], set(), {},
                     {(0, 48): 96}, 0, 0)
        t = InputTimeline(H, (), (InputMarker("hold_drop", 99, 0, note_subtype=0),))
        with self.assertRaisesRegex(ValueError, "ownership"):
            validate_full_markers(t, g)
        d = {}
        self.assertEqual(validate_full_markers(t, g, diagnostics=d, advisory_holds=True)
                         ["unowned_hold_drop_markers"], 1)
        self.assertEqual(d["hold_drop_diagnostic"]["owner_count"], 0)
        for marker in (InputMarker("hold_drop", 99, 1, note_subtype=0),
                       InputMarker("hold_drop", 999, 0, note_subtype=0)):
            with self.assertRaisesRegex(ValueError, "ownership"):
                validate_full_markers(InputTimeline(H, (), (marker,)), g, advisory_holds=True)

    def test_source_selection_requires_distinct_clock_evidence(self):
        a = Geometry({(0, 48): 1}, [(0, 1000, None)], set(), {}, {}, 0, 0)
        b = Geometry({(0, 48): 2}, [(0, 2000, None)], set(), {}, {}, 0, 0)
        ca = {"file_sha256": "a", "chart_index": 0, "original_od": 8}
        cb = {"file_sha256": "b", "chart_index": 0, "original_od": 8}
        t = InputTimeline(H, (event(0, True, 1),), ())
        d = {}
        self.assertEqual(resolve_candidates([(ca, a, "a"), (cb, b, "b")], t, d),
                         (ca, a))
        self.assertEqual(d["source_resolution"], "unique_clock_candidate")
        with self.assertRaisesRegex(ValueError, "multiple"):
            resolve_candidates([(ca, a, "a"), (cb, a, "b")], t, {})
