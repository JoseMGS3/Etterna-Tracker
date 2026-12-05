import unittest
from tracker.replay_events import InputHeader, InputTimeline, InputEvent, InputMarker
from tracker.replay_geometry import Geometry
from tracker.replay_origin import recover_historical_osu_origin
from tracker.vendor.stepmania_timing import SSCWarpTiming


class HistoricalOriginTests(unittest.TestCase):
    def fixture(self):
        clock = SSCWarpTiming(bpms=[(0,100)], stops=[], delays=[], warps=[], offset=-3.632)
        anchors = {(0,0):3.632, (1,12):3.782, (2,24):3.932}
        g = Geometry(anchors, [(0,3632,None),(1,3782,3857),(2,3932,None)],
                     set(), {}, {(1,12):18}, 0, 0, {(1,18)}, row_clock=clock)
        h = InputHeader("X","S",1.15,-1.309,0,"nomods",0,3)
        events = (InputEvent(0,True,3.700760,192,-0.007166,1,3),
                  InputEvent(0,False,3.72,192,0,1,3),
                  InputEvent(1,True,3.859,204,0,2,0),
                  InputEvent(1,False,3.92,204,0,2,0))
        marks = (InputMarker("miss",216,2,1,3),)
        return g, InputTimeline(h,events,marks)

    def test_historical_header_and_unique_complete_inventory(self):
        g,t = self.fixture()
        recovered, clock, info = recover_historical_osu_origin(t,g)
        self.assertEqual(info["row_shift"],192)
        self.assertAlmostEqual(info["note_translation_ms"],77)
        self.assertEqual(recovered.holds,{(1,204):210})
        self.assertEqual(recovered.lifts,{(1,210)})
        self.assertAlmostEqual(recovered.notes[1][2]-recovered.notes[1][1],75)
        self.assertLess(clock["global_corrected_max_abs_ms"],0.02)
        self.assertEqual(g.notes[0][1],3632)
        self.assertEqual(t.events[0].song_seconds,3.700760)
        self.assertFalse(info["credit_eligible"])

    def test_reject_missing_head_wrong_type_and_wrong_header(self):
        from dataclasses import replace
        g,t = self.fixture()
        cases = (replace(t,markers=()),
                 replace(t,markers=(InputMarker("miss",216,2,2,0),)),
                 replace(t,header=replace(t.header,song_offset=-1.2)),
                 replace(t,markers=(InputMarker("miss",217,2,1,3),)))
        for candidate in cases:
            with self.subTest(candidate=candidate):
                with self.assertRaises(ValueError):
                    recover_historical_osu_origin(candidate,g)
        g.row_clock = SSCWarpTiming(bpms=[(0,100),(1,200)], stops=[], delays=[], warps=[], offset=-3.632)
        with self.assertRaisesRegex(ValueError,"constant BPM"):
            recover_historical_osu_origin(t,g)
