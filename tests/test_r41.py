import hashlib
from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from tracker.replay_events import InputTimeline, InputHeader, InputEvent, InputMarker
from tracker.replay_geometry import Geometry, validate_full_markers
from tracker.replay_historical_timing import _chart_key
from tracker.replay_r41 import diagnostic_timeline, simulate
from tracker.replay_recorded_v2 import audit_recorded_v2
from tracker.vendor.stepmania_timing import SSCWarpTiming
from tracker.hybrid_credit import ln_window_audit
from tracker.player_dan import validate_trial


class Replay41(unittest.TestCase):
    def setUp(self):
        temp=TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        path=Path(temp.name).resolve()/"fixture.sm"
        path.write_bytes(b"synthetic")
        self.chart={"path":str(path),"format":"sm","chart_index":0,
                    "file_sha256":hashlib.sha256(path.read_bytes()).hexdigest()}

    def sample(self,hold=False):
        clock=SSCWarpTiming(bpms=[(0,120)],stops=[],delays=[],warps=[],offset=-1)
        geo=Geometry({(0,0):1.,(0,192):3.},[(0,1000,1125 if hold else None),(0,3000,None)],
                     set(),{},{(0,0):12} if hold else {},0,0,row_clock=clock)
        header=InputHeader(_chart_key(geo,{0:120}),"S",1,-1,0,"nomods",0,3)
        events=(InputEvent(0,True,3.,192,0,1,3),InputEvent(0,False,3.1,192,.1,1,3))
        if hold:
            markers=(InputMarker("miss",0,0,2,0),InputMarker("hold_drop",125,0,note_subtype=0))
            v2="0 1 0 2\n192 0 0\nH 125 0\n"
        else:
            events+=(InputEvent(0,True,1.,0,0,1,3),InputEvent(0,False,1.1,0,.1,1,3))
            markers=()
            v2="0 0 0\n192 0 0\n"
        return InputTimeline(header,events,markers),geo,v2

    def test_order_proven_inventory_only(self):
        raw,g,v=self.sample()
        t,p=diagnostic_timeline(raw,g,self.chart,v)
        self.assertEqual(t.events,raw.events[2:]+raw.events[:2])
        self.assertEqual(p["input_order"]["timestamps_modified"],0)
        self.assertFalse(p["credit_eligible"])
        for bad in (v.replace("192 0","192 .01"),"0 0 0\n"):
            with self.assertRaises(ValueError):
                diagnostic_timeline(raw,g,self.chart,bad)

    def test_diagnostic_has_no_credit(self):
        raw,g,v=self.sample()
        play={"rate":1,"score_key":"S","chart_key":raw.header.chart_key}
        row={"chart_dan_candidate_sides":["rice"],"category":"rice"}
        verdict={"od_source":"estimated_at_1x","reference_od":8,"rate_verdicts":{"1":row}}
        class Judge:
            def judge(self,req):
                return {"status":"simulated","player_dan_credit":None}
        with patch("tracker.replay_r41.full_geometry",return_value=g), \
             patch("tracker.replay_r41.read_score_v2",return_value=v), \
             patch("tracker.dan.classify_one",return_value=verdict), \
             patch("tracker.vibro.interpret_vibro",return_value={"vibro_display_status":"clean"}):
            out=simulate(None,play,raw,self.chart,None,Judge())
        self.assertEqual(out["status"],"diagnostic_simulated")
        self.assertFalse(out["credit_eligible"])
        with self.assertRaises(ValueError):
            validate_trial(out)

    def test_detached_h_stays_unassigned(self):
        raw,g,v=self.sample(True)
        with self.assertRaisesRegex(ValueError,"ownership unresolved"):
            audit_recorded_v2(raw,g,self.chart,v)
        t,p=diagnostic_timeline(raw,g,self.chart,v)
        self.assertEqual(t,raw)
        self.assertFalse(p["detached_marker"]["ownership_confirmed"])
        with self.assertRaises(ValueError):
            validate_full_markers(t,g)
        with self.assertRaises(ValueError):
            diagnostic_timeline(raw,g,self.chart,v.replace("125","124"))
        with self.assertRaises(ValueError):
            diagnostic_timeline(replace(raw,markers=raw.markers+raw.markers[1:]),g,self.chart,v)
        with self.assertRaises(ValueError):
            diagnostic_timeline(raw,replace(g,holds={(0,0):12,(0,64):72}),self.chart,v)

    def test_malody_style_overlapping_presses_stay_pending(self):
        raw,g,v=self.sample(True)
        times=[2.852264,2.860619,2.868172,2.878075,2.863594,3.1]
        events=tuple(InputEvent(0,i%2==0,s,192,s-3,1,3) for i,s in enumerate(times))
        with self.assertRaisesRegex(ValueError,"alternating key state"):
            diagnostic_timeline(replace(raw,events=events),g,self.chart,v.replace("192 0","192 -.147736"))

    def test_ln_window_boundaries(self):
        notes=[(0,i*100,i*100+50 if i<9 else None) for i in range(20)]
        notes.extend((0,10000+i*100,10050+i*100) for i in range(7))
        self.assertEqual(ln_window_audit(notes),{"total_notes":27,"kept_notes":20,"note_share":.7407})
        self.assertEqual(ln_window_audit(notes+[(0,10700,10750)])["kept_notes"],28)
        self.assertIsNone(ln_window_audit([(0,500,500)]))

    def test_audit_selects_only_affected_publications(self):
        import json
        import sqlite3
        from contextlib import closing
        from scripts.audit_r41 import targets
        from tracker.desktop_api import APP,VERSION
        db=Path(self.chart["path"]).with_suffix(".db")
        with closing(sqlite3.connect(db)) as conn:
            conn.executescript(f"PRAGMA application_id={APP}; PRAGMA user_version={VERSION};"
                               "CREATE TABLE plays(score_key,status,payload);")
            for key,status,data in [
                ("A","pending",{"reason":"unsupported input sequence"}),
                ("B","pending",{"reason":"hold drop marker ownership unresolved"}),
                ("C","simulated",{"dan_audit":{"rejections":{"ln":"verified LN section analysis unavailable"}}}),
                ("D","simulated",{"dan_audit":{"rejections":None}}),
                ("E","invalid",{"reason":"unsupported input sequence"})]:
                conn.execute("INSERT INTO plays VALUES(?,?,?)",
                             (key,status,json.dumps(dict(data,chart_key="X",rate=1))))
            conn.commit()
        before=db.read_bytes()
        self.assertEqual(targets(db),{k:("X",1) for k in "ABC"})
        self.assertEqual(db.read_bytes(),before)

    def test_pilot_detached_marker_is_display_only(self):
        from tracker.replay_rice_pilot import pilot
        from tracker.desktop_api import display_simulations
        from tracker.player_dan import REV
        raw,g,v=self.sample(True)
        root=Path(self.chart["path"]).parent
        ck=raw.header.chart_key
        play=dict(score_key="S",chart_key=ck,rate=1,grade="Grade_Tier02",valid=True,
                  replay_paths={"InputData":str(root/"Save"/"InputData"/"S")})
        report={"scores":[play],"charts":{ck:self.chart}}
        row={"chart_dan_candidate_sides":["rice"],"category":"rice"}
        vd={"od_source":"estimated_at_1x","reference_od":8,"rate_verdicts":{"1":row}}
        class Judge:
            def judge(self,req):
                return dict(status="simulated",upstream_revision=REV,version="replay-judge-v2",
                            accuracy_mode="stable",chart_category="rice",rate=1,od=8,
                            counts=[0,1,0,0,0,0,1],total_judgments=2,accuracy_percent=50,
                            accuracy_v1_percent=50,accuracy_v2_percent=50,player_dan_credit=None)
        with patch("tracker.replay_rice_pilot.load_input_timeline",return_value=raw), \
             patch("tracker.replay_geometry.full_geometry",return_value=g), \
             patch("tracker.replay_r41.full_geometry",return_value=g), \
             patch("tracker.replay_r41.read_score_v2",return_value=v), \
             patch("tracker.dan.classify_one",return_value=vd), \
             patch("tracker.vibro.interpret_vibro",return_value={"vibro_display_status":"clean"}):
            result=pilot(report,root,None,Judge(),full=True)["scores"]["S"]
        self.assertEqual(result["status"],"diagnostic_simulated",result)
        self.assertFalse(result["credit_eligible"])
        self.assertEqual(display_simulations(result,{},verified=False)["rc"]["scope"],"diagnostic")

    def test_fixed_inventory_without_reordering_or_credit(self):
        from tracker.replay_r41 import recorded_diagnostic
        from tracker.desktop_presentation import rejection_details
        raw,g,v=self.sample(True)
        times=[2.852264,2.860619,2.868172,2.878075,2.863594,3.1]
        events=tuple(InputEvent(0,i%2==0,s,192,s-3,1,3) for i,s in enumerate(times))
        raw=replace(raw,events=events)
        v=v.replace("192 0","192 -.147736")
        play={"score_key":"S","chart_key":raw.header.chart_key,"rate":1}
        with patch("tracker.replay_r41.full_geometry",return_value=g), \
             patch("tracker.replay_r41.read_score_v2",return_value=v), \
             patch("tracker.dan.classify_one",return_value={"od_source":"estimated","reference_od":8}):
            result=recorded_diagnostic(None,play,raw,self.chart,None)
        self.assertFalse(result["credit_eligible"])
        self.assertFalse(result["physical_input_simulated"])
        self.assertEqual(result["recorded_heads"],2)
        self.assertEqual(result["fixed_taps"]["tap_judgments"],1)
        self.assertFalse(result["detached_marker"]["ownership_confirmed"])
        self.assertEqual(raw.events,events)
        reasons=rejection_details({"status":"pending","recorded_diagnostic":result},{})
        self.assertTrue(any("Excludes holds and unrecorded notes" in x for x in reasons))

    def test_section_cut_preserves_object_lines_and_clock(self):
        from scripts.r41_evidence import cut_source
        from tracker.dan import synthetic_osu
        notes=[(i%4,1000+i*100,1050+i*100 if i<9 else None) for i in range(20)]
        notes.extend((i%4,11000+i*100,None) for i in range(10))
        text=synthetic_osu(notes,[(0,120)],8)
        cut=cut_source(("original_osu",text,None,notes),8)
        self.assertEqual(cut[3],notes[:20])
        self.assertEqual(cut[1].split("[HitObjects]")[0],text.split("[HitObjects]")[0])
        self.assertEqual(cut[1].strip().split("[HitObjects]")[1].splitlines()[1:],
                         text.strip().split("[HitObjects]")[1].splitlines()[1:21])
        with self.assertRaisesRegex(ValueError,"inventory differs"):
            cut_source(("original_osu",text,None,notes[:-1]),8)
