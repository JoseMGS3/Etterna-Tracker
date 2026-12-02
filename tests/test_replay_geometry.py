import unittest
from tracker.replay_geometry import (simfile_objects, compare_geometry, osu_objects,
                                     Geometry, validate_full_markers)
from tracker.vendor.stepmania_timing import SSCWarpTiming
from tracker.replay_events import InputHeader, InputTimeline, InputMarker, InputEvent
from tracker.replay_judge import prepare_request


class FullGeometryTests(unittest.TestCase):
    def clock(self, **kwargs):
        return SSCWarpTiming(bpms=[(0, 120)], stops=[], delays=[], offset=0,
                             warps=kwargs.get("warps", []))

    def test_simfile_heads_and_tails(self):
        anchors, mines, rolls, holds, objects = simfile_objects(
            [(0, "2410"), (1, "000M"), (2, "3300")], self.clock())
        self.assertEqual(holds, {(0, 0): 96})
        self.assertEqual(rolls, {(1, 0): 96})
        self.assertEqual(mines, {(3, 48)})
        self.assertEqual(compare_geometry([(0, 0, 1000), (1, 0, 1000),
                                          (2, 0, None)], objects), (0, 0))
        with self.assertRaisesRegex(ValueError, "tail geometry"):
            compare_geometry([(0, 0, 1002), (1, 0, 1000), (2, 0, None)], objects)
        with self.assertRaisesRegex(ValueError, "warp"):
            simfile_objects([(0, "2000"), (4, "3000")],
                            self.clock(warps=[(1, 1)]))
        with self.assertRaisesRegex(ValueError, "overlapping"):
            simfile_objects([(0, "2000"), (1, "1000"), (2, "3000")], self.clock())

    def test_osu_hold_endpoints(self):
        text = """[TimingPoints]
0,500,4,2,0,100,1,0
[HitObjects]
64,192,1000,128,0,2000:0:0:0:0:
192,192,1500,5,0,0:0:0:0:
"""
        with self.assertRaisesRegex(ValueError, "LiftsOnOsuHolds"):
            osu_objects(text)
        anchors, holds, raw, objects = osu_objects(text, lifts_disabled=True)
        self.assertEqual(holds, {(0, 0): 96})
        self.assertEqual(compare_geometry(raw, objects), (0, 0))
        with self.assertRaisesRegex(ValueError, "overlap"):
            osu_objects(text + "64,192,1500,1,0,0:0:0:0:\n", lifts_disabled=True)

    def test_markers_and_raw_inputs(self):
        geom = Geometry({(0, 48): 1, (1, 48): 1}, [(0, 1000, 2000),
                        (1, 1000, None)], set(), {(1, 48): 144},
                        {(0, 48): 144}, 0, 0)
        h = InputHeader("X", "S", 1, 0, 0, "nomods", 0, 3)
        ev = (InputEvent(0, True, 1, 48, 0, 2, 0),
              InputEvent(0, False, 1.5, 48, .5, 2, 0),
              InputEvent(1, True, 1.6, 48, .6, 2, 1),
              InputEvent(1, False, 1.7, 48, .7, 2, 1))
        timeline = InputTimeline(h, ev, (InputMarker("hold_drop", 96, 0, note_subtype=0),
                                         InputMarker("hold_drop", 96, 1, note_subtype=1)))
        marks = validate_full_markers(timeline, geom)
        self.assertEqual(marks["native_hold_drop_markers"], 1)
        self.assertEqual(marks["ignored_roll_drop_markers"], 1)
        clock = dict(anchors=2, global_corrected_max_abs_ms=0,
                     unmatched_press_references=0)
        request = prepare_request(timeline, geom.notes, 8, clock, chart_category="hybrid")
        self.assertEqual(len(request["events"]), 4)
        self.assertEqual(request["events"][1]["song_seconds"], 1.5)
        self.assertEqual(request["notes"][0][2], 2000)
        self.assertIsNone(request["notes"][1][2])
        with self.assertRaisesRegex(ValueError, "ownership"):
            validate_full_markers(InputTimeline(h, ev, (
                InputMarker("hold_drop", 96, 0, note_subtype=1),)), geom)
