import unittest
from tracker.replay_geometry import (simfile_objects, compare_geometry, osu_objects,
                                     Geometry, GeometryMismatch, validate_full_markers)
from tracker.vendor.stepmania_timing import SSCWarpTiming
from tracker.replay_events import InputHeader, InputTimeline, InputMarker, InputEvent
from tracker.replay_judge import prepare_request


class FullGeometryTests(unittest.TestCase):
    def clock(self, **kwargs):
        return SSCWarpTiming(bpms=[(0, 120)], stops=[], delays=[], offset=0,
                             warps=kwargs.get("warps", []))

    def test_simfile_heads_and_tails(self):
        anchors, mines, rolls, holds, objects, lifts = simfile_objects(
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
        anchors, holds, raw, objects = osu_objects(text)
        self.assertEqual(holds, {(0, 0): 96})
        self.assertEqual(compare_geometry(raw, objects), (0, 0))
        with self.assertRaisesRegex(ValueError, "overlap"):
            osu_objects(text + "64,192,1500,1,0,0:0:0:0:\n")

    def test_osu_hold_with_new_combo_flag(self):
        # Type 132 combines the hold bit (128) with the new-combo flag (4).
        text = """[TimingPoints]
0,500,4,2,0,100,1,0
[HitObjects]
64,192,1000,132,0,2000:0:0:0:0:
"""
        anchors, holds, raw, objects = osu_objects(text)
        self.assertEqual(holds, {(0, 0): 96})
        self.assertEqual(raw, [(0, 1000, 2000)])
        self.assertEqual(compare_geometry(raw, objects), (0, 0))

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

    def test_lifts_are_not_scored(self):
        from tracker.replay_clock import clock_residuals
        anchors, mines, rolls, holds, objects, lifts = simfile_objects(
            [(0, "2100"), (2, "3L00"), (3, "000L")], self.clock())
        self.assertEqual(lifts, {(1, 96), (3, 144)})
        self.assertEqual(len(objects), 2)
        geom = Geometry(anchors, [(0, 0, 1000), (1, 0, None)],
                        mines, rolls, holds, 0, 0, lifts | {(0, 96)})
        h = InputHeader("X", "S", 1, 0, 0, "nomods", 0, 3)
        events = (InputEvent(0, True, 0, 0, 0, 2, 0),
                  InputEvent(0, False, 1, 96, 0, 5, 0),
                  InputEvent(1, True, 1, 96, 0, 5, 0),
                  InputEvent(1, False, 1.1, 96, .1, 5, 0))
        tl = InputTimeline(h, events, (InputMarker("miss", 144, 3, 5, 0),))
        self.assertEqual(validate_full_markers(tl, geom)["ignored_lift_markers"], 1)
        clock = clock_residuals(tl, anchors, lift_rows=geom.lifts)
        self.assertEqual(clock["ignored_lift_press_references"], 1)
        request = prepare_request(tl, geom.notes, 8, clock, chart_category="ln")
        self.assertEqual(len(request["events"]), 4)
        self.assertEqual(request["notes"][0][2], 1000)
        with self.assertRaisesRegex(ValueError, "unmatched lift"):
            validate_full_markers(InputTimeline(h, events, (
                InputMarker("miss", 145, 3, 5, 0),)), geom)

    def test_implicit_hold_drop_is_verified_not_synthesized(self):
        from types import SimpleNamespace
        from tracker.replay_events import decode_input_timeline
        geom = Geometry({(0, 48): 1.0}, [(0, 1000, 2000)], set(), {},
                        {(0, 48): 96}, 0, 0)
        tl = decode_input_timeline("Xchart Sscore 1 0 0 nomods 0 3\n"
            "0 1 1 48 0 2 0\n0 0 1.5 48 .5 2 0\nH 72 0\n",
            SimpleNamespace(chart_key="Xchart", score_key="Sscore", rate=1))
        self.assertEqual(validate_full_markers(tl, geom)["native_hold_drop_markers"], 1)
        self.assertEqual([e.song_seconds for e in tl.events], [1, 1.5])
        for marker in (InputMarker("hold_drop", 72, 0, note_subtype=99),
                       InputMarker("hold_drop", 97, 0, note_subtype=0)):
            with self.assertRaises(ValueError):
                validate_full_markers(InputTimeline(tl.header, tl.events, (marker,)), geom)

    def test_geometry_failure_retains_both_endpoint_statistics(self):
        with self.assertRaises(GeometryMismatch) as ctx:
            compare_geometry([(0, 1000, 2000), (1, 1200, None)],
                             [(0, 1003, 1996, "hold"), (1, 1198, None, None)])
        stats = ctx.exception.diagnostics
        self.assertEqual(stats["heads"]["over_1ms"], 2)
        self.assertEqual(stats["heads"]["max_abs_ms"], 3)
        self.assertEqual(stats["tails"]["max_abs_ms"], 4)
        self.assertEqual(stats["tails"]["median_signed_ms"], -4)
        self.assertEqual(stats["heads"]["worst_endpoint"]["column"], 0)

    def test_osu_quantization_diagnostic_does_not_relax_gate(self):
        text = ("[TimingPoints]\n0,500,4,2,0,100,1,0\n[HitObjects]\n"
                "64,192,1000,1,0,0:0:0:0:\n"
                "192,192,1107,1,0,0:0:0:0:\n")
        q = {}
        _, _, raw, objects = osu_objects(text, quantization=q)
        self.assertEqual(q["heads"]["count"], 2)
        self.assertEqual(q["heads"]["over_1ms"], 1)
        self.assertEqual(q["heads"]["over_half_local_row"], 0)
        with self.assertRaises(GeometryMismatch):
            compare_geometry(raw, objects)

    def test_local_osu_quantization_is_opt_in_and_preserves_original_times(self):
        text = ("[TimingPoints]\n0,750,4,2,0,100,1,0\n"
                "2000,260.869565217391,4,2,0,100,1,0\n[HitObjects]\n"
                "64,192,1000,1,0,0:0:0:0:\n"
                "192,192,1102,128,0,1298:0:0:0:0:\n"
                "320,192,3520,1,0,0:0:0:0:\n")
        q = {}
        _, _, raw, objects = osu_objects(text, quantization=q)
        self.assertEqual(raw, [(0, 1000, None), (1, 1102, 1298),
                               (2, 3520, None)])
        self.assertGreater(q["heads"]["over_1ms"], 0)
        self.assertGreater(q["tails"]["over_1ms"], 0)
        with self.assertRaises(GeometryMismatch):
            compare_geometry(raw, objects)
        deltas = compare_geometry(raw, objects, osu_quantization=q)
        self.assertGreater(deltas[0], 1)
        self.assertGreater(deltas[1], 1)
        from copy import deepcopy
        outside = deepcopy(q)
        outside["tails"]["over_half_local_row"] = 1
        with self.assertRaises(GeometryMismatch):
            compare_geometry(raw, objects, osu_quantization=outside)
        with self.assertRaises(GeometryMismatch):
            compare_geometry(raw, objects, osu_quantization={"heads": q["heads"]})

    def test_hold_drop_diagnostics_do_not_accept_unowned_marker(self):
        geom = Geometry({(0, 48): 1.0}, [(0, 1000, 2000)], set(), {},
                        {(0, 48): 96}, 0, 0)
        h = InputHeader("X", "S", 1, 0, 0, "nomods", 0, 3)
        timeline = InputTimeline(h, (), (InputMarker("hold_drop", 99, 0,
                                                     note_subtype=0),))
        diagnostic = {}
        with self.assertRaisesRegex(ValueError, "ownership"):
            validate_full_markers(timeline, geom, diagnostics=diagnostic)
        info = diagnostic["hold_drop_diagnostic"]
        self.assertEqual(info["owner_count"], 0)
        self.assertEqual(info["nearest_spans"][0]["marker_minus_tail_rows"], 3)
