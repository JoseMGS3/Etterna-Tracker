import unittest
from dataclasses import replace
from tracker.replay_transform import blocked_transforms, mirror_enabled, mirrored_geometry
from tracker.replay_geometry import Geometry, validate_full_markers
from tracker.replay_events import InputHeader, InputEvent, InputTimeline, InputMarker
from tracker.replay_clock import clock_residuals
from tracker.replay_judge import prepare_request
from tracker.desktop_api import display_simulations
from test_player_dan import trial

class R40ReplayTests(unittest.TestCase):
    def test_only_mirror_allowed_and_agreement_required(self):
        self.assertTrue(mirror_enabled("C800, Mirror","mirror"))
        self.assertFalse(mirror_enabled("C800, Hidden","nomods"))
        for mod in ("Shuffle", "Left", "NoMines", "NoHolds", "100% SuperShuffle", "NoLifts"):
            self.assertTrue(blocked_transforms(mod))
            with self.assertRaisesRegex(ValueError,"transformation"):
                mirror_enabled("Mirror, "+mod,"Mirror")
        with self.assertRaisesRegex(ValueError,"differs"):
            mirror_enabled("Mirror","nomods")

    def test_geometry_involution_and_unchanged_row_clock(self):
        g=Geometry({(0,48):1.,(1,96):2.},[(0,1000,None),(1,2000,2200)],
                   {(2,12)},{(0,56):60},{(1,96):110},.01,.02,{(3,18)})
        m=mirrored_geometry(g)
        self.assertEqual(m.anchors,{(3,48):1.,(2,96):2.})
        self.assertEqual(m.notes,[(3,1000,None),(2,2000,2200)])
        self.assertEqual(m.mines,{(1,12)})
        self.assertEqual(m.rolls,{(3,56):60})
        self.assertEqual(m.holds,{(2,96):110})
        self.assertEqual(m.lifts,{(0,18)})
        self.assertEqual(mirrored_geometry(m),g)

    def test_mirror_physical_events_and_strict_clock(self):
        g=Geometry({(0,48):1.},[(0,1000,None)],set(),{}, {},0.,0.)
        t=InputTimeline(InputHeader("X","S",1.,0.,0.,"Mirror",0,3),
            (InputEvent(3,True,1.,48,0.,1,0),InputEvent(3,False,1.01,48,.01,1,0)),())
        m=mirrored_geometry(g)
        self.assertEqual(clock_residuals(t,g.anchors)["unmatched_press_references"],1)
        validate_full_markers(t,m)
        clock=clock_residuals(t,m.anchors)
        request=prepare_request(t,m.notes,8.,clock,chart_category="rice",profile_modifiers="Mirror")
        self.assertEqual(request["notes"],[(3,1000,None)])
        self.assertEqual(request["events"][0]["column"],3)
        self.assertEqual(clock["global_corrected_max_abs_ms"],0.)

    def test_full_pilot_mirror_and_normal_share_unmodified_source(self):
        from pathlib import Path
        from tempfile import TemporaryDirectory
        from unittest.mock import patch,Mock
        from contextlib import ExitStack
        from tracker.replay_rice_pilot import pilot
        g=Geometry({(0,48):1.},[(0,1000,None)],set(),{}, {},0.,0.)
        with TemporaryDirectory() as tmp, ExitStack() as stack:
            root=Path(tmp).resolve();(root/"Save").mkdir()
            def play(key,mods):
                return dict(chart_key="X",score_key=key,rate=1.,grade="Tier01",
                            valid=True,modifiers=mods,replay_paths={"InputData":str(root/"Save"/key)})
            def timeline(key,mods,lane):
                return InputTimeline(InputHeader("X",key,1.,0.,0.,mods,0,3),
                    (InputEvent(lane,True,1.,48,0.,1,0),InputEvent(lane,False,1.01,48,.01,1,0)),())
            normal=timeline("A","nomods",0);mirror=timeline("B","Mirror",3)
            chart={"format":"sm","file_sha256":"a"*64,"chart_index":0}
            half={"raw_dan":10.}
            row={"category":"rice","chart_dan_candidate_sides":["rice"],"primary":half}
            verdict={"reference_od":8.5,"od_source":"ordinary","rate_verdicts":{"1":row}}
            for target,kwargs in (
                ("tracker.replay_inventory.non_4k_scope",{"return_value":None}),
                ("tracker.replay_geometry.osu_lifts_disabled",{"return_value":False}),
                ("tracker.replay_geometry.full_geometry",{"return_value":g}),
                ("tracker.replay_rice_pilot.load_input_timeline",{"side_effect":[mirror,normal]}),
                ("tracker.replay_rice_pilot.classify_one",{"return_value":verdict}),
                ("tracker.replay_rice_pilot.interpret_vibro",{"return_value":{"vibro_display_status":"clean"}}),
                ("tracker.replay_judge.attach_rice_tiles",{}),
                ("tracker.replay_rice_pilot.summarize_results",{"side_effect":lambda results,**kw:results}),
            ):
                stack.enter_context(patch(target,**kwargs))
            judge=Mock();judge.judge.return_value=trial()["simulation"]
            result=pilot({"scores":[play("B","Mirror"),play("A","nomods"),play("C","Shuffle")],
                          "charts":{"X":chart}},root,Mock(),judge,full=True)
            self.assertEqual(result["B"]["status"],"simulated",result["B"])
            self.assertEqual(result["B"]["geometry_transform"],"mirror_4k_v1")
            self.assertEqual(result["A"]["status"],"simulated",result["A"])
            self.assertNotIn("geometry_transform",result["A"])
            self.assertEqual(result["C"]["status"],"invalid")
            self.assertEqual([call.args[0]["notes"] for call in judge.judge.call_args_list],
                             [[(3,1000,None)],[(0,1000,None)]])
            self.assertEqual(g.notes,[(0,1000,None)])

    def test_hybrid_base_scorev2_display_below_both_side_floors(self):
        from tracker.player_dan import validate_trial
        t=trial(od=5.)
        t.update(chart_category="hybrid",source_holds=10)
        s=dict(t["simulation"],chart_category="hybrid",accuracy_mode="stable-scorev2",
               counts=[0,110,0,0,0,0,0],total_judgments=110,
               accuracy_percent=100.,accuracy_v1_percent=100.,accuracy_v2_percent=100.)
        t["simulation"]=s
        validate_trial(t)
        self.assertEqual(display_simulations(t,{},verified=True),
            {"ln":{"counts":[0,110,0,0,0,0,0],"od":5.,"scope":"simulation_only"}})
        errors=[]
        self.assertEqual(display_simulations(dict(t,simulation={}),{},verified=True,diagnostics=errors),{})
        self.assertIn("incompatible side-specific simulation",errors[0])

    def test_display_never_awards_credit(self):
        t=trial()
        counts=t["simulation"]["counts"]
        v=display_simulations(t,{"rc":counts},verified=True)
        self.assertEqual(v["rc"]["scope"],"verified")
        self.assertEqual(display_simulations(t,{},verified=True)["rc"]["scope"],"simulation_only")
        d=dict(t,status="diagnostic_simulated",credit_eligible=False)
        self.assertEqual(display_simulations(d,{},verified=False)["rc"]["scope"],"diagnostic")
        self.assertEqual(display_simulations(dict(d,simulation=dict(d["simulation"],counts=[0,1,0,0,0,0,0])),{},verified=False),{})
        self.assertEqual(display_simulations(dict(d,status="pending"),{},verified=False),{})
        self.assertIsNone(t["player_dan_credit"])

if __name__=="__main__":unittest.main()
