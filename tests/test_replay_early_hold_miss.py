import hashlib
from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from tracker.replay_events import InputHeader, InputEvent, InputMarker, InputTimeline
from tracker.replay_geometry import Geometry, osu_objects, validate_full_markers
from tracker.replay_historical_timing import (
    _chart_key, verify_early_hold_misses, verify_v2_inventory)


class EarlyHoldMissTests(unittest.TestCase):
    def test_full_v2_early_miss_proof_preserves_input(self):
        text = ("osu file format v14\n[General]\nMode:3\n[Difficulty]\nCircleSize:4\n"
                "[TimingPoints]\n0,500,4,2,0,100,1,0\n"
                "[HitObjects]\n64,192,1000,128,0,1125:0:0:0:0:\n"
                "64,192,1250,128,0,1375:0:0:0:0:\n")
        clocks = []
        anchors, holds, notes, _ = osu_objects(text,clock_out=clocks)
        geometry = Geometry(anchors=anchors,notes=notes,mines=set(),rolls={},
                            holds=holds,head_delta_ms=0,tail_delta_ms=0,row_clock=clocks[0])
        header = InputHeader(_chart_key(geometry,{0:120}),"S",1,-1,0,"nomods",0,3)
        events = (InputEvent(0,True,.725,0,-.275,2,0),
                  InputEvent(0,False,.750,0,-.250,2,0),
                  InputEvent(0,True,1.255,24,.005,2,0),
                  InputEvent(0,False,1.400,24,.150,2,0))
        markers = (InputMarker("miss",0,0,2,0),InputMarker("hold_drop",18,0,note_subtype=0))
        timeline = InputTimeline(header,events,markers)
        v2 = "0 1.000000 0 2\n24 0.005000 0 2\nH 18 0\n"
        with TemporaryDirectory() as temp:
            path = Path(temp)/"fixture.osu"
            path.write_text(text,encoding="utf-8")
            chart = {"format":"osu","path":str(path),
                     "file_sha256":hashlib.sha256(path.read_bytes()).hexdigest()}
            with self.assertRaisesRegex(ValueError,"ownership unresolved"):
                validate_full_markers(timeline,geometry)
            with self.assertRaisesRegex(ValueError,"hold press/miss overlap unsupported"):
                verify_v2_inventory(timeline,geometry,v2)
            counts,diag,proof = verify_early_hold_misses(timeline,geometry,chart,v2)
            self.assertEqual(counts["native_hold_drop_markers"],1)
            self.assertEqual(diag["hold_marker_associations"][0]["head_row"],0)
            self.assertFalse(proof["credit_eligible"])
            self.assertEqual(proof["all_event_clock"]["references"],4)
            self.assertEqual(timeline.events,events)
            self.assertEqual(timeline.markers,markers)
            late_events=(events[0],events[1],
                         InputEvent(0,True,1.181158,0,.181158,2,0),
                         InputEvent(0,False,1.200,0,.200,2,0),*events[2:])
            _,_,late_proof=verify_early_hold_misses(
                replace(timeline,events=late_events),geometry,chart,v2)
            self.assertEqual(late_proof["policy"],"native_v2_outside_window_hold_miss_v1")
            # In-window press still fails even when V2 claims a miss.
            wrong=replace(timeline,events=(replace(events[0],song_seconds=.9,nearest_offset_seconds=-.1),*events[1:]))
            with self.assertRaisesRegex(ValueError,"not exclusively outside native window"):
                verify_early_hold_misses(wrong,geometry,chart,v2)
            with self.assertRaisesRegex(ValueError,"V2 miss inventory"):
                verify_early_hold_misses(timeline,geometry,chart,v2.replace("1.000000","-.275000"))
            with self.assertRaisesRegex(ValueError,"V2 H inventory"):
                verify_early_hold_misses(timeline,geometry,chart,v2.replace("H 18 0\n",""))
            with self.assertRaisesRegex(ValueError,"all-event clock"):
                verify_early_hold_misses(replace(timeline,events=(events[0],replace(events[1],song_seconds=.753),*events[2:])),geometry,chart,v2)
            with self.assertRaisesRegex(ValueError,"ChartKey"):
                verify_early_hold_misses(replace(timeline,header=replace(header,chart_key="wrong")),geometry,chart,v2)


if __name__=="__main__":
    unittest.main()
