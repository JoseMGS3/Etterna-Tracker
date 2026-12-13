import unittest
from scripts.native_mina_expected_adaptive import candidate_category,balanced_shortlist,pb_mass,choose_refinement
from tracker.desktop_charts import recommend_options
class AdaptiveExpectedTests(unittest.TestCase):
    def test_tail_and_strict_pb(self):
        self.assertEqual(candidate_category(True,.95,.94),"point_at_or_below_pb")
        self.assertEqual(candidate_category(True,None,.94),"new_rate")
        self.assertAlmostEqual(pb_mass([(.9,.2),(.95,.3),(.97,.5)],.9500001),.5)
        self.assertIsNone(pb_mass([(.9,1.)],None))
    def test_stratified_selection(self):
        def e(k):return {"chart":{"chart_key":k,"analysis_rate":1.},"_rank":(0,)}
        b={"new_chart":[e("a"),e("b")],"point_at_or_below_pb":[e("c")]}
        self.assertEqual([x["chart"]["chart_key"] for x in balanced_shortlist(b,2)],["a","c"])
    def test_only_ssr_overall(self):
        a={"tab":"ssr_gain","gain_model":"expected","expected_depth":"adaptive"}
        self.assertEqual(recommend_options(a)["gain_model"],"expected")
        with self.assertRaises(ValueError):recommend_options(dict(a,pool="Stream"))
        with self.assertRaises(ValueError):recommend_options({"tab":"dan_gain","mode":"dan","gain_model":"expected"})

    def test_frozen_distribution_metrics(self):
        from scripts.native_mina_expected_prospective import evaluate_distribution
        r=evaluate_distribution([(.90,.5),(.97,.5)],.97,.95)
        self.assertAlmostEqual(r["pb_brier"],.25)
        self.assertTrue(r["exceeded_frozen_pb"])
        self.assertAlmostEqual(r["crps_pp"],1.75)
        self.assertIsNone(evaluate_distribution([(.9,1.)],.9,None)["pb_brier"])

    def test_domain_partition_and_grouping(self):
        from scripts.native_mina_expected_adaptive import domain_partition,best_rate
        dist=[(.75,.2),(.9,.3),(.98,.5)]
        kept,unknown=domain_partition(dist,None)
        self.assertAlmostEqual(unknown,.2)
        self.assertAlmostEqual(sum(w for _,w in kept),1.)
        self.assertAlmostEqual(domain_partition(dist,.85)[1],0.)
        items=[{"chart":{"chart_key":"a","analysis_rate":1.}},{"chart":{"chart_key":"a","analysis_rate":.95}},{"chart":{"chart_key":"b","analysis_rate":1.}}]
        self.assertEqual(best_rate(items),[items[0],items[2]])

    def test_projection_metrics_and_exact_request_reuse(self):
        from collections import Counter
        from unittest.mock import patch, Mock
        from scripts import native_mina_expected_adaptive as adaptive
        chart={"chart_id":"chart","chart_key":"key","analysis_rate":1.}
        entry={"chart":chart,"pb":.90}
        grids={"chart":(object(),object())}
        check=Mock()
        check.geometry_session_hit=True
        points=[{"accuracy":.95,"probability":1.}]
        cache={};checks=[];metrics=Counter()
        with patch.object(adaptive,"prepare_group",return_value=([{"rows":[[1,0.0]]}],check)) as prepare, \
             patch.object(adaptive,"run_commands",return_value=[{"rows":[{"values":{},"effective_goal":.95}]}]) as run, \
             patch.object(adaptive,"cached_counterfactual",return_value=({"status":"projected","delta":{"Overall":.125},"selected":True},True)):
            first=adaptive.project_points(None,None,grids,None,entry,points,cache,checks,metrics)
            second=adaptive.project_points(None,None,grids,None,entry,points,cache,checks,metrics)
        self.assertEqual(first["scenarios"],second["scenarios"])
        self.assertEqual(first["expected_gain"],.125)
        self.assertEqual(metrics["projection_requests"],2)
        self.assertEqual(metrics["new_request_goals"],1)
        self.assertEqual(metrics["reused_request_goals"],1)
        self.assertEqual(metrics["geometry_session_hits"],1)
        self.assertEqual(metrics["counterfactual_hits"],1)
        self.assertEqual(metrics["projection_batches"],1)
        prepare.assert_called_once()
        run.assert_called_once()
        self.assertEqual(check.call_count,4)

    def test_repeat_fingerprint_ignores_timing_not_gain_or_mass(self):
        from copy import deepcopy
        from scripts.native_mina_expected_adaptive import benchmark_summary
        report={"passed":True,"time_truncated":False,"elapsed_seconds":2.,
                "phase_seconds":{},"projection_metrics":{},"engine_cache_metrics":None,
                "calibration_cache_hit":False,"baseline_proof":{},
                "rankings":{"logit":[["chart",1.]]},
                "candidates":[{"chart":{"chart_id":"chart","analysis_rate":1.},
                    "models":{"logit":{"adaptive_level":5,"distribution":[[.95,1.]],
                        "errors":{},"levels":{"5":{"expected_gain":.1,"unresolved_mass":0.,
                            "scenarios":[{"accuracy":.95,"probability":1.,"gain":.1}]}}}}}]}
        original=benchmark_summary(report)["output_sha256"]
        changed=deepcopy(report)
        changed["elapsed_seconds"]=1.
        changed["calibration_cache_hit"]=True
        self.assertEqual(original,benchmark_summary(changed)["output_sha256"])
        changed["candidates"][0]["models"]["logit"]["levels"]["5"]["expected_gain"]=.2
        self.assertNotEqual(original,benchmark_summary(changed)["output_sha256"])
        changed=deepcopy(report)
        changed["candidates"][0]["models"]["logit"]["levels"]["5"]["unresolved_mass"]=.01
        self.assertNotEqual(original,benchmark_summary(changed)["output_sha256"])
