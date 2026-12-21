import unittest
from scripts.native_mina_export import SKILLS,f32
from scripts.native_mina_prepared_rating import PreparedGain
from scripts.native_mina_rating import selection_variants
from scripts.native_mina_prospective_gain import marginal,unchanged_prior
from scripts.native_mina_low_counterfactual import effective_summary

def score(key,ck,rate,goal,ssr):
    return {"score_key":key,"chart_key":ck,"rate":f32(rate),"goal":f32(goal),
            "calc_version":527,"valid":True,"no_cc":True,"failed":False,"pb":True,
            "values":dict.fromkeys(SKILLS,ssr),"ssr_source":"saved_xml"}

def forecast(complete):
    return {"chart":{"chart_key":"x","analysis_rate":1.},"models":{"logit":{
        "adaptive_level":19,"levels":{"19":{"expected_gain":.1,"unresolved_mass":0. if complete else .02,
                                           "complete_domain":complete}}}}}

class ProspectiveGainTests(unittest.TestCase):
    def test_prior_only_pb_flag_may_change(self):
        a=score("a","x",1.,.9,20.)
        unchanged_prior([a],[dict(a,pb=False),score("b","x",1.,.95,25.)])
        for rows in ([],[dict(a,goal=.91)]):
            with self.assertRaises(ValueError):unchanged_prior([a],rows)

    def test_realized_marginal_uses_frozen_baseline_and_complete_only_error(self):
        old=[score("a","x",1.,.9,20.)];p=PreparedGain(old,selection_variants(old))
        new=score("b","x",1.,.95,25.)
        r=marginal(old,p,new,forecast(True))
        self.assertEqual(r["status"],"compared")
        self.assertGreater(r["actual_isolated_gain"],0)
        self.assertAlmostEqual(r["signed_error"],.1-r["actual_isolated_gain"])
        partial=marginal(old,p,new,forecast(False))
        self.assertEqual(partial["actual_isolated_gain"],r["actual_isolated_gain"])
        self.assertIsNone(partial["signed_error"])
        self.assertIsNone(partial["predicted_complete_gain"])
        self.assertTrue(old[0]["pb"])
        self.assertEqual(p.before,PreparedGain(old,selection_variants(old)).before)

    def test_non_pb_and_identity(self):
        old=[score("a","x",1.,.9,20.)];p=PreparedGain(old,selection_variants(old))
        r=marginal(old,p,score("b","x",1.,.79,10.),forecast(True))
        self.assertEqual(r["actual_isolated_gain"],0.)
        self.assertEqual(r["pb_status"],"not_pb_improvement")
        with self.assertRaises(ValueError):marginal(old,p,score("b","x",1.05,.95,25.),forecast(True))

    def test_nonzero_and_displacement_required_strictly_below_boundary(self):
        r={"passed":True,"goal":f32(.79),"case":"effective_top_two","delta":{"Overall":.1},
           "local":{"selected":True},"before_selected":[["a","b"]],"reference":{"selected_keys":[["a","~native-hypothetical"]]}}
        self.assertTrue(effective_summary([r])["coverage_ok"])
        self.assertFalse(effective_summary([dict(r,goal=f32(.8))])["coverage_ok"])
        self.assertFalse(effective_summary([dict(r,delta={"Overall":0.})])["coverage_ok"])
        self.assertFalse(effective_summary([dict(r,reference={"selected_keys":[["a","b"]]})])["coverage_ok"])
