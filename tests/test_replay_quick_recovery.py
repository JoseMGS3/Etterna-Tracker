import hashlib
import struct
from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
import unittest

from tracker.replay_events import InputHeader, InputEvent, InputMarker, InputTimeline
from tracker.replay_geometry import Geometry, osu_objects, simfile_objects
from tracker.replay_historical_timing import _chart_key
from tracker.replay_quick_recovery import (
    recover_constant_osu, recover_osu_typed_source, recover_orphan_sm_tails)
from tracker.vendor.stepmania_timing import SSCWarpTiming


class QuickRecoveryTests(unittest.TestCase):
    def test_constant_cache_origin_requires_all_three_sources(self):
        text=("osu file format v14\n[General]\nMode:3\n[Difficulty]\n"
              "CircleSize:4\nOverallDifficulty:8\n"
              "[TimingPoints]\n0,500,4,2,0,100,1,0\n500,-80,4,2,0,100,0,0\n"
              "[HitObjects]\n64,192,1000,1,0,0:0:0:0:\n"
              "192,192,1500,128,0,1625:0:0:0:\n")
        bpms={0:120}
        anchors,holds,notes,_=osu_objects(text,bpms_override=bpms)
        clock=SSCWarpTiming(bpms=[(0,120)],stops=[],delays=[],warps=[],offset=-.25)
        shifted={(c,r+48):clock.seconds((r+48)/48) for c,r in anchors}
        geo=Geometry(anchors=shifted,notes=notes,mines=set(),rolls={},
                     holds={(c,r+48):t+48 for (c,r),t in holds.items()},
                     head_delta_ms=0,tail_delta_ms=0,row_clock=clock)
        h=InputHeader(_chart_key(geo,bpms),"S",1,-.25,0,"nomods",0,3)
        events=(InputEvent(0,True,.76,48,.01,1,3),
                InputEvent(0,False,.78,48,.03,1,3),
                InputEvent(1,True,1.26,96,.01,2,0),
                InputEvent(1,False,1.39,96,.14,2,0))
        timeline=InputTimeline(h,events,())
        v2="48 0.010000 0\n96 0.010000 1 2\n"
        cache=dict(TIMINGDATAID=None,STOPS="",DELAYS="",WARPS="",FAKES="",
                   BPMS="0.000=120.000",OFFSET=-1.,
                   SERIALIZEDNOTEDATA=struct.pack("<IfIf",1,0.,2,.5))
        with TemporaryDirectory() as temp:
            p=Path(temp)/"fixture.osu"
            p.write_text(text,encoding="utf-8")
            chart=dict(format="osu",path=str(p),original_od=8,chart_index=None,
                       notes=notes,file_sha256=hashlib.sha256(p.read_bytes()).hexdigest())
            with patch("tracker.replay_quick_recovery.read_cache_row",return_value=cache):
                result,audit,proof=recover_constant_osu(temp,timeline,chart,v2)
                self.assertEqual(result.anchors,shifted)
                self.assertEqual(proof["offset_rows"],48)
                self.assertEqual(proof["note_translation_ms"],-250)
                self.assertFalse(proof["credit_eligible"])
                self.assertLess(audit["global_corrected_max_abs_ms"],.001)
                with self.assertRaises(ValueError):
                    recover_constant_osu(temp,timeline,chart,v2.replace("96","97"))
                wrong=replace(timeline,events=(*events[:3],replace(events[3],song_seconds=1.393)))
                with self.assertRaisesRegex(ValueError,"all-event clock"):
                    recover_constant_osu(temp,wrong,chart,v2)
            with patch("tracker.replay_quick_recovery.read_cache_row",
                       return_value=dict(cache,SERIALIZEDNOTEDATA=struct.pack("<IfIf",1,0.,2,.503))):
                with self.assertRaisesRegex(ValueError,"serialized note clock"):
                    recover_constant_osu(temp,timeline,chart,v2)

    def test_typed_lift_source_requires_key_and_v2(self):
        text=("osu file format v14\n[General]\nMode:3\n[Difficulty]\n"
              "CircleSize:4\nOverallDifficulty:8\n"
              "[TimingPoints]\n0,500,4,2,0,100,1,0\n"
              "[HitObjects]\n64,192,1000,128,0,1125:0:0:0:\n"
              "192,192,1500,1,0,0:0:0:0:\n")
        clocks=[]
        a,holds,notes,_=osu_objects(text,clock_out=clocks)
        geo=Geometry(anchors=a,notes=notes,mines=set(),rolls={},holds=holds,
                     head_delta_ms=0,tail_delta_ms=0,row_clock=clocks[0],
                     lifts={(c,r) for (c,_),r in holds.items()})
        h=InputHeader(_chart_key(geo,{0:120},lifts=True),"S",1,-1,0,"nomods",0,3)
        events=(InputEvent(0,True,1.01,0,.01,2,0),
                InputEvent(0,False,1.15,0,.15,2,0),
                InputEvent(1,True,1.681,48,.181,1,3),
                InputEvent(1,False,1.70,48,.20,1,3))
        timeline=InputTimeline(h,events,(InputMarker("miss",48,1,1,3),))
        v2="0 0.010000 0 2\n48 1.000000 1\n"
        with TemporaryDirectory() as temp:
            p=Path(temp)/"fixture.osu"
            p.write_text(text,encoding="utf-8")
            chart=dict(format="osu",path=str(p),original_od=8,notes=notes,
                       file_sha256=hashlib.sha256(p.read_bytes()).hexdigest())
            result,audit,proof=recover_osu_typed_source(timeline,chart,v2,sort_policy="stable")
            self.assertTrue(proof["native_lifts"])
            self.assertEqual(result.holds,{k:r-1 for k,r in holds.items()})
            self.assertEqual(result.notes,notes)
            self.assertFalse(proof["credit_eligible"])
            with self.assertRaises(ValueError):
                recover_osu_typed_source(timeline,chart,v2.replace("1.000000","0.181000"),sort_policy="stable")

    def test_orphan_sm_tail_does_not_delete_playable_notes(self):
        clock=SSCWarpTiming(bpms=[(0,120)],stops=[],delays=[],warps=[],offset=0)
        a,mines,rolls,holds,objects,lifts=simfile_objects(
            [(0,"1000"),(1,"0200"),(2,"0300"),(3,"0000")],clock)
        notes=[(c,h,t) for c,h,t,_ in objects]
        geo=Geometry(anchors=a,notes=notes,mines=mines,rolls=rolls,holds=holds,
                     head_delta_ms=0,tail_delta_ms=0,row_clock=clock)
        h=InputHeader(_chart_key(geo,{0:120}),"S",1,0,0,"nomods",0,3)
        timeline=InputTimeline(h,(
            InputEvent(0,True,.01,0,.01,1,3),
            InputEvent(0,False,.03,0,.03,1,3),
            InputEvent(1,True,.51,48,.01,2,0),
            InputEvent(1,False,1.01,48,.51,2,0)),())
        with TemporaryDirectory() as temp:
            p=Path(temp)/"fixture.sm"
            p.write_text("#TITLE:Test;\n#OFFSET:0;\n#BPMS:0=120;\n"
                         "#NOTES:dance-single::Hard:1:0,0,0,0,0:\n"
                         "1000\n0200\n0300\n3000;\n",encoding="utf-8")
            chart=dict(format="sm",path=str(p),chart_index=0,notes=notes,
                       warnings=["ignored unmatched StepMania hold tail"],zero_duration_holds=0,
                       file_sha256=hashlib.sha256(p.read_bytes()).hexdigest())
            result,audit,proof=recover_orphan_sm_tails(timeline,chart,
                                                      "0 0.010000 0\n48 0.010000 1 2\n")
            self.assertEqual(proof["ignored_orphan_tails"],[(0,144)])
            self.assertEqual(result.anchors,a)
            self.assertFalse(proof["credit_eligible"])
            with self.assertRaises(ValueError):
                recover_orphan_sm_tails(timeline,dict(chart,notes=notes[:1]),
                                       "0 0.010000 0\n48 0.010000 1 2\n")

    def test_exact_zero_hold_preserves_head_and_requires_cache(self):
        from tracker.replay_quick_recovery import recover_zero_duration_osu
        text=("osu file format v14\n[General]\nMode:3\n[Difficulty]\n"
              "CircleSize:4\nOverallDifficulty:8\n"
              "[TimingPoints]\n0,499.9999,4,2,0,100,1,0\n500,-80,4,2,0,100,0,0\n"
              "[HitObjects]\n64,192,1000,128,0,1000:0:0:0:\n"
              "192,192,1500,128,0,1625:0:0:0:\n")
        clean=text.replace("64,192,1000,128","64,192,1000,1")
        clocks=[]
        a,holds,notes,_=osu_objects(clean,bpms_override={0:120},clock_out=clocks)
        geo=Geometry(anchors=a,notes=notes,mines=set(),rolls={},holds=holds,
                     head_delta_ms=0,tail_delta_ms=0,row_clock=clocks[0])
        h=InputHeader(_chart_key(geo,{0:120}),"S",1,-1,0,"nomods",0,3)
        timeline=InputTimeline(h,(
            InputEvent(0,True,1.01,0,.01,1,3),
            InputEvent(0,False,1.03,0,.03,1,3),
            InputEvent(1,True,1.51,48,.01,2,0),
            InputEvent(1,False,1.64,48,.14,2,0)),())
        v2="0 0.010000 0\n48 0.010000 1 2\n"
        cache=dict(TIMINGDATAID=None,STOPS="",DELAYS="",WARPS="",FAKES="",
                   BPMS="0.000=120.000",OFFSET=-1.,
                   SERIALIZEDNOTEDATA=struct.pack("<IfIf",1,0.,2,.5))
        with TemporaryDirectory() as temp:
            p=Path(temp)/"fixture.osu"
            p.write_text(text,encoding="utf-8")
            chart=dict(format="osu",path=str(p),original_od=8,chart_index=None,
                       notes=notes,zero_duration_holds=1,warnings=["zero-duration hold"],
                       file_sha256=hashlib.sha256(p.read_bytes()).hexdigest())
            with patch("tracker.replay_quick_recovery.read_cache_row",return_value=cache):
                result,audit,proof=recover_zero_duration_osu(temp,timeline,chart,v2)
                self.assertEqual(proof["converted_zero_holds"],[(0,1000)])
                self.assertEqual(result.notes,notes)
                self.assertEqual(result.holds,holds)
                self.assertFalse(proof["credit_eligible"])
                self.assertLess(audit["global_corrected_max_abs_ms"],.001)
                with self.assertRaisesRegex(ValueError,"warning inventory"):
                    recover_zero_duration_osu(temp,timeline,dict(chart,zero_duration_holds=2),v2)
            with patch("tracker.replay_quick_recovery.read_cache_row",
                       return_value=dict(cache,SERIALIZEDNOTEDATA=struct.pack("<IfIf",1,0.,2,.503))):
                with self.assertRaisesRegex(ValueError,"serialized note clock"):
                    recover_zero_duration_osu(temp,timeline,chart,v2)


if __name__=="__main__":
    unittest.main()
