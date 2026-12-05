import unittest
from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory

from tracker.charts import Chart,resolve_chart
from tracker.replay_events import InputHeader,InputEvent,InputTimeline
from tracker.replay_geometry import Geometry
from tracker.replay_inventory import audit_inventory, non_4k_scope
from tracker.replay_invalid_theory import project_original,remove_invalid_token,original_coordinates,original_v2_coordinates
from tracker.vendor.stepmania_timing import SSCWarpTiming


class ExcludedScoreDiagnosticsTests(unittest.TestCase):
    def fixture(self,mod="Left"):
        clock=SSCWarpTiming(bpms=[(0,120)],stops=[],delays=[],warps=[],offset=-1)
        # Left played lane 0 maps to original lane 2.
        geo=Geometry(anchors={(2,0):1.},notes=[(2,1000,None)],
                     mines=set(),rolls={},holds={},head_delta_ms=0,
                     tail_delta_ms=0,row_clock=clock)
        h=InputHeader("X","S",1,-1,0,mod,0,3)
        events=(InputEvent(0,True,1.01,0,.01,1,3),
                InputEvent(0,False,1.04,0,.04,1,3))
        return InputTimeline(h,events,()),geo

    def test_recorded_inventory_is_not_chart_proof(self):
        t,g=self.fixture()
        proof,heads=audit_inventory(t,"0 0.010000 0\n")
        self.assertEqual(proof["recorded_hits"],1)
        self.assertFalse(proof["complete_chart_verified"])
        self.assertFalse(proof["credit_eligible"])
        with self.assertRaises(ValueError):
            audit_inventory(t,"0 0.020000 0\n")

    def test_left_uses_original_coordinates_without_time_change(self):
        t,g=self.fixture()
        _,heads=audit_inventory(t,"0 0.010000 0\n")
        projected,played,proof=project_original(t,g,"Left",heads)
        self.assertEqual([e.column for e in projected.events],[2,2])
        self.assertEqual([e.song_seconds for e in projected.events],
                         [e.song_seconds for e in t.events])
        self.assertEqual(t.header.modifiers,"Left")
        self.assertEqual(projected.header.modifiers,"")
        self.assertEqual(remove_invalid_token("Left,LeftSkin,Hidden","Left"),"LeftSkin,Hidden")
        self.assertEqual(g.notes,[(2,1000,None)])
        with self.assertRaises(ValueError):
            project_original(t,g,"Right",heads)

    def test_noholds_restores_original_hold_only_for_counterfactual(self):
        t,g=self.fixture("NoHolds")
        g=replace(g,anchors={(0,0):1.},holds={(0,0):48},notes=[(0,1000,1500)])
        _,heads=audit_inventory(t,"0 0.010000 0\n")
        projected,played,proof=project_original(t,g,"NoHolds",heads)
        self.assertEqual(played.holds,{})
        self.assertEqual(g.holds,{(0,0):48})
        self.assertEqual(g.notes,[(0,1000,1500)])
        self.assertTrue(proof["original_hold_tails_restored"])
        self.assertEqual(t.events,projected.events)

    def test_stale_cache_metadata_twin_is_diagnostic_only(self):
        with TemporaryDirectory() as tmp:
            p=Path(tmp)/"new"/"song"/"chart.sm"
            p.parent.mkdir(parents=True)
            p.write_text("fixture")
            c=Chart("X",str(p),"","test","hard",10,"title","artist","dance-single")
            old=replace(c,path=str(Path(tmp)/"old"/"song"/"chart.sm"))
            def normalizer(entry):
                Path(entry.path).read_bytes()
                return {"path":entry.path,"original_od":None}
            sink={}
            status,chart,errors=resolve_chart({"X":[old,c]},"X",normalizer=normalizer,candidate_sink=sink)
            self.assertEqual(status,"unresolved")
            self.assertIsNone(chart)
            self.assertEqual(sink["X"][0]["stale_cache_alias_paths"],[old.path])
            sink={}
            resolve_chart({"X":[replace(old,description="different"),c]},"X",
                          normalizer=normalizer,candidate_sink=sink)
            self.assertEqual(sink,{})

    def test_invalid_mod_global_row_shift_preserves_time_and_full_inventory(self):
        t,g=self.fixture()
        # Recorded row 48 is actually source row 0; timestamps are unchanged.
        shifted=replace(t,events=tuple(replace(e,nearest_row=48) for e in t.events))
        _,heads=audit_inventory(shifted,"48 0.010000 0\n")
        projected,_,proof=project_original(shifted,g,"Left",heads)
        self.assertEqual(proof["native_row_offset_recovery"]["offset_rows"],-48)
        self.assertEqual([e.nearest_row for e in projected.events],[0,0])
        self.assertEqual([e.song_seconds for e in projected.events],
                         [e.song_seconds for e in t.events])
        with self.assertRaises(ValueError):
            project_original(shifted,g,"Left",dict(heads,**{}) | {(1,96):(.01,1)})

    def test_projected_v2_preserves_offsets_and_hold_marker_rows(self):
        t,g=self.fixture()
        mapped=original_coordinates(t,"Left")
        self.assertEqual(mapped.events[0].column,2)
        self.assertEqual(mapped.events[0].song_seconds,t.events[0].song_seconds)
        self.assertEqual(original_v2_coordinates("48 .010000 0 2\nH 96 3 0\n","Left"),
                         "48 .010000 2 2\nH 96 1 0\n")

    def test_non_4k_inventory_does_not_remap_fifth_lane(self):
        t,_=self.fixture()
        t=replace(t,events=tuple(replace(e,column=4) for e in t.events))
        with self.assertRaisesRegex(ValueError,"column=4"):
            audit_inventory(t,"0 .010000 4\n")
        proof,heads=audit_inventory(t,"0 .010000 4\n",key_count=6)
        self.assertEqual(proof["inventory_key_count"],6)
        self.assertIn((4,0),heads)
        self.assertFalse(proof["credit_eligible"])

    def test_non_4k_scope_known_cache_mode_does_not_read_replay(self):
        result=non_4k_scope(None,{"chart_status":"non_4k","non_4k_stepstypes":["dance-solo"]})
        self.assertEqual(result["policy"],"cache_non_4k")
        self.assertIsNone(non_4k_scope(None,{"chart_status":"matched_cache"}))

    def test_invalid_mod_isolated_preroll_preserves_full_scoring_events(self):
        t,g=self.fixture("FailImmediateContinue")
        g=replace(g,anchors={(0,0):1.},notes=[(0,1000,None)])
        pre=(InputEvent(1,False,-5.,-1,0.,9,3),
             InputEvent(1,True,-5.1,-1,0.,9,3),
             InputEvent(1,False,-4.9,-1,0.,9,3))
        original=replace(t,events=pre+t.events)
        _,heads=audit_inventory(original,"0 .010000 0\n")
        projected,_,proof=project_original(original,g,"FailImmediateContinue",heads)
        self.assertEqual(projected.events,t.events)
        self.assertEqual(proof["input_edge_recovery"]["excluded_referenced_events"],0)

    def test_missing_source_scope_requires_corroborated_extra_lane_hit(self):
        with TemporaryDirectory() as tmp:
            root=Path(tmp)
            save=root/"Save"
            inp=save/"InputData"/"S"
            v2=save/"ReplaysV2"/"S"
            inp.parent.mkdir(parents=True)
            v2.parent.mkdir()
            inp.write_text("X S 1 -1 0 nomods 0 3\n4 1 1.01 0 .01 1 3\n4 0 1.04 0 .04 1 3\n")
            play={"chart_status":"missing_chart","chart_key":"X","score_key":"S","rate":1.,
                  "replay_paths":{"InputData":str(inp)}}
            v2.write_text("0 .01 4\n")
            evidence=non_4k_scope(root,play)
            self.assertEqual(evidence["corroborated_extra_columns"],[4])
            self.assertEqual(evidence["observed_minimum_keys"],5)
            v2.write_text("0 .03 4\n")
            self.assertIsNone(non_4k_scope(root,play))
            self.assertIsNone(non_4k_scope(root,dict(play,chart_status="matched_cache")))
