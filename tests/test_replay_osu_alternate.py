import unittest
from dataclasses import replace
from tracker.replay_msvc_sort import msvc_timing_sort, MSVC_POLICY
from tracker.replay_osu_clock import osu_bpms, osu_row_anchors
from tracker.replay_geometry import Geometry, osu_objects, compare_geometry
from tracker.replay_events import InputHeader, InputTimeline, InputEvent, InputMarker
from tracker.replay_osu_alternate import verify_alternate_osu


class AlternateTimingTests(unittest.TestCase):
    def fixture(self):
        points = ["0,500"] + [f"{1000*i},{x}" for i in range(1,21) for x in (-99,500)]
        text = ("osu file format v14\n[General]\nMode:3\n[Difficulty]\nCircleSize:4\n"
                "[TimingPoints]\n" + "\n".join(points) + "\n[HitObjects]\n"
                "64,192,500,1,0\n192,192,3500,1,0\n320,192,9500,1,0\n"
                "448,192,15500,128,0,16500:0:0:0:0:\n64,192,20500,1,0\n")
        return points, text

    def test_pinned_tie_order(self):
        points, _ = self.fixture()
        pairs = [tuple(map(int, p.split(","))) for p in sorted(points)]
        ordered = msvc_timing_sort(pairs)
        final = dict(ordered)
        self.assertEqual([t for t,x in final.items() if x < 0],
                         [2000,4000,5000,6000,7000,8000,12000,13000,
                          14000,15000,16000,17000,19000])
        self.assertCountEqual(ordered,pairs)
        self.assertNotEqual(osu_bpms(points), osu_bpms(points,sort_policy=MSVC_POLICY))
        with self.assertRaisesRegex(ValueError,"no equal"):
            osu_bpms(["0,500","1000,500"],sort_policy=MSVC_POLICY)

    def test_exact_inventory_and_clock_preserve_raw_notes(self):
        _, text = self.fixture()
        quant, clocks = {}, []
        a,h,raw,objects = osu_objects(text,quantization=quant,clock_out=clocks,
                                      sort_policy=MSVC_POLICY)
        self.assertEqual(set(a),{(0,0),(1,287),(2,858),(3,1431),(0,1908)})
        self.assertNotEqual(a,osu_row_anchors(text))
        self.assertEqual(a,osu_row_anchors(text,sort_policy=MSVC_POLICY))
        delta,tail = compare_geometry(raw,objects,osu_quantization=quant)
        g = Geometry(a,raw,set(),{},h,delta,tail,row_clock=clocks[0])
        header = InputHeader("X","S",0.9,-0.5,0,"nomods",0,3)
        events = (InputEvent(0,True,0.5,0,0,1,3),
                  InputEvent(0,False,0.55,0,0,1,3),
                  InputEvent(1,True,3.49957909890174,287,0,1,3),
                  InputEvent(1,False,3.55,287,0,1,3),
                  InputEvent(3,True,15.496211890115656,1431,0,2,0),
                  InputEvent(3,False,16.6,1431,0,2,0),
                  InputEvent(0,True,20.50505017097421,1908,0,1,3),
                  InputEvent(0,False,20.6,1908,0,1,3))
        t = InputTimeline(header,events,(InputMarker("miss",858,2,1,3),))
        clock, evidence = verify_alternate_osu(t,g)
        self.assertLess(clock["global_corrected_max_abs_ms"],0.02)
        self.assertEqual(evidence["source_heads"],5)
        self.assertEqual(evidence["note_translation_ms"],0)
        self.assertIn((3,15500,16500),g.notes)
        for bad in (replace(t,markers=()), replace(t,header=replace(header,song_offset=-0.4)),
                    replace(t,markers=(InputMarker("miss",859,2,1,3),)),
                    replace(t,events=(replace(events[0],song_seconds=0.51),)+events[1:])):
            with self.assertRaises(ValueError):
                verify_alternate_osu(bad,g)

    def test_only_corroborated_early_tap_miss_overlap(self):
        g=Geometry({(0,0):.5,(1,48):1.0},
                   [(0,500,None),(1,1000,None)],set(),{}, {},0,0)
        header=InputHeader("X","S",.85,-.5,0,"nomods",0,3)
        hit=InputEvent(0,True,.5,0,0,1,3)
        lift=InputEvent(0,False,.55,-1,0,9,3)
        def early(offset,subtype=3):
            return InputEvent(1,True,1.0+offset*header.rate,48,offset,1,subtype)
        x=InputMarker("miss",48,1,1,3)
        t=InputTimeline(header,(hit,lift,early(-.21)),(x,))
        clock,proof=verify_alternate_osu(t,g)
        self.assertLess(clock["global_corrected_max_abs_ms"],1e-8)
        self.assertEqual(proof["press_miss_policy"],"native_early_tap_outside_window_v1")
        self.assertEqual(proof["early_nonhit_press_miss"],
                         [{"column":1,"row":48,"press_offsets_seconds":[-.21]}])
        self.assertEqual(proof["uncovered_heads"],0)
        late=replace(t,events=(hit,lift,early(.181461)))
        _,late_proof=verify_alternate_osu(late,g)
        self.assertEqual(late_proof["press_miss_policy"],"native_tap_outside_window_v2")
        self.assertEqual(late_proof["late_nonhit_press_miss"],
                         [{"column":1,"row":48,"press_offsets_seconds":[.181461]}])
        self.assertFalse(late_proof["early_nonhit_press_miss"])
        for bad in (
            replace(t,events=(hit,lift,early(-.18))),
            replace(t,events=(hit,lift,early(-.181))),
            replace(t,events=(hit,lift,early(.181))),
            replace(t,events=(hit,lift,early(.180801))),
            replace(t,events=(hit,lift,early(.21),early(.02))),
            replace(t,events=(hit,lift,early(-.21,0))),
            replace(t,events=(hit,lift,early(-.21),early(-.02))),
            replace(t,markers=(x,x)),
            replace(t,markers=()),
            replace(t,events=(hit,lift,replace(early(-.21),song_seconds=.7))),
        ):
            # Removing X leaves a complete press-reference inventory, which
            # is the unchanged legacy behavior, not this overlap recovery.
            if not bad.markers:
                _,ev=verify_alternate_osu(bad,g)
                self.assertNotIn("press_miss_policy",ev)
            else:
                with self.assertRaises(ValueError):
                    verify_alternate_osu(bad,g)
        held=replace(g,holds={(1,48):96},notes=[(0,500,None),(1,1000,1500)])
        with self.assertRaises(ValueError):
            verify_alternate_osu(replace(t,events=(hit,lift,replace(
                early(-.21),note_type=2,note_subtype=0)),
                markers=(InputMarker("miss",48,1,2,0),)),held)
