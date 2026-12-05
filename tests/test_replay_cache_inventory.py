import hashlib
import struct
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from dataclasses import replace
import unittest

from tracker.replay_events import InputHeader, InputEvent, InputMarker, InputTimeline
from tracker.replay_geometry import Geometry, osu_objects
from tracker.replay_historical_timing import _chart_key
from tracker.replay_cache_inventory import (
    recover_cache_inventory, RelativeRows, cache_heads, _compare_chords)


class CacheInventoryTests(unittest.TestCase):
    def test_cache_rows_independent_and_bounded(self):
        mapper=RelativeRows({0:120})
        rows,proof=cache_heads(struct.pack("<IfIf",1,0.,2,.5),mapper,0)
        self.assertEqual(rows,[(0,1),(48,2)])
        self.assertEqual(_compare_chords(rows,[(0,1),(49,2)]),{0:1,1:1})
        with self.assertRaisesRegex(ValueError,"chord identity"):
            _compare_chords(rows,[(0,1),(50,2)])
        with self.assertRaisesRegex(ValueError,"chord identity"):
            _compare_chords(rows,[(0,1),(48,4)])
        with self.assertRaisesRegex(ValueError,"inversion"):
            cache_heads(struct.pack("<IfIf",1,0.,2,.503),mapper,0)

    def test_osu_local_row_keeps_source_endpoints_and_raw_input(self):
        text=("osu file format v14\n[General]\nMode:3\n[Difficulty]\n"
              "CircleSize:4\nOverallDifficulty:8\n"
              "[TimingPoints]\n0,500,4,2,0,100,1,0\n"
              "[HitObjects]\n64,192,1000,1,0,0:0:0:0:\n"
              "192,192,1500,128,0,1625:0:0:0:\n")
        clocks=[]
        a,holds,notes,_=osu_objects(text,clock_out=clocks)
        clock=clocks[0]
        geo=Geometry(anchors={(0,0):1.,(1,49):clock.seconds(49/48)},
                     notes=notes,mines=set(),rolls={},holds={(1,49):60},
                     head_delta_ms=0,tail_delta_ms=0,row_clock=clock)
        key=_chart_key(geo,{0:120})
        h=InputHeader(key,"S",1,-1,0,"nomods",0,3)
        events=(InputEvent(0,True,1.01,0,.01,1,3),
                InputEvent(0,False,1.03,0,.03,1,3),
                InputEvent(1,True,clock.seconds(49/48)+.01,49,.01,2,0),
                InputEvent(1,False,clock.seconds(49/48)+.14,49,.14,2,0))
        timeline=InputTimeline(h,events,())
        cache=dict(TIMINGDATAID=None,STOPS="",DELAYS="",WARPS="",FAKES="",
                   BPMS="0.000=120.000",OFFSET=-1.,
                   SERIALIZEDNOTEDATA=struct.pack("<IfIf",1,0.,2,.5))
        v2="0 0.010000 0\n49 0.010000 1 2\n"
        with TemporaryDirectory() as temp:
            p=Path(temp)/"fixture.osu"
            p.write_text(text,encoding="utf-8")
            chart=dict(format="osu",path=str(p),original_od=8,chart_index=None,
                       chart_key=key,notes=notes,file_sha256=hashlib.sha256(p.read_bytes()).hexdigest())
            with patch("tracker.replay_cache_inventory.read_cache_row",return_value=cache):
                recovered,audit,proof=recover_cache_inventory(temp,timeline,chart,v2)
                self.assertEqual(recovered.notes,notes)
                self.assertEqual(recovered.holds,{(1,49):60})
                self.assertEqual(timeline.events,events)
                self.assertEqual(proof["source_replay_row_shifts"],{0:1,1:1})
                self.assertLess(audit["global_corrected_max_abs_ms"],.001)
                self.assertFalse(proof["credit_eligible"])
                self.assertFalse(proof["historical_tail_identity_proven"])
                with self.assertRaisesRegex(ValueError,"chord identity"):
                    recover_cache_inventory(temp,timeline,chart,v2.replace("49","50"))
                with self.assertRaises(ValueError):
                    recover_cache_inventory(temp,timeline,chart,v2.replace("0.010000 1","0.020000 1"))
                bad=replace(timeline,events=(*events[:3],replace(events[3],song_seconds=events[3].song_seconds+.003)))
                with self.assertRaisesRegex(ValueError,"all-event clock"):
                    recover_cache_inventory(temp,bad,chart,v2)

    def test_chord_repartition_preserves_cache_key_not_playback_key(self):
        text=("osu file format v14\n[General]\nMode:3\n[Difficulty]\n"
              "CircleSize:4\nOverallDifficulty:8\n"
              "[TimingPoints]\n0,500,4,2,0,100,1,0\n"
              "[HitObjects]\n64,192,1000,1,0,0:0:0:0:\n"
              "192,192,1500,1,0,0:0:0:0:\n"
              "320,192,1500,1,0,0:0:0:0:\n"
              "448,192,1750,132,0,1800:0:0:0:\n")
        from tracker.vendor.stepmania_timing import SSCWarpTiming
        clock=SSCWarpTiming(bpms=[(0,120)],stops=[],delays=[],warps=[],offset=-1)
        source_notes=[(0,1000,None),(1,1500,None),(2,1500,None)]
        base=Geometry(anchors={(0,0):1.,(1,48):1.5,(2,48):1.5},
                      notes=source_notes,mines=set(),rolls={},holds={},
                      head_delta_ms=0,tail_delta_ms=0,row_clock=clock)
        key=_chart_key(base,{0:120})
        h=InputHeader(key,"S",1,-1,0,"nomods",0,3)
        events=(InputEvent(0,True,1.01,0,.01,1,3),
                InputEvent(0,False,1.03,0,.03,1,3),
                InputEvent(1,True,1.51,48,.01,1,3),
                InputEvent(2,True,clock.seconds(49/48)+.01,49,.01,1,3),
                InputEvent(1,False,1.54,48,.04,1,3),
                InputEvent(2,False,clock.seconds(49/48)+.04,49,.04,1,3))
        timeline=InputTimeline(h,events,())
        v2="0 0.010000 0\n48 0.010000 1\n49 0.010000 2\n"
        cache=dict(TIMINGDATAID=None,STOPS="",DELAYS="",WARPS="",FAKES="",
                   BPMS="0.000=120.000",OFFSET=-1.,
                   SERIALIZEDNOTEDATA=struct.pack("<IfIf",1,0.,6,.5))
        with TemporaryDirectory() as temp:
            p=Path(temp)/"fixture.osu"
            p.write_text(text,encoding="utf-8")
            chart=dict(format="osu",path=str(p),original_od=8,chart_index=None,
                       chart_key=key,notes=source_notes+[(3,1750,1800)],
                       file_sha256=hashlib.sha256(p.read_bytes()).hexdigest())
            with patch("tracker.replay_cache_inventory.read_cache_row",return_value=cache):
                result,audit,proof=recover_cache_inventory(temp,timeline,chart,v2)
                self.assertEqual(result.notes,source_notes)
                self.assertEqual(proof["omitted_type132"],[(3,1750,1800)])
                self.assertEqual(proof["policy"],"osu_cache_v2_chord_repartition_v1")
                self.assertEqual(proof["cache_chart_key"],key)
                self.assertFalse(proof["playback_key_matches"])
                self.assertFalse(proof["credit_eligible"])
                with self.assertRaises(ValueError):
                    recover_cache_inventory(temp,timeline,chart,v2.replace("49","50"))
            with patch("tracker.replay_cache_inventory.read_cache_row",
                       return_value=dict(cache,SERIALIZEDNOTEDATA=struct.pack("<IfIf",1,0.,10,.5))):
                with self.assertRaises(ValueError):
                    recover_cache_inventory(temp,timeline,chart,v2)

    def test_sm_local_row_and_historical_origin(self):
        from tracker.vendor.stepmania_timing import SSCWarpTiming
        clock=SSCWarpTiming(bpms=[(0,120)],stops=[],delays=[],warps=[],offset=-.015)
        source_notes=[(0,2000,None),(1,2500,None)]
        base=Geometry(anchors={(0,192):2.,(1,240):2.5},notes=source_notes,
                      mines=set(),rolls={},holds={},head_delta_ms=0,tail_delta_ms=0)
        key=_chart_key(base,{0:120})
        h=InputHeader(key,"S",1,-.015,0,"nomods",0,3)
        events=(InputEvent(0,True,2.025,192,.01,1,3),
                InputEvent(0,False,2.045,192,.03,1,3),
                InputEvent(1,True,clock.seconds(241/48)+.02,241,.02,1,3),
                InputEvent(1,False,clock.seconds(241/48)+.04,241,.04,1,3))
        timeline=InputTimeline(h,events,())
        cache=dict(TIMINGDATAID=None,STOPS="",DELAYS="",WARPS="",FAKES="",
                   BPMS="0.000=120.000",OFFSET=0.,
                   SERIALIZEDNOTEDATA=struct.pack("<IfIf",1,0.,2,.5))
        with TemporaryDirectory() as temp:
            p=Path(temp)/"fixture.sm"
            p.write_text("#TITLE:Test;\n#OFFSET:0;\n#BPMS:0=120;\n"
                         "#NOTES:dance-single::Hard:1:0,0,0,0,0:\n"
                         "0000\n0000\n0000\n0000,\n1000\n0100\n0000\n0000;\n",
                         encoding="utf-8")
            chart=dict(format="sm",path=str(p),original_od=None,chart_index=0,
                       chart_key=key,notes=source_notes,file_sha256=hashlib.sha256(p.read_bytes()).hexdigest())
            with patch("tracker.replay_cache_inventory.read_cache_row",return_value=cache):
                result,audit,proof=recover_cache_inventory(
                    temp,timeline,chart,"192 0.010000 0\n241 0.020000 1\n")
                self.assertEqual(proof["policy"],"sm_cache_v2_local_rows_v1")
                self.assertEqual(result.anchors,{(0,192):clock.seconds(4),(1,241):clock.seconds(241/48)})
                self.assertEqual(proof["source_replay_row_shifts"],{0:1,1:1})
                self.assertFalse(proof["credit_eligible"])


if __name__=="__main__":
    unittest.main()
