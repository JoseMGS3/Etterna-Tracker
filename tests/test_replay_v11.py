import unittest
import hashlib
import tempfile
from pathlib import Path
from types import SimpleNamespace
from dataclasses import replace
from tracker.replay_discovery import osu_key_candidates, discover_missing_osu
from tracker.replay_sm_precision import verify_decimal_truncation
from tracker.replay_geometry import Geometry
from tracker.replay_recovery import resolve_candidates
from tracker.replay_events import InputHeader,InputTimeline,InputEvent
from tracker.vendor.stepmania_timing import SSCWarpTiming

OSU = """osu file format v14
[General]
Mode:3
[Metadata]
Title:Test
Artist:Test
[Difficulty]
CircleSize:4
OverallDifficulty:8
[TimingPoints]
0,500,4,2,0,100,1,0
[HitObjects]
64,192,500,1,0,0:0:0:0:
192,192,1000,128,0,1500:0:0:0:0:
"""

class V11Tests(unittest.TestCase):
    def test_native_hash_with_and_without_lifts(self):
        expected = {"X"+hashlib.sha1(b"10001200200120").hexdigest():[False],
                    "X"+hashlib.sha1(b"100012002001200500120").hexdigest():[True]}
        self.assertEqual(osu_key_candidates(OSU),expected)

    def test_discovery_only_for_missing_key_in_pack(self):
        key = next(iter(osu_key_candidates(OSU)))
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)/"Songs"/"Test pack"/"Single"
            base.mkdir(parents=True)
            (base/"map.osu").write_text(OSU,encoding="utf8")
            score = SimpleNamespace(chart_key=key,pack="Test pack")
            found,audit = discover_missing_osu(tmp,[score],{})
            self.assertEqual(audit["matched_keys"],1)
            self.assertEqual(found[key][0]["original_od"],8)
            self.assertEqual(discover_missing_osu(tmp,[score],{key:[]})[0],{})
            (base/"sibling.osu").write_text(OSU,encoding="utf8")
            self.assertEqual(discover_missing_osu(tmp,[score],{})[0],{})

    def test_decimal_proof(self):
        data = {"format":"sm","bpms":[(0,120),(1.000001,60)],
                "stops":[],"delays":[],"offset":0.0000002}
        chart = {"note_data":"0000\\n0000\\n1000\\n0000".replace("\\n","\n")}
        clock = SSCWarpTiming(bpms=data["bpms"],stops=[],delays=[],warps=[],
                               offset=data["offset"])
        # At beat 2: decimal clock 1499.9993ms, native 1499.9998ms.
        # Shift offset slightly so the native clock lands on 1500ms.
        data["offset"]=-0.0000002
        clock = SSCWarpTiming(bpms=data["bpms"],stops=[],delays=[],warps=[],
                               offset=data["offset"])
        obj = [(0,clock.seconds(2)*1000,None,None)]
        fixed,proof = verify_decimal_truncation(data,chart,[(0,1499,None)],obj,clock)
        self.assertEqual(fixed,[(0,1500,None)])
        self.assertEqual(proof["changed_heads"],1)
        with self.assertRaises(ValueError):
            verify_decimal_truncation(data,chart,[(0,1498,None)],obj,clock)

    def test_offset_tie_requires_pack(self):
        clock = lambda off: SSCWarpTiming(bpms=[(0,120)],stops=[],delays=[],warps=[],offset=off)
        a,b=clock(-.295986),clock(-.296)
        def geo(c):return Geometry({(0,48):c.seconds(1)},[(0,c.seconds(1)*1000,None)],
                                   set(),{},{},0,0,row_clock=c)
        ca={"file_sha256":"a","chart_index":0,"original_od":None,"format":"sm",
            "path":str(Path("Songs")/"Pack A"/"song.sm")}
        cb=dict(ca,file_sha256="b",path=str(Path("Songs")/"Pack B"/"song.sm"))
        t=InputTimeline(InputHeader("X","S",1,-.295986,0,"nomods",0,3),
                        (InputEvent(0,True,.795986,48,0,1,3),),())
        prepared=[(ca,geo(a),"a"),(cb,geo(b),"b")]
        d={}
        self.assertEqual(resolve_candidates(prepared,t,d,play={"pack":"Pack A"})[0],ca)
        self.assertEqual(d["source_resolution"],"unique_header_offset_and_pack")
        with self.assertRaisesRegex(ValueError,"multiple"):
            resolve_candidates(prepared,t,{},play={"pack":"Pack B"})
