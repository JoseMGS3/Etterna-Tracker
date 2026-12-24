import unittest
from unittest.mock import patch
from scripts.native_mina_export import SKILLS,f32
from scripts.native_mina_prepared_rating import PreparedGain
from scripts.native_mina_rating import selection_variants
from scripts.native_mina_low_counterfactual import compare
from scripts.native_mina_support_diagnostics import diagnose
from scripts.native_mina_accuracy_support import vector_estimate
from scripts.native_mina_continuous_accuracy import estimate,estimate_details
from scripts.native_mina_fallback_audit import compare as compare_shortlists
from scripts.native_mina_expected_adaptive import shortlist
from tracker.desktop_insights import model_rate

def values(x):return dict.fromkeys(SKILLS,x)
def score(k,ck,rate,goal,ssr):
    return {"score_key":k,"chart_key":ck,"rate":f32(rate),"goal":f32(goal),
        "calc_version":527,"valid":True,"no_cc":True,"failed":False,"pb":True,"values":values(ssr)}

class LowCounterfactualTests(unittest.TestCase):
    def test_low_pb_and_top_two_displacement(self):
        scores=[score("a","x",1.,.77,12.),score("b","x",1.05,.95,20.),score("c","x",.95,.93,17.)]
        p=PreparedGain(scores,selection_variants(scores))
        for g in (.7699,.77,.79,.8,.8001):
            r=compare(scores,p,"x",1.,g,values(25.))
            self.assertTrue(r["passed"])
            if g<=.77:
                self.assertEqual(r["local"]["status"],"not_pb_improvement")
                self.assertTrue(all(v==0 for v in r["delta"].values()))
            else:
                self.assertTrue(r["local"]["selected"])
                self.assertEqual(set(r["reference"]["selected_keys"][0]),{"b","~native-hypothetical"})
        self.assertTrue(r["above_80_control"])
        self.assertTrue(scores[0]["pb"])
        self.assertEqual(scores[0]["goal"],f32(.77))

    def test_new_rate_displaces_existing_top_two(self):
        scores=[score("a","x",1.,.95,12.),score("b","x",1.05,.95,20.)]
        p=PreparedGain(scores,selection_variants(scores))
        r=compare(scores,p,"x",.95,.79,values(25.))
        self.assertTrue(r["passed"])
        self.assertEqual(set(r["reference"]["selected_keys"][0]),{"b","~native-hypothetical"})
        r=compare(scores,p,"new",1.,.5,values(1.))
        self.assertTrue(r["passed"])

