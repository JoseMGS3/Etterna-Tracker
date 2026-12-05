import unittest
from dataclasses import replace
from tracker.replay_cached_timing import NativeForwardRowClock
from tracker.replay_events import InputTimeline, InputHeader, InputEvent, InputMarker
from tracker.replay_geometry import Geometry, validate_full_markers
from tracker.vendor.stepmania_timing import SSCWarpTiming


def fixture(spans, *, rate=1, bpm=200):
    clock = SSCWarpTiming(bpms=[(0, bpm)], stops=[], delays=[], warps=[], offset=0)
    anchors = {(c, h): clock.seconds(h / 48) for c, h in spans}
    notes = [(c, clock.seconds(h / 48)*1000, clock.seconds(t / 48)*1000)
             for (c, h), t in spans.items()]
    return (InputHeader("X", "S", rate, 0, 0, "nomods", 0, 3),
            Geometry(anchors, notes, set(), {}, spans, 0, 0, row_clock=clock))


def miss(c, h):
    return InputMarker("miss", h, c, 2, 0)


def hold(c, r):
    return InputMarker("hold_drop", r, c, note_subtype=0)


class HoldAssociationTests(unittest.TestCase):
    def test_system_error_reduced_real_row_fixture(self):
        # Derived row-only regression, not the uploaded chart or replay.
        cases = [(2,8544,8556,8574), (1,12509,12518,12539),
                 (0,17856,17868,17886), (0,18672,18720,18720),
                 (3,19464,19476,19494), (2,26856,26868,26886),
                 (1,29520,29544,29550), (0,31632,31656,31662),
                 (2,33156,33165,33186), (2,40728,40740,40758),
                 (1,41184,41196,41214), (3,41196,41208,41226)]
        spans = {(c,h): t for c,h,t,r in cases}
        for c,h,t,r in (cases[i] for i in (0,4,5,9)):
            spans[c,h+24] = h+36
        header, geo = fixture(spans)
        markers = tuple(hold(c,r) for c,h,t,r in cases) + tuple(
            miss(c,h) for c,h,t,r in cases)
        timeline = InputTimeline(header, (), markers)
        d = {}
        counts = validate_full_markers(timeline, geo, diagnostics=d)
        self.assertEqual(counts["missed_head_expiry_markers"], 12)
        self.assertEqual(counts["hold_markers_outside_associated_span"], 11)
        self.assertEqual(counts["hold_markers_overriding_other_span"], 4)
        self.assertEqual([a["head_row"] for a in d["hold_marker_associations"]],
                         [h for c,h,t,r in cases])
        self.assertEqual(timeline.markers, markers)

    def test_reject_unexplained_wrong_lane_duplicate_and_ambiguous(self):
        header, geo = fixture({(0,100):102, (0,104):110, (1,100):112})
        for markers in (
            (hold(0,130),),
            (hold(1,130), miss(0,100)),
            (hold(0,130), hold(0,131), miss(0,100)),
            (hold(0,133), miss(0,100), miss(0,104)),  # 206.25ms and 181.25ms
            (hold(0,160), miss(0,100)),
            (hold(0,130), miss(0,100), miss(0,100)),
        ):
            with self.subTest(markers=markers):
                with self.assertRaisesRegex(ValueError, "ownership"):
                    validate_full_markers(InputTimeline(header, (), markers), geo)
        press = InputEvent(0, True, 0.625, 100, 0, 2, 0)
        with self.assertRaisesRegex(ValueError, "ownership"):
            validate_full_markers(InputTimeline(header, (press,),
                (hold(0,130), miss(0,100))), geo)

    def test_rate_bpm_and_ordinary_span(self):
        for rate,bpm,row in ((1,200,130), (1.5,200,145), (1,100,115)):
            header, geo = fixture({(0,100):108}, rate=rate, bpm=bpm)
            counts = validate_full_markers(InputTimeline(header, (),
                (hold(0,row), miss(0,100))), geo)
            self.assertEqual(counts["missed_head_expiry_markers"], 1)
            self.assertEqual(validate_full_markers(InputTimeline(header, (),
                (hold(0,105),)), geo)["native_hold_drop_markers"], 1)


    def test_native_forward_float_clock_hold_expiry_and_direct_drop(self):
        # Exercise the same marker ownership branch that previously raised
        # AttributeError in the parallel profile worker on a real replay.
        header, geo = fixture({(0,100):108})
        native = NativeForwardRowClock({0:200})
        geo = replace(geo, row_clock=native,
                      anchors={(0,100):native.seconds(100/48)},
                      notes=[(0,native.seconds(100/48)*1000,native.seconds(108/48)*1000)])
        counts = validate_full_markers(InputTimeline(header, (),
            (hold(0,130), miss(0,100))), geo)
        self.assertEqual(counts["missed_head_expiry_markers"], 1)
        self.assertEqual(validate_full_markers(InputTimeline(header, (),
            (hold(0,105),)), geo)["native_hold_drop_markers"], 1)
        with self.assertRaisesRegex(ValueError, "ownership"):
            validate_full_markers(InputTimeline(header, (),
                (hold(0,160), miss(0,100))), geo)
