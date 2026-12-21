import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from scripts import native_mina_playability_r31 as r31
from scripts.native_mina_playability_r31_model import exposure,completion_scenario,historical_support,select_queue,compare_exposure

def ex(seconds=10,bpm=220):
    return exposure({"fatigue":{"longest_uninterrupted_seconds":seconds},"strain":{"raw":{"p95":5.}}},
        {"report":{"duration_ms":seconds*1000},"interval_groups":[{"pattern":"Stream","bpm_bin":bpm,"mixed":False,"intervals":[[0,seconds*1000]]}]})

class PlayabilityTests(unittest.TestCase):
    def test_counterfactual_pb_rebuild_does_not_mutate_frozen_rows(self):
        def row(key,goal,valid,pb):
            return {"score_key":key,"chart_key":"X","rate":1.,"goal":goal,"valid":valid,
                    "calc_version":527,"no_cc":True,"failed":False,"pb":pb,
                    "values":{k:20. for k in r31.r30.SKILLS}}
        old=row("A",.94,True,True)
        new=row("B",.96,False,False)
        result=r31.rebuild_pbs([old,new])
        self.assertEqual([r["pb"] for r in result],[False,True])
        self.assertTrue(old["pb"]);self.assertFalse(new["pb"])
        with self.assertRaisesRegex(NotImplementedError,"Ambiguous"):
            r31.rebuild_pbs([old,row("B",.94,False,False)])
        with self.assertRaisesRegex(ValueError,"Duplicate"):
            r31.rebuild_pbs([old,old])

    def test_frozen_recovery_separates_old_changes_and_new_attempts(self):
        from types import SimpleNamespace
        def row(key,chart,valid):
            return {"score_key":key,"chart_key":chart,"rate":1.,"goal":.95,"valid":valid,
                    "calc_version":527,"no_cc":True,"failed":False,"pb":True,
                    "values":{k:20. for k in r31.r30.SKILLS}}
        a=row("A","X",False);b=dict(a,valid=True);c=row("B","Y",True)
        def fake_rating(rows):
            return {k:float(sum(r["valid"] and r["pb"] for r in rows)) for k in r31.r30.SKILLS}
        before=fake_rating([a])
        m={"rating":{"reconstructed":before,"live":before,"live_errors":{k:0. for k in before},"live_pb_identity_proven":True},
           "prior_rows":[a],"prior_score_hashes":{"A":"original"}}
        with patch.object(r31,"original_capture",return_value=({},[a])),patch.object(r31,"reconstruct",return_value=([b],0)),patch.object(r31,"rating_rows",side_effect=fake_rating):
            base,rate_selected,report,verify=r31.frozen_recovery(m,Path("root"),[b,c],[],["A"],{"X","Y"},Path("capture"))
            self.assertEqual(base,before)
            self.assertEqual(report["changed_rating_fields"],{"valid":1})
            self.assertEqual(report["old_score_change_delta"]["Overall"],1.)
            self.assertEqual(rate_selected([SimpleNamespace(score_key="B")])["Overall"],1.)
            self.assertEqual(report["all_new_scores_delta_on_current_old_baseline"]["Overall"],1.)
            self.assertFalse(a["valid"])
            verify()
            with self.assertRaisesRegex(ValueError,"unique new"):
                rate_selected([SimpleNamespace(score_key="A")])
            with patch.object(r31,"original_capture",return_value=({},[b])):
                with self.assertRaisesRegex(ValueError,"frozen rating rows differ"):
                    r31.frozen_recovery(m,Path("root"),[b,c],[],["A"],{"X","Y"},Path("capture"))

    def test_rebase_requires_reviewed_delta_and_exact_live_parity(self):
        old=[{"score_key":"A","chart_key":"X","rate":1.,"pb":True,"goal":.95}]
        new=[dict(old[0],pb=False),dict(old[0],score_key="B",goal=.97)]
        ratings={k:26. for k in r31.r30.SKILLS}
        oldproof={"profile_sha256":"old","capture_sha256":"old_tsv","reconstructed":ratings}
        newproof={"profile_sha256":"new","capture_sha256":"new_tsv","reconstructed":ratings,
                  "live":ratings,"live_errors":{k:0. for k in ratings},"live_pb_identity_proven":True}
        diagnostic={"kind":r31.KIND,"diagnostic":"baseline_binding","checks":{k:True for k in (
            "capture_profile_path_matches","config_profile_path_matches","profile_guid_matches","engine_matches","installed_keys_match")},
            "profile_hashes":{"r30_capture":"old","disk":"new"},
            "rating_inventory_delta":{"added":["B"],"removed":[],"changed":["A"]}}
        b=r31.rebased_capture(old,new,oldproof,newproof,diagnostic)
        self.assertEqual(b["changed_rows"][0]["fields"],["pb"])
        self.assertEqual(b["added_rows"],new[1:])
        self.assertTrue(b["r30_metrics_unchanged"])
        with self.assertRaisesRegex(ValueError,"delta changed"):
            r31.rebased_capture(old,new[:1],oldproof,newproof,diagnostic)
        with self.assertRaisesRegex(ValueError,"chart/rate identity"):
            r31.rebased_capture(old,[dict(new[0],rate=.95),new[1]],oldproof,newproof,diagnostic)
        with self.assertRaisesRegex(ValueError,"Exact refreshed"):
            r31.rebased_capture(old,new,oldproof,dict(newproof,live_pb_identity_proven=False),diagnostic)

    def test_refresh_capture_requires_exact_rating_inventory(self):
        old=[{"score_key":"A","pb":True,"goal":.95},{"score_key":"B","pb":False,"goal":.90}]
        proof={"reconstructed":{"Overall":26.52},"live":{"Overall":26.52},"scores":2,"saved_scores":2,
               "excluded_not_installed":0,"selection_variants":1,"equivalent_pb_ties":0,"live_errors":{"Overall":0.},
               "live_pb_identity_proven":True,"profile_sha256":"old","capture_sha256":"old_tsv"}
        fresh=dict(proof,profile_sha256="fresh",capture_sha256="fresh_tsv")
        r=r31.equivalent_capture(old,list(reversed(old)),proof,fresh)
        self.assertEqual(r["method"],"fresh_capture_exact_r30_rating_inventory")
        self.assertEqual(r["inventory_delta"],{"added":[],"removed":[],"changed":[]})
        for changed in (old[:1],old+[{"score_key":"C"}],[dict(old[0],goal=.96),old[1]]):
            with self.assertRaisesRegex(ValueError,"rating inventory changed"):
                r31.equivalent_capture(old,changed,proof,fresh)
        with self.assertRaisesRegex(ValueError,"proof differs"):
            r31.equivalent_capture(old,old,proof,dict(fresh,reconstructed={"Overall":26.53}))
        with self.assertRaisesRegex(ValueError,"Exact refreshed"):
            r31.equivalent_capture(old,old,proof,dict(fresh,live_errors={"Overall":1e-6}))

    def test_union_across_overlapping_labels_and_speed_bins(self):
        e=exposure({"fatigue":{"longest_uninterrupted_seconds":10},"strain":{"raw":{"p95":5.}}},
            {"report":{"duration_ms":10000},"interval_groups":[
              {"pattern":"Stream","bpm_bin":220,"mixed":False,"intervals":[[0,6000]]},
              {"pattern":"Stream","bpm_bin":260,"mixed":True,"intervals":[[4000,9000]]}]})
        self.assertEqual(e["patterns"]["Stream"]["220"],[9.,9.])
        self.assertEqual(e["patterns"]["Stream"]["260"],[5.,5.])
        self.assertEqual(e["patterns"]["Stream"]["300"],[0.,0.])

    def test_completion_uses_outcome_not_comfort_and_excludes_self(self):
        a={"chart_key":"A","exposure":ex(),"outcome":"completed","difficulty":"easy"}
        b={"chart_key":"B","exposure":ex(),"outcome":"abandoned","difficulty":"very_difficult"}
        c={"chart_key":"C","exposure":ex(),"outcome":"not_started"}
        target={"chart_key":"X","exposure":ex()}
        r=completion_scenario(target,[a,b,c])
        self.assertEqual(r["started"],2);self.assertAlmostEqual(r["local_scenario"],.5)
        a["difficulty"]="far_above_skill";b["difficulty"]="easy"
        self.assertEqual(completion_scenario(target,[a,b,c]),r)
        self.assertAlmostEqual(completion_scenario(a,[a,b,c])["local_scenario"],1/3)
        self.assertFalse(r["calibrated"])

    def test_historical_witnesses_dedup_and_no_false_failures(self):
        a={"chart_key":"A","exposure":ex(12)};b={"chart_key":"B","exposure":ex(4)}
        p=historical_support(ex(),[a,a,b])
        self.assertEqual(p["min_witness_keys"],1)
        self.assertEqual(p["unsupported_conditions"],0)
        self.assertEqual(historical_support(ex(20),[a,b])["min_witness_keys"],0)
        self.assertEqual(compare_exposure([dict(a,outcome="completed"),dict(b,outcome="abandoned")])["completed"]["duration_median"],12)

    def test_queue_unique_and_modes_ignore_difficulty(self):
        def row(key,p,g):
            return {"chart_key":key,"rate":1.,"admitted":True,"difficulty":"easy",
                "completion":{"local_scenario":p},"models":{"supported":{"robust_p90":.9}},
                "risk":{"risk":{"local_strain":.01}},"gain":{"expected_gain":g},
                "gain_per_attempt":{"local_scenario":p*g}}
        rows=[row("A",.8,.01),row("B",.7,.03),row("C",.6,.04),row("D",.5,.01),row("A",.6,.02)]
        q=select_queue(rows)
        self.assertEqual(len(q),4);self.assertEqual(len({x["chart_key"] for x in q}),4)
        self.assertEqual([x["mode"] for x in q[:3]],["conservative","balanced","challenge"])

    def test_ledger_append_idempotent_conflict(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)
            a={"id":"r30","rows":[{"outcome":"abandoned"}]};b={"id":"r31","rows":[]}
            h=r31.ledger_append(p,a);self.assertEqual(r31.ledger_append(p,a),h)
            h2=r31.ledger_append(p,b);self.assertNotEqual(h2,h)
            self.assertEqual(r31.ledger_append(p,a),h2)
            with self.assertRaises(ValueError):r31.ledger_append(p,dict(a,rows=[]))

    def test_diagnose_does_not_relax_time_window(self):
        q={"title":"song","chart_key":"X","rate":1.}
        m={"entries":[{"queue":q}]}
        events=[{"index":1,"action":"start","time":"2026-12-11T18:00:00"},
                {"index":1,"action":"finish","time":"2026-12-11T18:01:00","status":"completed","difficulty":"comfortable","note":""}]
        r={"manifest_sha256":"m","journal_sha256":"j","unmatched_new_scores":[],
            "rows":[{"index":1,"queue":q,"date_time":"2026-12-11 18:01:03","score_key":"S",
                     "status":"outside_attempt_window","outcome":"completed","difficulty":"comfortable","note":""}]}
        with patch.object(r31.r30,"load",return_value=(m,"m")),patch.object(r31.r30,"journal",return_value=(events,"j",None,12)):
            _,d=r31.diagnose(Path("unused"),r)
        self.assertEqual(d["rows"][0]["seconds_after_finish"],3)
        self.assertFalse(d["rows"][0]["inside_original_window"])
        self.assertEqual(d["rows"][0]["later_annotation"],"easy")
        self.assertTrue(d["strict_metrics_unchanged"])