class SupportTests(unittest.TestCase):
    def test_diagnostics_agree_with_estimator(self):
        p={"msds":values(25.),"rate":1.,"dominant":"JackSpeed"}
        band=model_rate(1.)
        rows=[(tuple([24.5 if i%2 else 25.5]*7),.91,str(i),str(i),"Technical") for i in range(6)]
        for pool,expected in (({}, "no_rate_band"),({band:rows[:5]},"too_few_independent_keys"),({band:rows},"supported")):
            d=diagnose(pool,p)
            self.assertEqual(d["reason"],expected)
            self.assertEqual(d["reason"]=="supported",vector_estimate(pool,p) is not None)
        d=diagnose({band:rows},dict(p,msds=values(26.)))
        self.assertEqual(d["reason"],"outside_axis_envelope")

    def test_continuous_details_preserve_target(self):
        p={"msds":values(25.),"dominant":"Technical","rate":1.}
        pool={("Technical",model_rate(1.)):[(24.5 if i%2 else 25.5,.91,str(i)) for i in range(6)]}
        d=estimate_details(pool,p)
        self.assertEqual(d["maps"],6)
        self.assertEqual(estimate(pool,p),d["goal"])

    def test_existing_v3_shortlist_keeps_target_with_fallback(self):
        p={"chart_id":"id","chart_key":"key"}
        g={"id":(("source",),{"comparison":"exact_cache_match","max_abs_error":0.})}
        a={"query":"","played":"all","min_rate":100,"max_rate":100,"pool":"Overall"}
        from types import SimpleNamespace
        cal=[{"goal":.95,"actual":.94,"chart_key":str(i)} for i in range(50)]
        with patch("scripts.native_mina_expected_adaptive.session_library_rows",return_value=([(p,"source","",0)],None)),patch("scripts.native_mina_expected_adaptive.grid_at",return_value=values(25.)),patch("scripts.native_mina_expected_adaptive.hybrid",return_value={"median":.95,"maps":10}),patch("scripts.native_mina_continuous_accuracy.estimate_details") as fallback:
            args=(None,g,{},[],SimpleNamespace(before=values(20.)),{},cal,None,a,24,None)
            base,_=shortlist(*args)
            combined,_=shortlist(*args,continuous={},continuous_cal=cal)
            self.assertEqual(base[0]["goal"],combined[0]["goal"])
            self.assertEqual(base[0]["_rank"],combined[0]["_rank"])
            self.assertEqual(combined[0]["accuracy_source"],"v3")
            fallback.assert_not_called()

    def test_common_score_difference_is_detected(self):
        a={"chart_id":"a","rate":1.,"gain":.1}
        b={"chart_id":"b","rate":1.,"gain":.2}
        c=compare_shortlists({"rows":[a],"top10":[a]},{"rows":[b,a],"top10":[b,a]})
        self.assertEqual(c["new_above_baseline_best"],[b])
        self.assertEqual(c["changed_common"],[])
        c=compare_shortlists({"rows":[a],"top10":[a]},{"rows":[dict(a,gain=.11)],"top10":[a]})
        self.assertEqual(c["changed_common"],[["a",1.]])


class DesktopFallbackRoutingTests(unittest.TestCase):
    def test_opt_in_routes_only_supported_expected_gain(self):
        from contextlib import nullcontext
        from unittest.mock import MagicMock
        from tracker.desktop_api import dispatch
        args={"tab":"ssr_gain","mode":"native","pool":"Overall","gain_model":"expected"}
        db=MagicMock()
        with patch.dict("os.environ", {"ETTERNA_TRACKER_EXPERIMENTAL":"1"}), \
             patch("tracker.desktop_runtime.bundle_root", return_value=None), \
             patch("tracker.desktop_api.readonly",return_value=nullcontext(db)), \
             patch("tracker.desktop_charts.recommend",return_value={"policy":"usual"}) as usual, \
             patch("tracker.desktop_library_analysis.config_root",return_value=({"mina_engine":"native527"},None)) as config, \
             patch("tracker.bundled_runtime.bundle_root",return_value=None) as bundled, \
             patch("scripts.native_mina_expected_adaptive.recommend_expected",return_value={"policy":"experimental"}) as experimental:
            self.assertEqual(dispatch("db","recommended",args),{"policy":"usual"})
            self.assertEqual(dispatch("db","recommended",dict(args,expected_accuracy="v3")),{"policy":"usual"})
            usual.assert_called_with("db",db,args)
            experimental.assert_not_called()
            self.assertEqual(dispatch("db","recommended",dict(args,expected_accuracy="continuous")),{"policy":"experimental"})
            self.assertEqual(experimental.call_args.args[2]["expected_accuracy"],"continuous")
            for bad in (dict(args,expected_accuracy="continuous",expected_distribution="global"),
                        dict(args,expected_accuracy="continuous",gain_model="hybrid"),
                        dict(args,expected_accuracy="unknown")):
                with self.assertRaises(ValueError):
                    dispatch("db","recommended",bad)
            config.return_value=({"mina_engine":"legacy"},None)
            with self.assertRaises(ValueError):
                dispatch("db","recommended",dict(args,expected_accuracy="continuous"))
            config.return_value=({"mina_engine":"native527"},None)
            bundled.return_value="portable"
            with self.assertRaises(ValueError):
                dispatch("db","recommended",dict(args,expected_accuracy="continuous"))
            self.assertEqual(experimental.call_count,1)
