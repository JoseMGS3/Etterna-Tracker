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
