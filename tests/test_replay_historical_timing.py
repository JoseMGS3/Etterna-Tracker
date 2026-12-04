import hashlib
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from dataclasses import replace

from tracker.replay_events import InputHeader, InputEvent, InputMarker, InputTimeline
from tracker.replay_geometry import Geometry
from tracker.replay_historical_timing import (
    _chart_key, recover_historical_sm, verify_v2_inventory, verify_msvc_v2)
from tracker.vendor.stepmania_timing import SSCWarpTiming


def fixture_geometry(rows, clock):
    return Geometry(anchors={(c,r):clock.seconds(r/48) for c,r in rows},
                    notes=[(c,clock.seconds(r/48)*1000,None) for c,r in rows],
                    mines=set(),rolls={},holds={},head_delta_ms=0,tail_delta_ms=0,
                    row_clock=clock)


class HistoricalTimingTests(unittest.TestCase):
    def run_candidate(self, *, segmented=False):
        # Current SM notes are at beats 8 and 9; historical rows are
        # four beats earlier, with their independently recorded origin.
        bpms = {0:120.0,192:120.0,384:240.0} if segmented else {0:120.0}
        actual = SSCWarpTiming(bpms=[(r/48,b) for r,b in bpms.items()],
                              stops=[],delays=[],warps=[],offset=-.25)
        base = SSCWarpTiming(bpms=[(0,120)],stops=[],delays=[],warps=[],offset=0)
        old_rows=[(0,192),(1,240),(2,480)]
        current=fixture_geometry([(c,r+192) for c,r in old_rows],base)
        historical=fixture_geometry(old_rows,actual)
        key=_chart_key(historical,bpms)
        h=InputHeader(key,"S",1,-.25,0,"nomods",0,3)
        events=(InputEvent(0,True,actual.seconds(4)+.01,192,.01,1,3),
                InputEvent(0,False,actual.seconds(4)+.03,192,.03,1,3),
                InputEvent(1,True,actual.seconds(5)+.02,240,.02,1,3),
                InputEvent(1,False,actual.seconds(5)+.04,240,.04,1,3),
                InputEvent(2,True,actual.seconds(10)+.01,480,.01,1,3),
                InputEvent(2,False,actual.seconds(10)+.03,480,.03,1,3))
        timeline=InputTimeline(h,events,())
        v2="192 0.010000 0\n240 0.020000 1\n480 0.010000 2\n"
        with TemporaryDirectory() as temp:
            p=Path(temp)/"test.sm"
            timing="0=-120,4=120,8=240" if segmented else "0=120"
            p.write_text("#TITLE:Test;\n#OFFSET:0;\n#BPMS:"+timing+
                         ";\n#NOTES:dance-single::Challenge:1:0,0,0,0,0:\n"
                         "0000\n0000\n0000\n0000,\n"
                         "0000\n0000\n0000\n0000,\n"
                         "1000\n0100\n0000\n0000,\n"
                         "0000\n0000\n0010\n0000;\n",encoding="utf-8")
            chart={"format":"sm","path":str(p),"chart_index":0,
                   "file_sha256":hashlib.sha256(p.read_bytes()).hexdigest()}
            recovered,audit,evidence=recover_historical_sm(timeline,current,chart,v2)
            self.assertEqual(evidence["policy"], "historical_sm_segment_timing_v1"
                             if segmented else "historical_sm_constant_bpm_v1")
            self.assertFalse(evidence["credit_eligible"])
            self.assertEqual(evidence["row_offset"]["offset_rows"],192)
            self.assertEqual(evidence["all_event_clock"]["references"],6)
            self.assertLess(audit["global_corrected_max_abs_ms"],.001)
            self.assertEqual(recovered.anchors,historical.anchors)
            self.assertEqual(current.anchors.keys(),{(0,384),(1,432),(2,672)})
            # Corrupt release timing: press-only clock would pass.
            wrong=replace(timeline,events=(events[0],replace(events[1],song_seconds=events[1].song_seconds+.002),*events[2:]))
            with self.assertRaisesRegex(ValueError,"all-event clock"):
                recover_historical_sm(wrong,current,chart,v2)
            with self.assertRaisesRegex(ValueError,"V2 hit offset"):
                recover_historical_sm(timeline,current,chart,v2.replace("0.010000","0.100000"))
            with self.assertRaisesRegex(ValueError,"ChartKey"):
                recover_historical_sm(replace(timeline,header=replace(h,chart_key="Xwrong")),current,chart,v2)

    def test_constant_bpm(self):
        self.run_candidate()

    def test_leading_negative_segment_candidate(self):
        self.run_candidate(segmented=True)

    def test_v2_corroborates_tap_overlap_only_with_complete_inventory(self):
        clock=SSCWarpTiming(bpms=[(0,120)],stops=[],delays=[],warps=[],offset=0)
        geo=fixture_geometry([(0,48),(1,96)],clock)
        h=InputHeader("X","S",1,0,0,"nomods",0,3)
        timeline=InputTimeline(h,(InputEvent(0,True,.65,48,.15,1,3),
                                  InputEvent(1,True,1.01,96,.01,1,3)),
                               (InputMarker("miss",48,0,1,3),))
        proof=verify_v2_inventory(timeline,geo,"48 1.000000 0\n96 0.010000 1\n")
        self.assertEqual(len(proof["press_miss_overlap"]),1)
        self.assertFalse(proof["credit_eligible"])
        for bad in ("48 0.150000 0\n96 0.010000 1\n",
                    "48 1.000000 0\n",
                    "48 1.000000 0\n96 0.010000 1\nH 60 0\n",
                    "48 1.000000 0\n48 1.000000 0\n96 0.010000 1\n"):
            with self.assertRaises(ValueError):
                verify_v2_inventory(timeline,geo,bad)

    def test_msvc_v2_requires_exact_key_and_header(self):
        # Two equal-time timing points invoke the MSVC candidate. The
        # simple tie has a deterministic last BPM of 120.
        from tracker.replay_geometry import osu_objects
        from tracker.replay_msvc_sort import MSVC_POLICY
        from tracker.replay_osu_clock import osu_bpms, sections
        text=("osu file format v14\n[General]\nMode:3\n[Difficulty]\nCircleSize:4\n"
              "[TimingPoints]\n0,400,4,2,0,100,1,0\n0,500,4,2,0,100,1,0\n"
              "[HitObjects]\n64,192,1000,1,0,0:0:0:0:\n"
              "192,192,1500,1,0,0:0:0:0:\n")
        clocks=[]
        anchors,holds,notes,objects=osu_objects(text,clock_out=clocks,sort_policy=MSVC_POLICY)
        geo=Geometry(anchors=anchors,notes=notes,mines=set(),rolls={},holds=holds,
                     head_delta_ms=0,tail_delta_ms=0,row_clock=clocks[0])
        bpms=osu_bpms(sections(text)["TimingPoints"],sort_policy=MSVC_POLICY)
        key=_chart_key(geo,bpms)
        h=InputHeader(key,"S",1,-1,0,"nomods",0,3)
        row0=next(r for c,r in anchors if c==0)
        row1=next(r for c,r in anchors if c==1)
        timeline=InputTimeline(h,(InputEvent(0,True,anchors[0,row0]+.15,row0,.15,1,3),
                                  InputEvent(1,True,anchors[1,row1]+.01,row1,.01,1,3)),
                               (InputMarker("miss",row0,0,1,3),))
        v2=f"{row0} 1.000000 0\n{row1} 0.010000 1\n"
        with TemporaryDirectory() as temp:
            p=Path(temp)/"test.osu"
            p.write_text(text,encoding="utf-8")
            chart={"format":"osu","path":str(p),
                   "file_sha256":hashlib.sha256(p.read_bytes()).hexdigest()}
            audit,proof=verify_msvc_v2(timeline,geo,chart,v2)
            self.assertFalse(proof["credit_eligible"])
            self.assertLess(audit["global_corrected_max_abs_ms"],.001)
            self.assertEqual(len(proof["v2"]["press_miss_overlap"]),1)
            with self.assertRaisesRegex(ValueError,"ChartKey"):
                verify_msvc_v2(replace(timeline,header=replace(h,chart_key="wrong")),geo,chart,v2)

    def test_same_rows_different_header_origin(self):
        # The source is unchanged in row geometry, but its file offset is
        # different from the historical InputData origin.
        base=SSCWarpTiming(bpms=[(0,150)],stops=[],delays=[],warps=[],offset=-.507958)
        actual=SSCWarpTiming(bpms=[(0,150)],stops=[],delays=[],warps=[],offset=-.436)
        rows=[(0,0),(1,48)]
        geometry=fixture_geometry(rows,base)
        key=_chart_key(geometry,{0:150})
        header=InputHeader(key,"S",1,-.436,0,"nomods",0,3)
        timeline=InputTimeline(header,(InputEvent(0,True,.446,0,.01,1,3),
                                        InputEvent(0,False,.466,0,.03,1,3),
                                        InputEvent(1,True,.856,48,.02,1,3),
                                        InputEvent(1,False,.876,48,.04,1,3)),())
        with TemporaryDirectory() as temp:
            path=Path(temp)/"fixture.sm"
            path.write_text("#TITLE:Test;\n#OFFSET:-0.507958;\n#BPMS:0=150;\n"
                            "#NOTES:dance-single::Challenge:1:0,0,0,0,0:\n"
                            "1000\n0100\n0000\n0000;\n",encoding="utf-8")
            chart={"format":"sm","path":str(path),"chart_index":0,
                   "file_sha256":hashlib.sha256(path.read_bytes()).hexdigest()}
            recovered,audit,proof=recover_historical_sm(
                timeline,geometry,chart,"0 0.010000 0\n48 0.020000 1\n")
            self.assertEqual(proof["policy"],"historical_sm_header_origin_v1")
            self.assertEqual(proof["row_offset"]["offset_rows"],0)
            self.assertEqual(recovered.anchors,fixture_geometry(rows,actual).anchors)
            self.assertLess(audit["global_corrected_max_abs_ms"],.001)
            self.assertFalse(proof["credit_eligible"])

    def test_exact_tap_hold_collision(self):
        from tracker.replay_historical_timing import recover_osu_exact_tap_hold_collision
        from tracker.replay_geometry import osu_objects
        source=("osu file format v14\n[General]\nMode:3\n"
                "[Difficulty]\nCircleSize:4\nOverallDifficulty:8\n"
                "[TimingPoints]\n0,500,4,2,0,100,1,0\n"
                "[HitObjects]\n64,192,1000,1,0,0:0:0:0:\n"
                "64,192,1000,128,0,1125:0:0:0:0:\n"
                "192,192,1500,1,0,0:0:0:0:\n")
        clean=source.replace("64,192,1000,1,0,0:0:0:0:\n","")
        clocks=[]
        anchors,holds,notes,_=osu_objects(clean,clock_out=clocks)
        geo=Geometry(anchors=anchors,notes=notes,mines=set(),rolls={},holds=holds,
                     head_delta_ms=0,tail_delta_ms=0,row_clock=clocks[0])
        key=_chart_key(geo,{0:120})
        header=InputHeader(key,"S",1,-1,0,"nomods",0,3)
        timeline=InputTimeline(header,(
            InputEvent(0,True,1.01,0,.01,2,0),
            InputEvent(0,False,1.15,0,.15,2,0),
            InputEvent(1,True,1.51,48,.01,1,3),
            InputEvent(1,False,1.55,48,.05,1,3)),())
        v2="0 0.010000 0 2\n48 0.010000 1\n"
        with TemporaryDirectory() as temp:
            path=Path(temp)/"fixture.osu"
            path.write_text(source,encoding="utf-8")
            chart={"format":"osu","original_od":8,"path":str(path),
                   "file_sha256":hashlib.sha256(path.read_bytes()).hexdigest(),
                   "notes":[*notes,(0,1000,None)]}
            recovered,audit,proof=recover_osu_exact_tap_hold_collision(
                timeline,chart,v2)
            self.assertEqual(proof["removed_coincident_taps"],[(0,1000,None)])
            self.assertEqual(recovered.notes,notes)
            self.assertFalse(proof["credit_eligible"])
            self.assertLess(audit["global_corrected_max_abs_ms"],.001)
            with self.assertRaisesRegex(ValueError,"collision imported inventory"):
                recover_osu_exact_tap_hold_collision(timeline,dict(chart,notes=notes),v2)
            with self.assertRaisesRegex(ValueError,"V2 miss inventory"):
                recover_osu_exact_tap_hold_collision(timeline,chart,v2.replace("0.010000 0","1.000000 0"))


if __name__=="__main__":
    unittest.main()
