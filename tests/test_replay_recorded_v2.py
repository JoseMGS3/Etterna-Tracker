import hashlib
from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from tracker.replay_events import InputHeader, InputEvent, InputMarker, InputTimeline
from tracker.replay_geometry import Geometry
from tracker.replay_historical_timing import _chart_key
from tracker.replay_recorded_v2 import audit_recorded_v2, fixed_tap_estimate
from tracker.vendor.stepmania_timing import SSCWarpTiming


class RecordedV2Tests(unittest.TestCase):
    def fixture(self, folder, partial):
        clock=SSCWarpTiming(bpms=[(0,120)],stops=[],delays=[],warps=[],offset=-1)
        anchors={(0,0):1.,(1,48):1.5}
        if partial:
            anchors[2,96]=2.
        geo=Geometry(anchors=anchors,
                     notes=[(c,t*1000,None) for (c,r),t in anchors.items()],
                     mines=set(),rolls={},holds={},head_delta_ms=0,
                     tail_delta_ms=0,row_clock=clock)
        h=InputHeader(_chart_key(geo,{0:120}),"S",1,-1,0,"nomods",0,3)
        events=(InputEvent(0,True,1.01,0,.01,1,3),
                InputEvent(0,False,1.03 if partial else 1.6,
                           0,.03 if partial else .6,1,3),
                InputEvent(1,True,1.51,48,.01,1,3))
        if not partial:
            events+=(InputEvent(1,False,1.7,48,.2,1,3),)
        path=Path(folder)/"fixture.osu"
        path.write_text("source fixture",encoding="utf-8")
        chart={"format":"osu","path":str(path),"file_sha256":hashlib.sha256(path.read_bytes()).hexdigest()}
        return InputTimeline(h,events,()),geo,chart,"0 0.010000 0\n48 0.010000 1\n"

    def test_full_backward_input_retains_recorded_judgments(self):
        with TemporaryDirectory() as temp:
            t,g,c,v=self.fixture(temp,False)
            proof,offsets,misses=audit_recorded_v2(t,g,c,v)
            self.assertEqual(proof["policy"],"recorded_full_judgment_inventory_v1")
            self.assertEqual(proof["recorded_hits"],2)
            self.assertEqual(proof["input_diagnostic"]["backwards_events"],1)
            self.assertFalse(proof["physical_input_simulated"])
            self.assertFalse(proof["credit_eligible"])
            self.assertEqual(fixed_tap_estimate(offsets,misses,8,1)["counts"],[0,2,0,0,0,0,0])
            with self.assertRaises(ValueError):
                audit_recorded_v2(t,g,c,v.replace("48 0.010000","48 0.020000"))
            with self.assertRaises(ValueError):
                audit_recorded_v2(t,g,c,"0 0.010000 0\n")

    def test_partial_prefix_never_counts_future_notes_as_misses(self):
        with TemporaryDirectory() as temp:
            t,g,c,v=self.fixture(temp,True)
            proof,offsets,misses=audit_recorded_v2(t,g,c,v)
            self.assertEqual(proof["policy"],"recorded_partial_prefix_v1")
            self.assertEqual(proof["recorded_heads"],2)
            self.assertEqual(proof["unrecorded_heads"],1)
            self.assertEqual(proof["input_diagnostic"]["held_at_end"],[1])
            self.assertFalse(proof["unrecorded_heads_counted_as_misses"])
            self.assertEqual(fixed_tap_estimate(offsets,misses,8,1)["tap_judgments"],2)
            # A missing middle head or a cutoff after the missing note is
            # not a provable partial prefix.
            with self.assertRaises(ValueError):
                audit_recorded_v2(t,g,c,"0 0.010000 0\n96 0.010000 2\n")
            late=replace(t,events=(*t.events,InputEvent(0,True,2.1,-1,0,9,3)))
            with self.assertRaises(ValueError):
                audit_recorded_v2(late,g,c,v)

    def test_tap_estimate_signed_windows_and_miss(self):
        # OD8: 16.5/40.5/73.5/103.5/127.5/164.5.
        e=fixed_tap_estimate([0,17,41,74,-120,103,200],1,8,1)
        self.assertEqual(e["counts"],[0,1,1,1,1,1,3])
        self.assertFalse(e["physical_input_simulated"])
        self.assertTrue(e["holds_excluded"])


if __name__=="__main__":
    unittest.main()
